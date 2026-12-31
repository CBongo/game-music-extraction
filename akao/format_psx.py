"""
PSX music format handler for AKAO-based games.
Supports FF7, FF8, FF9, Chrono Cross via config-driven architecture.
"""

import io
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple, Dict, Optional, TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from extractor import SequenceExtractor

# Import base classes
from format_base import FadingLevel, SequenceFormat, NOTE_NAMES, SLIDES, Pass2State, PitchSlides, create_render_strategy, follow_level, linear_to_midi

# Import IR event classes
from psf import OWN_SET
from ir_events import (
    IREvent, IREventType,
    make_note, make_rest, make_tie, make_tempo, make_tempo_fade,
    make_octave_set, make_octave_inc, make_octave_dec,
    make_volume, make_volume_fade, make_pan, make_pan_fade,
    make_patch_change, make_time_signature, make_loop_start, make_loop_end, make_loop_branch, make_loop_break, make_goto,
    make_call, make_return, make_game_jump,
    make_pitch_slide, make_portamento_off, make_portamento_on, make_vibrato_on, make_vibrato_off, make_tremolo_on, make_tremolo_off,
    make_slur_on, make_slur_off, make_roll_on, make_roll_off, make_early_release, make_utility_duration, make_fixed_duration, make_transpose, make_master_volume, make_percussion_mode_on, make_percussion_mode_off, make_halt, make_unknown
)


def signed_byte(value: int) -> int:
    return value - 256 if value > 127 else value


def pan_to_midi(value: int) -> int:
    """Convert a pan operand to 0-127. The driver adds 64 and keeps 8 bits, so it goes a little beyond both ends."""
    return max(0, min(127, (value + 64 & 0xFF) - 64))


def decompress_lzs(data: bytes) -> bytes:
    """Decompress an FF7 LZS file: a 4-byte length, then groups of 8 items led by a flag byte."""
    end = min(len(data), 4 + struct.unpack_from('<I', data)[0])
    out = bytearray()
    p = 4
    while p < end:
        flags = data[p] | 0x100
        p += 1
        while flags > 1 and p < end:
            if flags & 1:  # A byte as it is
                out.append(data[p])
                p += 1
            else:  # A copy from a 4096-byte ring buffer, which starts out as zeros
                if p + 1 >= end:
                    break
                offset, length = data[p] | (data[p + 1] & 0xF0) << 4, (data[p + 1] & 0xF) + 3
                p += 2
                distance = (len(out) - 18 - offset) & 0xFFF or 0x1000
                for _ in range(length):
                    out.append(out[-distance] if distance <= len(out) else 0)
            flags >>= 1
    return bytes(out)


class Raw2352FileWrapper(io.BufferedIOBase):
    """File-like object that converts 2352-byte raw CD sectors to 2048-byte ISO on-the-fly."""

    def __init__(self, filepath: str):
        self.file = open(filepath, 'rb')
        self.sector_size = 2352
        self.data_size = 2048
        self.header_size = 24  # Skip sync pattern + header

        # Calculate the logical size (as if it were a 2048-byte ISO)
        self.file.seek(0, 2)  # Seek to end
        raw_size = self.file.tell()
        self.num_sectors = raw_size // self.sector_size
        self.logical_size = self.num_sectors * self.data_size

        self.file.seek(0)
        self.current_pos = 0

    def read(self, size: Optional[int] = -1) -> bytes:  # type: ignore[override]
        """Read and translate data from raw CD format."""
        if size is None or size == -1:
            size = self.logical_size - self.current_pos

        if size <= 0 or self.current_pos >= self.logical_size:
            return b''

        # Limit to available data
        size = min(size, self.logical_size - self.current_pos)

        result = bytearray()
        bytes_read = 0

        while bytes_read < size:
            # Which logical sector are we in?
            sector_num = self.current_pos // self.data_size
            offset_in_sector = self.current_pos % self.data_size

            # How much to read from this sector
            bytes_from_sector = min(self.data_size - offset_in_sector, size - bytes_read)

            # Seek to the raw sector and skip header
            raw_offset = sector_num * self.sector_size + self.header_size + offset_in_sector
            self.file.seek(raw_offset)

            # Read the data
            data = self.file.read(bytes_from_sector)
            result.extend(data)

            bytes_read += len(data)
            self.current_pos += len(data)

            if len(data) < bytes_from_sector:
                break

        return bytes(result)

    def seek(self, offset: int, whence: int = 0) -> int:
        """Seek to a position in the logical file."""
        if whence == 0:  # SEEK_SET
            self.current_pos = offset
        elif whence == 1:  # SEEK_CUR
            self.current_pos += offset
        elif whence == 2:  # SEEK_END
            self.current_pos = self.logical_size + offset

        self.current_pos = max(0, min(self.current_pos, self.logical_size))
        return self.current_pos

    def tell(self) -> int:
        """Return current position in logical file."""
        return self.current_pos

    def readable(self) -> bool:
        return True

    def close(self):
        """Close the underlying file."""
        if self.file:
            self.file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


@dataclass
class LoopState:
    """What the driver remembers about a voice's repeats and calls."""
    stack: List[List[int]] = field(default_factory=list)  # [start index, completed plays] per open loop
    return_index: Optional[int] = None  # Event after the latest FE0E; calls don't nest (Vagrant Story 8001B4A8)


class AKAOBase(SequenceFormat):
    """Base class for PSX AKAO formats with shared Pass 2 and loop analysis logic."""

    # Default values (subclasses should override in __init__ if needed)
    default_octave = 4
    default_velocity = 100
    default_tempo = 120
    DRUM_OCTAVE: Optional[int] = None  # Octave given to drum notes when the driver ignores the octave
    START_VOLUME = 1.0  # Track volume before the first A3
    PATCH_ENDS_DRUMS = True  # A patch change turns drum mode off (FF8 8001CAEC, FF9 8005F3E8, CC 80054610)
    DOUBLE_CHORUS = 127  # CC 93 for a voice with a detuned double, which is as loud as the voice itself

    # Attributes that subclasses must initialize
    config: Dict
    rom_data: bytes
    exe_iso_reader: Optional['SequenceExtractor'] = None

    def _new_loop_state(self) -> LoopState:
        """Create the loop state of a voice at its start."""
        return LoopState()

    def _next_event(self, all_track_data: Dict, voice_num: int, i: int,
                    loops: LoopState) -> Optional[Tuple[int, int]]:
        """Execute one control flow event (see SequenceFormat)."""
        index = self._next_index(all_track_data['tracks'][voice_num]['ir_events'], i, loops)
        return None if index is None else (voice_num, index)

    def _next_index(self, ir_events: List[IREvent], i: int, loops: LoopState) -> Optional[int]:
        """Execute the control flow event at index i.

        Follows the driver code, which is the same in FF8, FF9 and Chrono Cross
        (SLUS_010.41 0x8005545C-0x8005567B). The octave is not restored on repeat.

        Args:
            ir_events: IR events for the track
            i: Index of a CONTROL_FLOW event
            loops: Modified in place

        Returns:
            Index of the next event to execute, or None to stop the track
        """
        event = ir_events[i]
        loop_stack = loops.stack

        if event.type == IREventType.RETURN:
            return loops.return_index

        if event.type == IREventType.CALL:
            loops.return_index = i + 1

        if event.type == IREventType.LOOP_START:
            loop_stack.append([i + 1, 0])
            return i + 1

        if event.type == IREventType.LOOP_END:
            if not loop_stack:
                return i + 1 if event.loop_count is not None else None
            loop = loop_stack[-1]
            loop[1] += 1
            if loop[1] == event.loop_count:
                loop_stack.pop()
                return i + 1
            return loop[0]

        if event.type in (IREventType.LOOP_BRANCH, IREventType.LOOP_BREAK):
            # Jump when playing the given iteration (1-based); only BREAK leaves the loop
            if not loop_stack or loop_stack[-1][1] + 1 != event.condition:
                return i + 1
            if event.type == IREventType.LOOP_BREAK:
                loop_stack.pop()

        assert event.target_offset is not None, "Jump event must have target_offset"
        return self._find_event_by_offset(ir_events, event.target_offset)

    def _is_endless_jump(self, event: IREvent, voice_num: int, i: int,
                         target: Tuple[int, int], loops: LoopState) -> bool:
        """Check if a control flow event jumps back unconditionally (song loop)."""
        if event.type == IREventType.GOTO:
            return target[1] <= i
        return event.type == IREventType.LOOP_END and event.loop_count is None

    @staticmethod
    def _shared_offset(track: Dict) -> Optional[int]:
        """Check if a voice only doubles another one.

        Some FF8 voices only set themselves up (pan, detune, a short rest) and then jump into the
        data of another voice, for a chorus or for the other half of a stereo instrument.

        Returns:
            Offset in the other voice's data where the double starts to play, or None
        """
        events = track['ir_events']
        if (not events or events[-1].type != IREventType.GOTO
                or any(event.type == IREventType.NOTE for event in events)
                or track['offset'] <= events[-1].target_offset <= events[-1].offset):
            return None
        return events[-1].target_offset

    def _find_double(self, tracks: Dict, voice_num: int) -> Optional[Tuple[int, List[IREvent]]]:
        """Find the voice that doubles this one.

        Returns:
            Tuple of (offset where the shared data starts, the double's own events), or None
        """
        voice = tracks[voice_num]
        for track in tracks.values():
            shared_offset = self._shared_offset(track)
            if (shared_offset is not None and voice['ir_events']
                    and voice['offset'] <= shared_offset <= voice['ir_events'][-1].offset):
                return shared_offset, track['ir_events']
        return None

    def _calculate_adjusted_velocity(self, base_velocity: float,
                                      volume_multiplier: float,
                                      master_volume: float,
                                      velocity_scale: float,
                                      apply_multiplier: bool,
                                      apply_master_volume: bool) -> int:
        """Calculate final MIDI velocity with sqrt curve for GM compatibility.

        Args:
            base_velocity: Base velocity value (0-255 IR range)
            volume_multiplier: Volume multiplier (0.0-1.0 range, 1.0 = normal)
            master_volume: Master volume (0.0-1.0 range, 1.0 = 100%)
            velocity_scale: Global velocity scaling factor
            apply_multiplier: Whether to apply volume_multiplier
            apply_master_volume: Whether to apply master_volume

        Returns:
            Final MIDI velocity value (0-127)
        """
        # Normalize base_velocity (0-255) to 0.0-1.0 linear range
        linear = base_velocity / 255.0

        # Apply multipliers (all in linear domain)
        if apply_multiplier and volume_multiplier != 1.0:
            linear *= volume_multiplier
        if apply_master_volume and master_volume != 1.0:
            linear *= master_volume
        linear *= velocity_scale

        # Convert to MIDI with sqrt curve for GM compatibility
        return linear_to_midi(linear)

    def _midi_level(self, state: Pass2State, expression: float, track_volume: float) -> int:
        """Combine expression and track volume. Negative expression only inverts the phase."""
        return self._calculate_adjusted_velocity(
            abs(expression) * 255, state.volume_multiplier, track_volume, state.velocity_scale,
            state.apply_multiplier, state.apply_master_volume_config
        )

    def _gm_instrument(self, header: Dict, state: Pass2State, key: int) -> Optional[int]:
        """Find the General MIDI instrument for a note.

        Args:
            header: Song header from parse_header()
            state: Playback state
            key: The game's key number, transposed

        Returns:
            GM program, or a negative GM drum key. None if nobody has named the sample yet
        """
        gm = self.gm_instruments.get(header['sample_set'], {}).get(self._find_sample(header, state, key))
        if state.percussion_mode and (gm is None or gm >= 0):
            return -max(1, key)  # FF8 and FF9 drum keys mostly follow GM
        return gm

    def _octaves_above_key(self, header: Dict, state: Pass2State, key: int) -> int:
        """Octaves by which a melodic note sounds above the game's key (below if negative)."""
        return self.sample_octaves.get(header['sample_set'], {}).get(self._find_sample(header, state, key), 0)

    @staticmethod
    def _samples(header: Dict, state: Pass2State) -> str:
        """Name the current instrument by its samples: the number of a key split instrument is only valid in one song."""
        split, number = state.instrument
        if not split:
            return f"{number:02X}"
        runs: List[List[int]] = []  # First and last sample
        for sample in sorted({sample for sample, _, _ in header['split_instruments'].get(number, [])}):
            if runs and sample == runs[-1][1] + 1:
                runs[-1][1] = sample
            else:
                runs.append([sample, sample])
        return '+'.join(f"{a:02X}" if a == b else f"{a:02X}-{b:02X}" for a, b in runs) or f"split {number:02X}"

    def _find_sample(self, header: Dict, state: Pass2State, key: int) -> Optional[int]:
        """Find the sample that plays a note, numbered within the song's sample set."""
        raise NotImplementedError

    @staticmethod
    def _read_instruments(config: Dict) -> Dict[int, Dict[int, int]]:
        """Read sample set -> sample -> GM program, or negative GM drum key."""
        if 'instrument_file' not in config:
            return {}
        with open(Path(__file__).with_name(config['instrument_file']), encoding='utf-8') as f:
            return yaml.safe_load(f)

    @staticmethod
    def _read_octaves(config: Dict) -> Dict[int, Dict[int, int]]:
        """Read sample set -> sample -> octaves by which it sounds above the game's key."""
        if 'octave_file' not in config:
            return {}
        with open(Path(__file__).with_name(config['octave_file']), encoding='utf-8') as f:
            return yaml.safe_load(f)

    def _parse_track_pass2(self, all_track_data: Dict, start_voice_num: int,
                          target_loop_time: int = 0) -> List[Dict]:
        """Pass 2: Expand IR events with loop execution to generate MIDI events.

        Args:
            all_track_data: Complete track data from parse_all_tracks()
            start_voice_num: Starting voice/track number to execute from
            target_loop_time: Target playthrough time in ticks (0 = no loop expansion)

        Returns:
            List of MIDI event dictionaries
        """
        if self._shared_offset(all_track_data['tracks'][start_voice_num]) is not None:
            return []  # The voice it doubles stands for both

        # Read MIDI rendering configuration
        midi_config = self.config.get('midi_render', {})

        # Create render strategy instance
        midi_strategy = midi_config.get('strategy', 'velocity')
        constant_velocity = midi_config.get('constant_velocity', 100)
        render_strategy = create_render_strategy(midi_strategy, constant_velocity)

        # Initialize Pass 2 state
        state = Pass2State(
            # Configuration from MIDI config
            midi_strategy=midi_strategy,
            constant_velocity=constant_velocity,
            render_strategy=render_strategy,
            apply_multiplier=midi_config.get('apply_multiplier', True),
            apply_master_volume_config=midi_config.get('apply_master_volume', True),
            velocity_scale=midi_config.get('velocity_scale', 1.0),
            tick_scale=2,  # 48 native ticks/quarter -> 96 MIDI ticks/quarter

            # Playback state from defaults
            octave=self.default_octave,
            tempo=self.default_tempo,
            master_volume=self.START_VOLUME,

            # References
            current_voice_num=start_voice_num,
            ir_events=all_track_data['tracks'][start_voice_num]['ir_events']
        )

        # One MIDI channel stands for a voice and its double: panned between them, with chorus if
        # both play the same instrument. Different instruments are the halves of a stereo sound.
        shared_offset, double_pan = 0, None
        double = self._find_double(all_track_data['tracks'], start_voice_num)
        if double:
            shared_offset, setup = double
            double_pan = next((event.value for event in setup if event.type == IREventType.PAN), None)
            instrument = next((event.inst_id for event in setup if event.type == IREventType.PATCH_CHANGE), None)
            if instrument is None or any(event.type == IREventType.PATCH_CHANGE and event.inst_id == instrument
                                         for event in state.ir_events if event.offset < shared_offset):
                state.midi_events.append(self._make_controller_event(0, 93, self.DOUBLE_CHORUS))

        explicit_length = False  # Of the last note or tie: not from the duration table
        slides = PitchSlides(state.tick_scale)
        expression = FadingLevel(self.default_velocity / 127.0)
        track_volume = FadingLevel(state.master_volume)
        pan = FadingLevel(float(state.current_pan))

        def set_pan(value: float, time: int) -> None:
            if int(value) != state.current_pan:
                state.current_pan = int(value)
                state.midi_events.append(self._make_controller_event(time, 10, state.current_pan))

        def advance(ticks: int, note: Optional[Dict] = None) -> None:
            """Let time pass. A sounding note gets the loudest level it reaches as its velocity,
            because many notes start silent and fade in.

            In each tick the drivers run a voice's commands and then its fades, so a fade takes its first step on the tick of
            its command (FF7 8002E478, FF8 800151C4, FF9 800579B4, CC 8004C154, VS 80013ECC)."""
            assert state.render_strategy is not None, "render_strategy must be initialized"
            fading = min(ticks, max(expression.ticks, track_volume.ticks))
            levels = []
            for count in (min(ticks, 1), max(ticks - 1, 0)):
                expression.advance(count)
                track_volume.advance(count)
                levels.append(self._midi_level(state, expression.value, track_volume.value))
            for tick in range(min(ticks, pan.ticks)):
                pan.advance(1)
                set_pan(pan.value, state.total_time + tick * state.tick_scale)
            if note:
                note['velocity'] = max(note['velocity'], state.render_strategy.get_note_velocity(state, max(levels)))
                follow_level(note, *levels, state.total_time, state.total_time + fading * state.tick_scale)
            state.total_time += ticks * state.tick_scale

        # Iteration limit (failsafe)
        max_iterations = max(len(state.ir_events) * 200, 10000)

        # Emergency brakes (match SNESFF2/FF3)
        import time
        start_time = time.time()
        max_time_seconds = 5.0  # 5 second time limit
        max_midi_events = 100000  # Max MIDI events per track

        # Scale target_loop_time from native ticks to MIDI ticks
        # (loop analyzer works in native ticks, Pass 2 works in MIDI ticks)
        target_loop_time_midi = target_loop_time * state.tick_scale if target_loop_time > 0 else 0

        loops = self._new_loop_state()
        endless_jump_times: Dict[int, int] = {}  # Time each endless jump was last taken

        # Execute IR events
        while state.i < len(state.ir_events):
            state.iteration_count += 1
            if state.iteration_count > max_iterations:
                print(f"WARNING: Track {start_voice_num} hit max iteration limit", file=sys.stderr)
                break

            # Check if we've reached target playthrough time
            if target_loop_time_midi > 0 and state.total_time >= target_loop_time_midi:
                break

            # Emergency brakes (only warn, not error - looping is normal)
            if time.time() - start_time > max_time_seconds:
                # Silently stop - time limit reached (normal for looping songs)
                break
            if len(state.midi_events) > max_midi_events:
                # Silently stop - MIDI event limit reached (normal for looping songs)
                break

            source_event = state.ir_events[state.i]
            event = state.apply_lengths(source_event)
            if event.type in (IREventType.NOTE, IREventType.TIE):
                explicit_length = event.metadata.get('explicit_length') or event.duration != source_event.duration

            if event.type == IREventType.NOTE:
                # Generate MIDI note
                assert event.note_num is not None and event.duration is not None, "NOTE event must have note_num and duration"
                note_num = event.note_num
                dur = event.duration  # Native duration from Pass 1

                # Apply octave and transposition
                if state.percussion_mode:
                    # The game's drum key, which selects an entry in the song's drum table
                    key = (state.octave if self.DRUM_OCTAVE is None else self.DRUM_OCTAVE) * 12 + note_num
                    if state.drums:
                        # The voice keeps these levels until something else sets them (FF7 800312DC)
                        expression.value, pan.value = state.drums[note_num][:2]
                        set_pan(pan.value, state.total_time)
                else:
                    key = state.octave * 12 + note_num + state.transpose_notes
                key = max(0, min(127, key))

                named_instrument = self._gm_instrument(all_track_data['header'], state, key)
                gm_instrument = named_instrument or 0
                if gm_instrument >= 0 and gm_instrument != state.program and not state.noise:
                    state.program = gm_instrument
                    state.noise_selected = False
                    state.midi_events.append({
                        'type': 'program_change',
                        'time': state.total_time,
                        'patch': gm_instrument
                    })

                assert state.render_strategy is not None, "render_strategy must be initialized"
                state.midi_events.extend(state.render_strategy.get_note_preamble_events(
                    state, self._midi_level(state, expression.value, track_volume.value)))

                native_duration = dur

                # Scale ORIGINAL native duration to MIDI ticks
                # This is ALWAYS used for time advancement (next event timing)
                midi_dur = native_duration * state.tick_scale

                # Calculate note-off duration (gate timing OR staccato - mutually exclusive)
                # Order of priority: slur/roll > staccato > gate
                if state.slur_enabled or state.roll_enabled:
                    # Slur/roll: play full duration (no gap before next note)
                    gate_adjusted_dur = midi_dur
                elif state.staccato_percentage < 100:
                    # Staccato: apply percentage reduction (replaces gate timing)
                    # Apply to ORIGINAL duration, not already-reduced duration
                    gate_adjusted_dur = int(native_duration * state.staccato_percentage / 100) * state.tick_scale
                else:
                    # Normal articulation: apply standard gate timing (2 native ticks before end)
                    gate_adjusted_dur = state.gated(native_duration) * state.tick_scale
                state.last_length = native_duration

                note = {
                    'type': 'note',
                    'time': state.total_time,
                    'duration': gate_adjusted_dur,  # Adjusted for articulation
                    'written_duration': midi_dur,  # Full length, for notation
                    'percussion': gm_instrument < 0,
                    'program': state.program,
                    'instrument': self._samples(all_track_data['header'], state),
                    'named': named_instrument is not None,
                    'note': -gm_instrument if gm_instrument < 0 else
                    max(0, min(127, key + 12 * self._octaves_above_key(all_track_data['header'], state, key))),
                    'velocity': 0,  # Set by advance(), with 'levels' at the start and end of the note
                    'slurred': state.slur_enabled,  # Into the next note
                    **state.noise_note()
                }
                slides.note(note)
                state.midi_events.append(note)

                # ALWAYS advance time by FULL MIDI duration (unmodified by staccato/gate)
                advance(native_duration, note)
                state.i += 1

            elif event.type == IREventType.REST:
                assert event.duration is not None, "REST event must have duration"
                slides.rest()
                # The driver looks ahead to the next note (FF8 8001B1F4, FF9 8005DB40, CC 80052E64). A rest ends a
                # slur, but FD doesn't: there only a note with an explicit length is released early
                if not event.metadata.get('explicit_length'):
                    state.end_slur()
                elif state.slur_enabled and explicit_length:
                    state.release_last_note()
                advance(event.duration)
                state.i += 1

            elif event.type == IREventType.TIE:
                # Extend previous note
                # Scale native duration to MIDI ticks
                assert event.duration is not None, "TIE event must have duration"
                tie_dur = event.duration * state.tick_scale
                note = state.tied_note()
                slides.add(note, note['written_duration'] if note else 0)
                if note:
                    # The note is held up to the tie, and the tie has a gate of its own
                    held = state.slur_enabled or state.roll_enabled
                    sounding = event.duration if held else state.gated(event.duration)
                    note['duration'] = note['written_duration'] + sounding * state.tick_scale
                    note['written_duration'] += tie_dur
                    note['slurred'] = state.slur_enabled
                state.last_length = event.duration
                advance(event.duration, note)
                state.i += 1

            elif event.type == IREventType.PATCH_CHANGE:
                assert event.inst_id is not None, "PATCH_CHANGE event must have inst_id"
                state.instrument = (event.metadata['split'], event.inst_id)
                if self.PATCH_ENDS_DRUMS:
                    state.percussion_mode = False
                state.i += 1

            elif event.type == IREventType.TEMPO:
                # Tempo change - add to state.midi_events (will be placed on track 0)
                assert event.value is not None, "TEMPO event must have value"
                state.midi_events.append({
                    'type': 'tempo',
                    'time': state.total_time,
                    'tempo': event.value
                })
                state.i += 1

            elif event.type == IREventType.TEMPO_FADE:
                # All voices share the tempo, so merge_tempos() works out the fade
                assert event.duration is not None and event.value is not None, "TEMPO_FADE must have duration and value"
                state.midi_events.append({
                    'type': 'tempo_fade',
                    'time': state.total_time,
                    'duration': (event.duration or 256) * state.tick_scale,  # MIDI ticks
                    'tempo': event.value
                })
                state.i += 1

            elif event.type == IREventType.TIME_SIGNATURE:
                state.midi_events.append({
                    'type': 'time_signature',
                    'time': state.total_time,
                    'beats': event.metadata['beats'],
                    'beat_type': event.metadata['beat_type']
                })
                state.i += 1

            elif event.type == IREventType.OCTAVE_SET:
                assert event.value is not None, "OCTAVE_SET event must have value"
                state.octave = int(event.value)
                state.i += 1

            elif event.type == IREventType.OCTAVE_INC:
                state.octave += 1
                state.i += 1

            elif event.type == IREventType.OCTAVE_DEC:
                state.octave -= 1
                state.i += 1

            elif event.type == IREventType.VOLUME:
                assert event.value is not None, "VOLUME event must have value"
                expression = FadingLevel(event.value)  # Ends any fade

                assert state.render_strategy is not None, "render_strategy must be initialized"
                state.midi_events.extend(state.render_strategy.handle_volume_event(
                    state, int(abs(event.value) * 255), self._midi_level(state, expression.value, track_volume.value)))
                state.i += 1

            elif event.type == IREventType.PAN:
                # Update current pan value
                assert event.value is not None, "PAN event must have value"
                value = int(event.value)
                if double_pan is not None and event.offset < shared_offset:
                    value = int(event.value + double_pan) // 2
                pan = FadingLevel(float(value))  # Ends any fade
                state.current_pan = value
                state.midi_events.append(self._make_controller_event(state.total_time, 10, value))
                state.i += 1

            elif event.type == IREventType.VOLUME_FADE:
                assert event.duration is not None and event.value is not None, "VOLUME_FADE must have duration and value"
                level = track_volume if event.metadata.get('is_track_volume') else expression
                start = self._midi_level(state, expression.value, track_volume.value)
                level.fade(event.value, event.duration)
                target = self._midi_level(state, *(event.value if item is level else item.value
                                                   for item in (expression, track_volume)))

                # Controller strategies write the fade; for the velocity strategy, notes follow the levels
                if state.midi_strategy != 'velocity':
                    assert state.render_strategy is not None, "render_strategy must be initialized"
                    state.midi_events.extend(state.render_strategy.handle_volume_fade(
                        state, start, target, event.duration * state.tick_scale, self._generate_fade_events))
                state.i += 1

            elif event.type == IREventType.PAN_FADE:
                assert event.duration is not None and event.value is not None, "PAN_FADE must have duration and value"
                pan.fade(event.value, event.duration)
                state.i += 1

            elif event.type == IREventType.SLUR_ON:
                state.begin_slur()
                # Emit MIDI CC 68 (legato pedal) = 127
                state.midi_events.append({
                    'type': 'controller',
                    'time': state.total_time,
                    'controller': 68,  # Legato pedal CC
                    'value': 127
                })
                state.i += 1

            elif event.type == IREventType.SLUR_OFF:
                state.end_slur()
                state.slur_enabled = False
                # Emit MIDI CC 68 (legato pedal) = 0
                state.midi_events.append({
                    'type': 'controller',
                    'time': state.total_time,
                    'controller': 68,  # Legato pedal CC
                    'value': 0
                })
                state.i += 1

            elif event.type in SLIDES:
                slides.command(event)
                state.i += 1

            elif event.type == IREventType.ROLL_ON:
                state.begin_roll()
                state.i += 1

            elif event.type == IREventType.ROLL_OFF:
                state.roll_enabled = False
                state.i += 1

            elif event.type == IREventType.EARLY_RELEASE:
                state.gate_time = Pass2State.gate_time if event.value else 0
                state.i += 1

            elif event.type == IREventType.STACCATO:
                # Set staccato percentage for all subsequent notes
                assert event.value is not None, "STACCATO event must have value"
                state.staccato_percentage = int(event.value)
                state.i += 1

            elif event.type in (IREventType.UTILITY_DURATION, IREventType.FIXED_DURATION):
                state.lengths.update(event)
                state.i += 1

            elif event.type == IREventType.TRANSPOSE:
                state.apply_transpose(event)
                state.i += 1

            elif event.type == IREventType.MASTER_VOLUME:
                # Track volume (0xA3)
                assert event.value is not None, "MASTER_VOLUME event must have value"
                track_volume.value = float(event.value)  # A fade carries on from here
                state.i += 1

            elif event.type == IREventType.VOLUME_MULTIPLIER:
                # Set volume multiplier (CT/FF3 0xF4) - per-track multiplier
                assert event.value is not None, "VOLUME_MULTIPLIER event must have value"
                state.volume_multiplier = float(event.value)
                state.i += 1

            elif event.type == IREventType.PERCUSSION_MODE_ON:
                state.percussion_mode = True
                state.drums = event.metadata.get('drums')
                state.i += 1

            elif event.type == IREventType.NOISE:
                state.noise = bool(event.value)
                state.i += 1

            elif event.type == IREventType.PERCUSSION_MODE_OFF:
                state.percussion_mode = False
                state.i += 1

            elif event.type in self.CONTROL_FLOW:
                target = self._next_event(all_track_data, start_voice_num, state.i, loops)
                if target is None:
                    break  # Invalid target - halt

                if self._is_endless_jump(event, start_voice_num, state.i, target, loops):
                    # Stop at the loop point if no loop playback was requested, or if
                    # the loop body takes no time (an idle loop that parks the track)
                    if target_loop_time <= 0 or endless_jump_times.get(state.i) == state.total_time:
                        break
                    endless_jump_times[state.i] = state.total_time
                state.i = target[1]

            elif event.type == IREventType.HALT:
                state.end_slur()
                # End of track
                break

            else:
                # Unknown event type - skip
                state.i += 1

        # Some songs contain muted voices. The velocity is the loudest level of a note, so 0 is never heard
        return [event for event in state.midi_events if event['type'] != 'note' or event['velocity'] > 0]


class AKAONewStyle(AKAOBase):
    """Handler for 'new style' AKAO format (FF9/FF8/Chrono Cross, etc.)"""

    # Opcode names
    OPCODE_NAMES = {
        0xA0: 'Halt', 0xA1: 'Program Change',
        0xA2: 'Utility Duration', 0xA3: 'Set Track Vol',
        0xA5: 'Set Octave', 0xA6: 'Inc Octave', 0xA7: 'Dec Octave',
        0xA8: 'Set Expression', 0xA9: 'Expression Fade',
        0xAA: 'Set Pan', 0xAB: 'Pan Fade',
        0xAD: 'Set Attack', 0xAE: 'Set Decay',
        0xAF: 'Set Sustain Level', 0xB0: 'Set Decay and SusLvl',
        0xB1: 'Set Sustain Rate', 0xB2: 'Set Release',
        0xB3: 'Reset ADSR',
        0xB4: 'Vibrato On', 0xB5: 'Vibrato Depth', 0xB6: 'Vibrato Off',
        0xB7: 'Set Attack Mode',
        0xB8: 'Tremolo On', 0xB9: 'Tremolo Depth', 0xBA: 'Tremolo Off',
        0xBB: 'Set Sustain Rate Mode',
        0xBC: 'Ping-pong On', 0xBD: 'Ping-pong Depth', 0xBE: 'Ping-pong Off',
        0xBF: 'Set Release Mode',
        0xC0: 'Set Transpose', 0xC1: 'Change Transpose',
        0xC2: 'Reverb On', 0xC3: 'Reverb Off',
        0xC4: 'Noise On', 0xC5: 'Noise Off',
        0xC6: 'FM On', 0xC7: 'FM Off',
        0xC8: 'Begin Repeat', 0xC9: 'End Repeat', 0xCA: 'Repeat Always',
        0xCB: 'Effects off', 0xCC: 'Slur on', 0xCD: 'Slur off', 0xD1: 'Slur off', 0xDB: 'Portamento off',
        0xD4: 'Vibrato Active', 0xD5: 'Vibrato Inactive',
        0xD6: 'Tremolo Active', 0xD7: 'Tremolo Inactive',
        0xD8: 'Set Pitch Bend', 0xD9: 'Add Pitch Bend',
        0xDC: 'Fixed Duration',
        0xDD: 'Vibrato Fade', 0xDE: 'Tremolo Fade',
        0xDF: 'Ping-pong Fade',
        0xE4: 'Vibrato Rate Fade', 0xE5: 'Tremolo Rate Fade', 0xE6: 'Ping-pong Rate Fade',
        0xFF: 'Halt'
    }

    FE_OPCODE_NAMES = {
        0x00: 'Set Tempo', 0x01: 'Tempo Fade',
        0x02: 'Set Reverb Vol', 0x03: 'Reverb Vol Fade',
        0x04: 'Perc Mode On', 0x05: 'Perc Mode Off',
        0x06: 'Goto Relative', 0x07: 'Jump If Game Value >= Op1',
        0x08: 'Goto if arg == rptcount',
        0x09: 'Goto if arg == rptcount w/pop',
        0x0e: 'Call Sub', 0x0f: 'Return From Sub',
        0x10: 'Set NextAvailPV', 0x11: 'Clear NextAvailPV',
        0x12: 'Track Vol Fade',
        0x14: 'Program Change', 0x15: 'Time Signature',
        0x16: 'Measure #',
        0x1A: 'Early Release Off', 0x1B: 'Early Release On'
    }

    # Default values for Pass 2 execution
    default_octave = 4
    default_velocity = 100
    default_tempo = 120

    # Override specific lengths
    def __init__(self, config: Dict, rom_data: bytes, exe_iso_reader=None):
        """Initialize with game-specific config and ROM data."""
        self.config = config
        self.rom_data: bytes = rom_data
        self.exe_iso_reader = exe_iso_reader  # Optional: SequenceExtractor instance for reading from ISO

        # Load duration table from config or use defaults
        self.duration_table = self._load_config_table(
            'duration_table',
            [0xC0, 0x60, 0x30, 0x18, 0x0C, 0x06, 0x03, 0x20, 0x10, 0x08, 0x04]
        )

        # Load opcode length table from config or use defaults
        self.oplen = self._load_config_table(
            'opcode_table',
            [
                0,2,2,2,3,2,1,1,  # A0-A7
                2,3,2,3,2,2,2,2,  # A8-AF
                3,2,2,1,4,2,1,2,  # B0-B7
                4,2,1,2,3,2,1,2,  # B8-BF
                2,2,1,1,1,1,1,1,  # C0-C7
                1,0,0,0,1,0,2,2,  # C8-CF
                1,0,2,2,1,1,1,1,  # D0-D7
                2,2,2,0,2,3,3,3,  # D8-DF
                1,2,1,0,3,3,3,0,  # E0-E7
            ]
        )

        # Load FE opcode length table from config or use defaults
        self.fe_oplen = self._load_config_table(
            'fe_opcode_table',
            [
                3,4,3,4,1,1,3,4,  # 00-07
                4,4,2,5,0,0,3,1,  # 08-0F
                2,1,3,1,2,3,3,0,  # 10-17
                0,4,1,1,2,1,1,0,  # 18-1F
            ]
        )

        # Get state defaults from config
        self.default_tempo = config.get('default_tempo', 255)
        self.default_octave = config.get('default_octave', 4)
        self.default_velocity = config.get('default_velocity', 100)

        # Calculate tempo_factor from component values
        # tempo_factor = timer_period_us * timer_count * tempo_resolution
        timer_period_us = config.get('timer_period_us', 0.2362)
        timer_count = config.get('timer_count', 846720)
        tempo_resolution = config.get('tempo_resolution', 65536)
        self.tempo_factor = timer_period_us * timer_count * tempo_resolution

        self.gm_instruments = self._read_instruments(config)
        self.sample_octaves = self._read_octaves(config)

        # Build opcode dispatch table from config
        self.opcode_dispatch = self._build_opcode_dispatch()

    def _build_opcode_dispatch(self) -> Dict[int, Dict]:
        """Build opcode dispatch table from YAML config.

        Maps opcode values to their semantics and parameter information.
        For two-byte opcodes with 0xFE prefix, the full opcode is (0xFE << 8) | subcode.

        Returns:
            Dictionary mapping opcode (int) to dict with keys:
                - semantic: str (e.g., "tempo", "volume", "unknown")
                - params: int (number of parameters, NOT including opcode byte)
                - value_param: int (index of main value parameter, default 0)
                - handler: str or None (special handling flag)
        """
        dispatch = {}
        opcodes_config = self.config.get('opcodes', {})

        for opcode_key, op_config in opcodes_config.items():
            opcode = self._parse_int_key(opcode_key)
            dispatch[opcode] = {
                'semantic': op_config.get('semantic', 'unknown'),
                'params': op_config.get('params', 0),
                'value_param': op_config.get('value_param', 0),
                'handler': op_config.get('handler', None)
            }

        # The game's own length tables are authoritative. They include the opcode (but
        # not the FE prefix); zero marks opcodes the driver handles separately.
        for base, lengths in ((0xA0, self.oplen), (0xFE00, self.fe_oplen[:0x20])):
            for i, length in enumerate(lengths):
                info = dispatch.get(base + i)
                if info and length and info['params'] != length - 1:
                    print(f"WARNING: Config gives opcode {base + i:02X} {info['params']} params, "
                          f"game table says {length - 1}", file=sys.stderr)
                    info['params'] = length - 1

        return dispatch

    def _find_sample(self, header: Dict, state: Pass2State, key: int) -> Optional[int]:
        """Find the sample that plays a note (see AKAOBase)."""
        split, number = state.instrument
        if state.percussion_mode:
            return header['drum_samples'].get(key)
        if split:
            regions = header['split_instruments'].get(number, [])
            if self.config.get('split_by_lowest_key'):  # Up to the last region that starts at or below the key
                above = next((i for i, (_, low, _) in enumerate(regions[1:]) if key < low), len(regions) - 1)
                return regions[above][0] if regions else None
            # The driver takes the first region that reaches the key, or the last one (FF8 8001B460, CC 80053094). After
            # a higher note it searches by the lower limits (CC 800530EC), which only matters where regions overlap or have a gap
            return next((sample for sample, _, high in regions if key <= high), regions[-1][0] if regions else None)
        return number

    @staticmethod
    def _parse_instrument_tables(data: bytes) -> Dict:
        """Read the song's sample set number, key split instruments and drum kit.

        Returns:
            Dict with keys:
                'sample_set': int - ID of the sample set loaded with the song (with sample_set_per_song in the YAML file, OWN_SET + song number)
                'split_instruments': instrument -> list of (sample, lowest key, highest key)
                'drum_samples': drum key -> sample
                'drum_pitches': drum key -> key at which the sample is played
        """
        sample_set, = struct.unpack_from('<H', data, 0x14)
        splits: Dict[int, List[Tuple[int, int, int]]] = {}
        drums: Dict[int, int] = {}
        pitches: Dict[int, int] = {}

        offset, = struct.unpack_from('<I', data, 0x30)
        if offset:
            table = 0x30 + offset
            for number, pointer in enumerate(struct.unpack_from('<16H', data, table)):
                if pointer == 0xFFFF or (pointer == 0 and number):
                    continue
                regions = splits.setdefault(number, [])
                pos = table + 0x20 + pointer
                while pos + 8 <= len(data) and any(data[pos:pos + 4]):
                    regions.append((data[pos], data[pos + 1], data[pos + 2]))
                    pos += 8

        offset, = struct.unpack_from('<I', data, 0x34)
        if offset:
            for key in range(128):
                entry = data[0x34 + offset + key * 8:][:8]
                if len(entry) == 8 and any(entry):
                    drums[key], pitches[key] = entry[0], entry[1]

        return {'sample_set': sample_set, 'split_instruments': splits, 'drum_samples': drums,
                'drum_pitches': pitches}

    def _read_rom_table(self, address: int, size: int, data_type: str) -> List[int]:
        """Read a table from the ROM image."""
        if not self.rom_data and not self.exe_iso_reader:
            raise ValueError("ROM data not provided for reading tables")

        # For PSX, handle RAM addresses and convert to file offsets
        if self.config.get('console_type') == 'psx':
            file_offset = self._psx_ram_to_file_offset(address)
        else:
            file_offset = address

        # Convert single char types to full names for clarity
        type_map = {
            'byte': 'B', 'B': 'B',
            'ubyte': 'B', 'unsigned char': 'B',
            'short': 'H', 'H': 'H', 'ushort': 'H',
            'int': 'I', 'I': 'I', 'uint': 'I'
        }
        format_char = type_map.get(data_type, data_type)

        item_size = struct.calcsize(format_char)
        bytes_to_read = size * item_size

        # Read from ISO if we have an ISO reader (more efficient than loading whole executable)
        if self.exe_iso_reader:
            data = self.exe_iso_reader._read_executable_bytes(file_offset, bytes_to_read)
        else:
            # Fall back to in-memory data if available
            data = self.rom_data[file_offset:file_offset + bytes_to_read]

        return list(struct.unpack(f'{size}{format_char}', data))

    def _psx_ram_to_file_offset(self, ram_address: int) -> int:
        """Convert PSX RAM address to file offset in the executable."""
        # PSX executables have a header at the start
        # Read the load address from the header (at offset 0x18)
        if len(self.rom_data) < 0x800:
            raise ValueError("PSX executable too small to have valid header")

        load_address = struct.unpack('<I', self.rom_data[0x18:0x1C])[0]

        original_address = ram_address

        # Strip 0x80000000 if present (KSEG0 address space marker)
        if ram_address >= 0x80000000:
            ram_address -= 0x80000000

        # Also strip load_address 0x80000000 marker if present
        if load_address >= 0x80000000:
            load_address -= 0x80000000

        # The executable code starts at offset 0x800 in the file
        # So: file_offset = (ram_address - load_address) + 0x800
        file_offset = (ram_address - load_address) + 0x800

        print(f"  Address conversion: RAM {original_address:08X} -> Load {load_address:08X} -> File offset {file_offset:08X}")

        return file_offset

    def parse_header(self, data: bytes, song_id: int = 0, use_alternate_pointers: bool = False) -> Dict:
        """Parse AKAO sequence header and compute track offsets."""
        if len(data) < 0x40:
            raise ValueError("Data too short for AKAO header")

        # First 0x20 bytes are the file header
        magic = data[0:4].decode('ascii', errors='ignore')
        seq_id = struct.unpack('<H', data[4:6])[0]
        length = struct.unpack('<H', data[6:8])[0]
        if seq_id != song_id:
            raise ValueError(f"Found song {seq_id:02X} instead of {song_id:02X}; check its location in the configuration")

        # Voice mask (channel usage) at 0x20
        voice_mask = struct.unpack('<I', data[0x20:0x24])[0]
        voice_count = bin(voice_mask).count('1')

        # Compute track offsets from voice mask
        track_offsets = []
        ptr = 0x40  # Voice pointers start at 0x40
        for v in range(32):
            if voice_mask & (1 << v):
                if ptr + 2 <= len(data):
                    # Pointer value is relative to its own position
                    track_offset_rel = struct.unpack('<H', data[ptr:ptr+2])[0]
                    absolute_offset = ptr + track_offset_rel
                    track_offsets.append(absolute_offset)
                    ptr += 2

        return {
            'magic': magic,
            'id': seq_id,
            'length': length,
            'voice_mask': voice_mask,
            'voice_count': voice_count,
            'track_offsets': track_offsets,
            **self._parse_instrument_tables(data),
            **({'sample_set': OWN_SET + struct.unpack_from('<H', data, 4)[0]} if self.config.get('sample_set_per_song') else {})
        }

    def get_track_offsets(self, data: bytes, header: Dict) -> List[int]:
        """Extract track pointer offsets from voice mask."""
        voice_mask = header['voice_mask']
        offsets = []

        # Voice pointers start at 0x40
        ptr = 0x40

        for v in range(32):
            if voice_mask & (1 << v):
                if ptr + 2 <= len(data):
                    # Pointer value is relative to its own position
                    track_offset_rel = struct.unpack('<H', data[ptr:ptr+2])[0]
                    absolute_offset = ptr + track_offset_rel
                    offsets.append(absolute_offset)
                    ptr += 2

        return offsets

    def _parse_track_pass1(self, data: bytes, offset: int, track_num: int,
                          instrument_table: List[int], vaddroffset: int = 0,
                          track_boundaries: Optional[Dict[int, Tuple[int, int]]] = None,
                          percussion_table: Optional[List[Dict]] = None) -> Tuple[List, List[IREvent]]:
        """Pass 1: Linear parse to build disassembly and intermediate representation.

        Args:
            data: Song data buffer
            offset: Offset into data where this track starts
            track_num: Track/voice number
            instrument_table: List of instrument IDs for this song
            percussion_table: Unused for AKAO format (SNES-specific)
            vaddroffset: Address offset for target address calculations (unused for PSX)
            track_boundaries: Track boundaries for GOTO validation (unused for PSX)

        Returns:
            Tuple of (disasm_lines, ir_events)
        """
        disasm = []
        ir_events = []

        # Track state (use config defaults)
        octave = self.default_octave
        tempo = self.default_tempo
        inst_id = 0  # Raw instrument ID
        furthest_target = 0  # Highest jump target seen; data up to here is reachable

        # Find end of track (next track start or end of data)
        track_end = len(data)

        p = offset
        disasm.append(f"Voice {track_num:02X}:")

        while p < track_end:
            if p >= len(data):
                disasm.append(f"  Warning: Reached end of data at {p:08X}")
                break

            cmd = data[p]
            line = f"  {p:08X}:  {cmd:02X} "
            p += 1

            # Note/tie/rest (0x00-0x9F, 0xF0-0xFD)
            if cmd < 0xA0 or (0xF0 <= cmd <= 0xFD):
                if cmd < 0xA0:
                    # Encoded note: notenum = cmd // 11, duration = durtbl[cmd % 11]
                    notenum = cmd // 0x0B
                    dur_idx = cmd % 0x0B
                    if dur_idx >= len(self.duration_table):
                        disasm.append(f"  Error: Invalid duration index {dur_idx}")
                        break
                    dur = self.duration_table[dur_idx]
                    line += "            "
                else:
                    # Extended note: F0-FD = notenum 0-13, next byte = duration
                    if p >= len(data):
                        disasm.append("  Error: Unexpected end of data reading duration")
                        break
                    notenum = cmd - 0xF0
                    dur = data[p]
                    line += f"{dur:02X}          "
                    p += 1

                if notenum < 12:
                    # Note
                    line += f"Note {NOTE_NAMES[notenum]} ({notenum:02d}) "

                    # Create IR note event (note_num is 0-11, Pass 2 will apply octave)
                    # Store native duration (no scaling, no gate)
                    # Scaling and gate will be applied in Pass 2
                    note_duration = dur
                    event = make_note(p - 1, notenum, note_duration)
                    event.metadata = {
                        'track_num': track_num,
                        'inst_id': inst_id,
                        'octave': octave  # Store current octave for debugging
                    }
                    ir_events.append(event)
                elif notenum == 12:
                    # Tie - create IR tie event (Pass 2 will extend previous note)
                    line += "Tie          "
                    # Store native duration (no scaling)
                    tie_duration = dur
                    event = make_tie(p - 1, tie_duration)
                    ir_events.append(event)
                else:
                    # Rest
                    line += "Rest         "
                    # Store native duration (no scaling)
                    rest_duration = dur
                    event = make_rest(p - 1, rest_duration)
                    ir_events.append(event)

                ir_events[-1].metadata['explicit_length'] = cmd >= 0xF0
                line += f"Dur {dur:02X}"
                # Note: total_time tracking removed - Pass 2 will calculate timing

            # Build full opcode (handle FE prefix for two-byte opcodes)
            else:
                p_start = p - 1  # Position of opcode byte

                if cmd == 0xFE:
                    # Two-byte opcode: FE prefix
                    if p >= len(data):
                        disasm.append("  Error: Unexpected end of data reading FE opcode")
                        break
                    op1 = data[p]
                    full_opcode = (cmd << 8) | op1
                    line += f"{op1:02X} "
                    p += 1
                else:
                    # Single-byte opcode
                    full_opcode = cmd

                # Look up opcode info in dispatch table
                op_info = self.opcode_dispatch.get(full_opcode)
                if op_info is None:
                    # Opcode not in table - parsing failure, warn
                    print(f"WARNING: Opcode 0x{full_opcode:04X} not in dispatch table at offset {p_start:08X}", file=sys.stderr)
                    operands = []
                    event = make_unknown(p_start, full_opcode, operands)
                    ir_events.append(event)
                    line += "UNKNOWN"
                else:
                    # Read operands based on params count
                    num_params = op_info['params']
                    operands = []

                    if num_params > 0:
                        if p + num_params > len(data):
                            disasm.append(f"  Error: Not enough data for opcode 0x{full_opcode:04X}")
                            break
                        operands = list(data[p:p+num_params])
                        p += num_params

                    # Format operands for disassembly
                    line += ' '.join(f"{op:02X}" for op in operands)
                    if cmd == 0xFE:
                        line += '   ' * (3 - len(operands))
                        line += self.FE_OPCODE_NAMES.get(full_opcode & 0xFF, f"FE_{full_opcode & 0xFF:02X}")
                    else:
                        line += '   ' * (4 - len(operands))
                        line += self.OPCODE_NAMES.get(cmd, f"OP_{cmd:02X}")

                    # Dispatch by semantic tag
                    semantic = op_info['semantic']

                    if semantic == "unknown":
                        # Known unknown opcode (listed in table) - silent
                        event = make_unknown(p_start, full_opcode, operands)
                        ir_events.append(event)

                    elif semantic == "tempo":
                        tempo = operands[0] | (operands[1] << 8)
                        bpm = (60_000_000.0 * tempo) / self.tempo_factor
                        line += f" {bpm:.1f} bpm"
                        event = make_tempo(p_start, bpm, operands)
                        ir_events.append(event)

                    elif semantic == "call_sub":
                        # Signed 16-bit offset relative to the first operand byte. The subroutine may follow the
                        # voice's last jump back
                        target_offset = p - 2 + struct.unpack('<h', bytes(operands))[0]
                        line += f" -> 0x{target_offset:04X}"
                        furthest_target = max(furthest_target, target_offset)
                        ir_events.append(make_call(p_start, target_offset, operands))

                    elif semantic == "conditional_branch":
                        # Value, then 16-bit offset relative to the offset field
                        target_offset = p - 2 + struct.unpack('<h', bytes(operands[1:3]))[0]
                        line += f" -> 0x{target_offset:04X}"
                        furthest_target = max(furthest_target, target_offset)
                        ir_events.append(make_game_jump(p_start, operands[0], target_offset, operands))

                    elif semantic == "return_sub":
                        ir_events.append(make_return(p_start))
                        if furthest_target < p:
                            disasm.append(line)
                            break

                    elif semantic == "goto":
                        # Signed 16-bit little-endian offset relative to first operand byte
                        rel_offset = struct.unpack('<h', bytes(operands[0:2]))[0]
                        if cmd == 0xFE:
                            operand_start = p_start + 2  # FE + subcode + operands
                        else:
                            operand_start = p_start + 1  # cmd + operands
                        target_offset = operand_start + rel_offset
                        line += f" -> 0x{target_offset:04X}"

                        event = make_goto(p_start, target_offset, operands)
                        ir_events.append(event)

                        # For backwards GOTO (loop), end disassembly here unless an
                        # earlier jump leads past it
                        furthest_target = max(furthest_target, target_offset)
                        if furthest_target < p:
                            disasm.append(line)
                            break

                    elif semantic in ("patch_change", "split_patch_change"):
                        inst_id = operands[0]
                        ir_events.append(make_patch_change(p_start, inst_id, operands=operands,
                                                           split=semantic == "split_patch_change"))

                    elif semantic == "utility_duration":
                        event = make_utility_duration(p_start, operands[0], operands)
                        ir_events.append(event)

                    elif semantic == "fixed_duration":
                        event = make_fixed_duration(p_start, struct.unpack('b', bytes(operands))[0], operands)
                        ir_events.append(event)

                    elif semantic in ("transpose_set", "transpose_change"):
                        event = make_transpose(p_start, struct.unpack('b', bytes(operands))[0],
                                               semantic == "transpose_change", operands)
                        ir_events.append(event)

                    elif semantic == "set_octave":
                        octave = operands[0]
                        event = make_octave_set(p_start, octave, operands)
                        ir_events.append(event)

                    elif semantic == "inc_octave":
                        octave += 1
                        event = make_octave_inc(p_start)
                        ir_events.append(event)

                    elif semantic == "dec_octave":
                        octave -= 1
                        event = make_octave_dec(p_start)
                        ir_events.append(event)

                    elif semantic == "expression":
                        event = make_volume(p_start, signed_byte(operands[0]) / 127.0, operands)
                        ir_events.append(event)

                    elif semantic == "loop_start":
                        ir_events.append(make_loop_start(p_start))

                    elif semantic == "loop_end":
                        event = make_loop_end(p_start, loop_count=operands[0] or 256)
                        ir_events.append(event)

                    elif semantic == "loop_always":
                        ir_events.append(make_loop_end(p_start))
                        if furthest_target < p:
                            disasm.append(line)
                            break

                    elif semantic in ("loop_branch", "loop_break"):
                        # Play count, then 16-bit offset relative to the offset field
                        rel_offset = struct.unpack('<h', bytes(operands[1:3]))[0]
                        target_offset = p - 2 + rel_offset
                        furthest_target = max(furthest_target, target_offset)
                        line += f" -> 0x{target_offset:04X}"
                        make = make_loop_branch if semantic == "loop_branch" else make_loop_break
                        ir_events.append(make(p_start, operands[0] or 256, target_offset, operands))

                    elif semantic == "halt":
                        event = make_halt(p_start, operands)
                        ir_events.append(event)
                        if furthest_target < p:
                            disasm.append(line)
                            break

                    elif semantic == "time_signature":
                        denom_val = 0xC0 / operands[0] if operands[0] != 0 else 0
                        line += f" ({operands[1]}/{int(denom_val)})"
                        event = make_time_signature(p_start, operands[0], operands[1], operands)
                        ir_events.append(event or make_unknown(p_start, full_opcode, operands))

                    elif semantic == "expression_fade":
                        # Expression fade over time
                        event = make_volume_fade(p_start, operands[0] or 256, signed_byte(operands[1]) / 127.0, operands)
                        ir_events.append(event)

                    elif semantic == "track_volume":
                        # Per-track volume (0xA3)
                        volume = operands[0]
                        event = make_master_volume(p_start, volume / 127.0, operands)
                        ir_events.append(event)

                    elif semantic == "track_volume_fade":
                        # Track volume fade (CC FE 12)
                        event = make_volume_fade(p_start, operands[0] or 256, operands[1] / 127.0, operands)
                        event.metadata = {'is_track_volume': True}
                        ir_events.append(event)

                    elif semantic == "pan":
                        # Stereo pan (0xAA)
                        event = make_pan(p_start, pan_to_midi(operands[0]), operands)
                        ir_events.append(event)

                    elif semantic == "pan_fade":
                        # Pan fade over time (0xAB)
                        event = make_pan_fade(p_start, operands[0] or 256, pan_to_midi(operands[1]), operands)
                        ir_events.append(event)

                    elif semantic == "pitch_bend":
                        # Absolute pitch bend (0xD8)
                        bend_value = operands[0]
                        # Create IR event (will be implemented in ir_events.py)
                        event = make_unknown(p_start, full_opcode, operands)
                        event.metadata = {'semantic': 'pitch_bend', 'value': bend_value, 'is_relative': False}
                        ir_events.append(event)

                    elif semantic == "pitch_bend_add":
                        # Relative pitch bend (0xD9)
                        bend_delta = operands[0]
                        event = make_unknown(p_start, full_opcode, operands)
                        event.metadata = {'semantic': 'pitch_bend', 'value': bend_delta, 'is_relative': True}
                        ir_events.append(event)

                    elif semantic == "pitch_slide":
                        # Slide of the next note (0xA4)
                        ir_events.append(make_pitch_slide(p_start, operands[0] or 256, signed_byte(operands[1]), operands))

                    elif semantic == "portamento_on":
                        # Every note slides from the one before (0xDA)
                        ir_events.append(make_portamento_on(p_start, [operands[0] or 256]))

                    elif semantic == "vibrato_on":
                        # Enable vibrato with parameters
                        event = make_vibrato_on(p_start, operands)
                        ir_events.append(event)

                    elif semantic == "vibrato_off":
                        # Disable vibrato
                        event = make_vibrato_off(p_start)
                        ir_events.append(event)

                    elif semantic == "tremolo_on":
                        # Enable tremolo with parameters
                        event = make_tremolo_on(p_start, operands)
                        ir_events.append(event)

                    elif semantic == "tremolo_off":
                        # Disable tremolo
                        event = make_tremolo_off(p_start)
                        ir_events.append(event)

                    elif semantic == "reverb_on":
                        # Enable reverb
                        event = make_unknown(p_start, full_opcode, operands)
                        event.metadata = {'semantic': 'reverb_on'}
                        ir_events.append(event)

                    elif semantic == "reverb_off":
                        # Disable reverb
                        event = make_unknown(p_start, full_opcode, operands)
                        event.metadata = {'semantic': 'reverb_off'}
                        ir_events.append(event)

                    elif semantic == "reverb_depth" or semantic == "reverb_volume":
                        # Set reverb depth/volume
                        reverb_value = operands[0]
                        event = make_unknown(p_start, full_opcode, operands)
                        event.metadata = {'semantic': 'reverb_depth', 'value': reverb_value}
                        ir_events.append(event)

                    elif semantic == "slur_on":
                        # Enable legato/slur mode
                        event = make_slur_on(p_start)
                        ir_events.append(event)

                    elif semantic == "slur_off":
                        # Disable legato/slur mode
                        event = make_slur_off(p_start)
                        ir_events.append(event)
                        if full_opcode == 0xDB:
                            ir_events.append(make_portamento_off(p_start))
                        elif full_opcode == 0xCB:
                            ir_events.append(IREvent(IREventType.NOISE, p_start, value=0))

                    elif semantic in ("early_release_on", "early_release_off"):
                        ir_events.append(make_early_release(p_start, semantic == "early_release_on"))

                    elif semantic == "percussion_mode_on":
                        # Enable percussion mode
                        event = make_percussion_mode_on(p_start)
                        ir_events.append(event)

                    elif semantic == "percussion_mode_off":
                        # Disable percussion mode
                        event = make_percussion_mode_off(p_start)
                        ir_events.append(event)

                    elif semantic in ("noise_on", "noise_off"):
                        ir_events.append(IREvent(IREventType.NOISE, p_start, value=int(semantic == "noise_on")))

                    # For all other semantic tags, no special handling yet
                    # (will be implemented as needed)

            # Add all lines to disasm (no loop filtering in Pass 1)
            disasm.append(line)

        return disasm, ir_events


class AKAOFF7(AKAOBase):
    """Handler for FF7 AKAO format.

    FF7 uses a unique AKAO format variant:
    - Voice mask at offset 0x00 (not 0x20)
    - Voice pointers at offset 0x04 (not 0x40)
    - Voice pointers are relative to ptr+2 (not ptr position)
    - No FE-prefixed extended opcodes
    - Direct tempo opcode (0xE8) instead of FE 00
    """

    # Drum kits have 12 entries, one per note name. This octave only puts them in the GM drum range.
    DRUM_OCTAVE = 3
    PATCH_ENDS_DRUMS = False  # Each drum note loads its own sample (800310CC)
    SPLIT_PATCH: Optional[int] = None  # Opcode that changes to a key split instrument

    HALTS = {0xA0, *range(0xE0, 0xE8), 0xFA, 0xFB, 0xFC, 0xFF}  # All but A0 are unused opcodes, which end the track

    # Opcode names (FF7-specific)
    OPCODE_NAMES = {
        0xA0: 'Halt', 0xA1: 'Program Change',
        0xA2: 'Utility Duration', 0xA3: 'Set Track Vol', 0xA4: 'Pitch Slide',
        0xA5: 'Set Octave', 0xA6: 'Inc Octave', 0xA7: 'Dec Octave',
        0xA8: 'Set Expression', 0xA9: 'Expression Fade',
        0xAA: 'Set Pan', 0xAB: 'Pan Fade', 0xAC: 'Noise Clock',
        0xAD: 'Set Attack', 0xAE: 'Set Decay', 0xAF: 'Set Sustain Level', 0xB0: 'Set Decay and SusLvl',
        0xB1: 'Set Sustain Rate', 0xB2: 'Set Release', 0xB3: 'Reset ADSR',
        0xB4: 'Vibrato On', 0xB5: 'Vibrato Depth', 0xB6: 'Vibrato Off', 0xB7: 'Set Attack Mode',
        0xB8: 'Tremolo On', 0xB9: 'Tremolo Depth', 0xBA: 'Tremolo Off', 0xBB: 'Set Sustain Rate Mode',
        0xBC: 'Ping-pong On', 0xBD: 'Ping-pong Depth', 0xBE: 'Ping-pong Off', 0xBF: 'Set Release Mode',
        0xC0: 'Set Transpose', 0xC1: 'Change Transpose', 0xC2: 'Reverb On', 0xC3: 'Reverb Off',
        0xC4: 'Noise On', 0xC5: 'Noise Off', 0xC6: 'FM On', 0xC7: 'FM Off',
        0xC8: 'Begin Repeat', 0xC9: 'End Repeat', 0xCA: 'Repeat Always', 0xCB: 'Effects Off',
        0xCC: 'Slur on', 0xCD: 'Slur off', 0xCE: 'Noise On, Delayed', 0xCF: 'Noise Toggle Delay',
        0xD0: 'Full Length Notes On', 0xD1: 'Full Length Notes Off',
        0xD2: 'FM On, Delayed', 0xD3: 'FM Toggle Delay',
        0xD4: 'Vibrato Active', 0xD5: 'Vibrato Inactive', 0xD6: 'Tremolo Active', 0xD7: 'Tremolo Inactive',
        0xD8: 'Set Detune', 0xD9: 'Change Detune', 0xDA: 'Portamento On', 0xDB: 'Portamento Off',
        0xDC: 'Fixed Duration', 0xDD: 'Vibrato Fade', 0xDE: 'Tremolo Fade', 0xDF: 'Ping-pong Fade',
        0xE8: 'Set Tempo', 0xE9: 'Tempo Fade', 0xEA: 'Set Reverb Depth', 0xEB: 'Reverb Depth Fade',
        0xEC: 'Percussion Mode On', 0xED: 'Percussion Mode Off',
        0xEE: 'Goto', 0xEF: 'Goto If Game Asks', 0xF0: 'Conditional Repeat',
        0xF1: 'Conditional Repeat', 0xF2: 'Patch Change Without Release', 0xF3: 'Unknown Flag',
        0xF4: 'Second Voice On', 0xF5: 'Second Voice Off', 0xF6: 'Second Voice Balance',
        0xF7: 'Second Voice Balance Fade', 0xF8: 'Alternate Voice On', 0xF9: 'Alternate Voice Off',
        0xFD: 'Time Signature', 0xFE: 'Measure #',
        **dict.fromkeys(HALTS, 'Halt')
    }

    # Default values
    default_octave = 4
    default_velocity = 100
    default_tempo = 255

    def __init__(self, config: Dict, rom_data: bytes, exe_iso_reader=None):
        """Initialize FF7 AKAO handler."""
        self.config = config
        self.rom_data = rom_data
        self.exe_iso_reader = exe_iso_reader

        # Read configuration
        self.default_tempo = config.get('default_tempo', 255)
        self.default_octave = config.get('default_octave', 4)
        self.default_velocity = config.get('default_velocity', 100)
        self.gm_instruments = self._read_instruments(config)
        self.sample_octaves = self._read_octaves(config)

        # Tempo calculation
        self.tempo_factor = config.get('tempo_factor', 13107200000)

        # Duration table (hardcoded from ff7mus.pl)
        self.duration_table = config.get('duration_table', {}).get('values', [
            0xC0, 0x60, 0x30, 0x18, 0x0C, 0x06,
            0x03, 0x20, 0x10, 0x08, 0x04
        ])

        # Opcode length table for 0xA0-0xFF, the same as in the game (SCUS_941.63, 80049948)
        self.oplen = [
            0,2,2,2,3,2,1,1,  # A0-A7
            2,3,2,3,2,2,2,2,  # A8-AF
            3,2,2,1,4,2,1,2,  # B0-B7
            4,2,1,2,3,2,1,2,  # B8-BF
            2,2,1,1,1,1,1,1,  # C0-C7
            1,0,0,0,1,0,2,2,  # C8-CF
            1,0,2,2,1,1,1,1,  # D0-D7
            2,2,2,0,2,3,3,3,  # D8-DF
            0,0,0,0,0,0,0,0,  # E0-E7
            3,4,3,4,3,1,0,0,  # E8-EF
            0,0,2,1,3,1,2,3,  # F0-F7
            2,1,0,0,0,3,3,0   # F8-FF
        ]

        # The game's zeros are opcodes its look-ahead code treats specially. These lengths are from their handlers
        self.oplen[0xA0-0xA0] = 1  # halt
        self.oplen[0xC9-0xA0] = 2  # end repeat (has count operand)
        self.oplen[0xCA-0xA0] = 1  # repeat always
        self.oplen[0xCB-0xA0] = 1
        self.oplen[0xCD-0xA0] = 1  # slur off
        self.oplen[0xD1-0xA0] = 1  # halt
        self.oplen[0xDB-0xA0] = 1  # halt
        # Opcodes 0xE0-0xE7: halt (1 byte each)
        for i in range(0xE0, 0xE8):
            self.oplen[i-0xA0] = 1
        self.oplen[0xEE-0xA0] = 3  # goto (2-byte relative offset)
        self.oplen[0xEF-0xA0] = 4  # conditional goto
        self.oplen[0xF0-0xA0] = 4  # conditional repeat
        self.oplen[0xF1-0xA0] = 4  # conditional repeat
        self.oplen[0xFA-0xA0] = 1  # halt
        self.oplen[0xFB-0xA0] = 1  # halt
        self.oplen[0xFC-0xA0] = 1  # halt
        self.oplen[0xFF-0xA0] = 1  # halt

        # Note encoding
        self.note_divisor = config.get('note_divisor', 11)

    def parse_header(self, data: bytes, song_id: int = 0, use_alternate_pointers: bool = False) -> Dict:
        """Parse FF7 AKAO header.

        FF7 header structure (different from FF9):
        - 16 bytes: Magic "AKAO", ID, length, unknown
        - Voice mask at offset 0x00 in data section (32-bit)
        - Voice pointers start at offset 0x04
        """
        if len(data) < 0x40:
            raise ValueError("Data too short for FF7 AKAO header")

        # Parse 16-byte file header
        magic = data[0:4].decode('ascii', errors='ignore')
        song_id_from_header = struct.unpack('<H', data[4:6])[0]
        length = struct.unpack('<H', data[6:8])[0]

        # Voice mask at offset 0x10 (after 16-byte header)
        voice_mask = struct.unpack('<I', data[0x10:0x14])[0]

        # Count active voices
        voice_count = bin(voice_mask).count('1')

        # Compute track offsets from voice mask
        track_offsets = self.get_track_offsets(data, {'voice_mask': voice_mask})

        return {
            'magic': magic,
            'id': song_id_from_header,
            'length': length,
            'voice_mask': voice_mask,
            'voice_count': voice_count,
            'track_offsets': track_offsets,
            'sample_set': self.config.get('sample_sets', {}).get(song_id_from_header, 0)
        }

    def _find_sample(self, header: Dict, state: Pass2State, key: int) -> Optional[int]:
        """Find the sample that plays a note (see AKAOBase)."""
        if state.percussion_mode:
            return state.drums[key % 12][2] if state.drums else None
        return state.instrument[1]

    def get_track_offsets(self, data: bytes, header: Dict) -> List[int]:
        """Calculate voice/track offsets from FF7 header.

        FF7 voice pointers:
        - Start at offset 0x14 (after 16-byte header + 4-byte voice mask)
        - 2-byte relative offsets
        - Relative to pointer position + 2
        """
        voice_mask = header['voice_mask']
        track_offsets = []

        # Voice pointers start at 0x14
        ptr_offset = 0x14

        for voice_num in range(32):
            if voice_mask & (1 << voice_num):
                # Read 2-byte relative offset
                relative_offset = struct.unpack('<H', data[ptr_offset:ptr_offset+2])[0]

                # Calculate absolute offset: ptr_position + relative_offset + 2
                absolute_offset = ptr_offset + relative_offset + 2

                track_offsets.append(absolute_offset)
                ptr_offset += 2

        return track_offsets

    @staticmethod
    def find_song(data: bytes, song_id: int) -> bytes:
        """Return a song from an LZS file that contains it."""
        content = decompress_lzs(data)
        start = content.find(b'AKAO' + struct.pack('<H', song_id))
        if start < 0:
            raise ValueError(f"Song {song_id:02X} is not in this file")
        length, = struct.unpack_from('<H', content, start + 6)
        return content[start:start + 0x10 + length]

    @staticmethod
    def _read_drums(data: bytes, table: int) -> List[Tuple[float, int, int, int]]:
        """Read the expression, pan, sample and key of the 12 drums."""
        entries = data[table:table + 60].ljust(60, b'\0')
        return [(level / (127 << 7), pan_to_midi(pan), sample, key) for sample, key, level, pan in struct.iter_unpack('<BBhB', entries)]

    def _read_command(self, data: bytes, p: int) -> Tuple[int, int, int]:
        """Read the command at p: its opcode, the bytes before its operands, and its length."""
        return data[p], 1, self.oplen[data[p] - 0xA0]

    def _parse_track_pass1(self, data: bytes, offset: int, track_num: int,
                          instrument_table: List[int], vaddroffset: int = 0,
                          track_boundaries: Optional[Dict[int, Tuple[int, int]]] = None,
                          percussion_table: Optional[List[Dict]] = None) -> Tuple[List[str], List[IREvent]]:
        """Parse FF7 AKAO track to IR events (Pass 1).

        Based on ff7mus.pl opcode parsing (lines 316-474).
        """
        disasm = []
        ir_events = []

        # Parse state
        p = offset
        octave = self.default_octave
        furthest_target = 0  # Highest jump target seen; data up to here is reachable

        max_offset = len(data)
        disasm.append(f"Voice {track_num:02X} at offset 0x{offset:04X}:")

        # Main parse loop
        while p < max_offset:
            cmd = data[p]
            line = f"  {p:04X}:  {cmd:02X} "

            if cmd < 0xA0:
                # Note/tie/rest
                notenum, dur_idx = divmod(cmd, self.note_divisor)
                dur = self.duration_table[dur_idx] if dur_idx < len(self.duration_table) else 0x0C

                line += "            "
                if notenum < 12:
                    line += f"Note {NOTE_NAMES[notenum]} ({notenum:02d}) Dur {dur:02X}"
                    ir_events.append(make_note(p, notenum, dur))
                elif notenum == 12:
                    line += f"Tie          Dur {dur:02X}"
                    ir_events.append(make_tie(p, dur))
                else:
                    line += f"Rest         Dur {dur:02X}"
                    ir_events.append(make_rest(p, dur))
                p += 1

            else:
                # Control opcode
                cmd, prefix, oplen = self._read_command(data, p)
                operands = list(data[p+prefix:p+oplen])
                if prefix > 1:
                    line += ' '.join(f'{b:02X}' for b in data[p+1:p+prefix]) + ' '
                p += oplen

                line += f"{' '.join(f'{b:02X}' for b in operands):<12}{self.OPCODE_NAMES.get(cmd, f'Unknown_{cmd:02X}')}"

                # Process opcode
                if cmd in self.HALTS:
                    ir_events.append(make_halt(p-oplen))
                    if furthest_target < p:
                        disasm.append(line)
                        break
                elif cmd in (0xA1, 0xF2) and operands:  # Program change
                    ir_events.append(make_patch_change(p-oplen, operands[0]))
                elif cmd == self.SPLIT_PATCH and len(operands) >= 2:
                    table = p + struct.unpack('<h', bytes(operands))[0]
                    line += f" ${table:04X}"
                    ir_events.append(make_patch_change(p-oplen, table, operands=operands, split=True))
                elif cmd == 0xA2 and operands:  # Utility duration
                    ir_events.append(make_utility_duration(p-oplen, operands[0]))
                elif cmd == 0xDC and operands:  # Fixed duration
                    ir_events.append(make_fixed_duration(p-oplen, struct.unpack('b', bytes(operands))[0], operands))
                elif cmd in (0xC0, 0xC1) and operands:  # Set/change transpose
                    ir_events.append(make_transpose(p-oplen, struct.unpack('b', bytes(operands))[0], cmd == 0xC1, operands))
                elif cmd == 0xA3 and operands:  # Track vol (CC7)
                    ir_events.append(make_master_volume(p-oplen, operands[0] / 127.0, operands))
                elif cmd == 0xA5 and operands:  # Set octave
                    octave = operands[0]
                    ir_events.append(make_octave_set(p-oplen, octave, operands))
                elif cmd == 0xA6:  # Inc octave
                    octave += 1
                    ir_events.append(make_octave_inc(p-oplen))
                elif cmd == 0xA7:  # Dec octave
                    octave -= 1
                    ir_events.append(make_octave_dec(p-oplen))
                elif cmd == 0xA8 and operands:  # Expression (CC11)
                    ir_events.append(make_volume(p-oplen, signed_byte(operands[0]) / 127.0, operands))
                elif cmd == 0xA9 and len(operands) >= 2:  # Expression fade
                    ir_events.append(make_volume_fade(p-oplen, operands[0] or 256, signed_byte(operands[1]) / 127.0, operands))
                elif cmd == 0xAA and operands:  # Pan
                    ir_events.append(make_pan(p-oplen, pan_to_midi(operands[0]), operands))
                elif cmd == 0xAB and len(operands) >= 2:  # Pan fade
                    ir_events.append(make_pan_fade(p-oplen, operands[0] or 256, pan_to_midi(operands[1]), operands))
                elif cmd == 0xC8:  # Begin repeat
                    ir_events.append(make_loop_start(p-oplen))
                elif cmd == 0xC9 and operands:  # End repeat
                    ir_events.append(make_loop_end(p-oplen, loop_count=operands[0] or 256))
                elif cmd == 0xCA:  # Repeat always
                    ir_events.append(make_loop_end(p-oplen))
                    if furthest_target < p:
                        disasm.append(line)
                        break
                elif cmd in (0xF0, 0xF1) and len(operands) >= 3:  # Conditional repeat
                    target = p + struct.unpack('<h', bytes(operands[1:3]))[0]
                    furthest_target = max(furthest_target, target)
                    line += f" ${target:04X}"
                    make = make_loop_branch if cmd == 0xF0 else make_loop_break
                    ir_events.append(make(p-oplen, operands[0] or 256, target, operands))
                elif cmd == 0xCC:  # Slur on
                    ir_events.append(make_slur_on(p-oplen))
                elif cmd == 0xA4 and len(operands) >= 2:  # Slide of the next note
                    ir_events.append(make_pitch_slide(p-oplen, operands[0] or 256, signed_byte(operands[1]), operands))
                elif cmd == 0xDA and operands:  # Portamento
                    ir_events.append(make_portamento_on(p-oplen, [operands[0] or 256]))
                elif cmd == 0xD0:  # Notes keep their full length, but each one starts anew
                    ir_events.append(make_roll_on(p-oplen))
                elif cmd in (0xCB, 0xCD, 0xD1, 0xDB):  # The look-ahead (800318BC) ends CC and D0 at any of these
                    ir_events.append(make_slur_off(p-oplen))
                    ir_events.append(make_roll_off(p-oplen))
                    if cmd == 0xDB:
                        ir_events.append(make_portamento_off(p-oplen))
                    elif cmd == 0xCB:
                        ir_events.append(IREvent(IREventType.NOISE, p-oplen, value=0))
                elif cmd in (0xC4, 0xC5):
                    ir_events.append(IREvent(IREventType.NOISE, p-oplen, value=int(cmd == 0xC4)))
                elif cmd == 0xE8 and len(operands) >= 2:  # Tempo
                    tempo_raw = operands[0] | (operands[1] << 8)
                    bpm = (60_000_000.0 * tempo_raw) / self.tempo_factor
                    line += f" ~{int(bpm)} bpm"
                    ir_events.append(make_tempo(p-oplen, bpm, operands))
                elif cmd == 0xE9 and len(operands) >= 3:  # Tempo fade
                    tempo_raw = operands[1] | (operands[2] << 8)
                    bpm = (60_000_000.0 * tempo_raw) / self.tempo_factor
                    line += f" to ~{int(bpm)} bpm"
                    ir_events.append(make_tempo_fade(p-oplen, operands[0], bpm, operands))
                elif cmd == 0xEC and len(operands) >= 2:  # Percussion mode on
                    table = p + struct.unpack('<h', bytes(operands))[0]
                    line += f" ${table:04X}"
                    ir_events.append(make_percussion_mode_on(p-oplen, self._read_drums(data, table), operands))
                elif cmd == 0xED:  # Percussion mode off
                    ir_events.append(make_percussion_mode_off(p-oplen))
                elif cmd == 0xEE and len(operands) >= 2:  # Goto
                    rel_offset = struct.unpack('<h', bytes(operands[0:2]))[0]
                    target = p + rel_offset
                    line += f" ${target:04X}"
                    ir_events.append(make_goto(p-oplen, target, operands))
                    furthest_target = max(furthest_target, target)
                    if furthest_target < p:  # Backwards goto - end disassembly
                        disasm.append(line)
                        break
                elif cmd == 0xFD and len(operands) >= 2:  # Time signature
                    denom = 0xC0 // operands[0] if operands[0] else 4
                    line += f" ({operands[1]}/{denom})"
                    event = make_time_signature(p-oplen, operands[0], operands[1], operands)
                    if event:
                        ir_events.append(event)
                elif cmd == 0xFE and len(operands) >= 2:  # Measure number
                    line += f" {operands[0] | (operands[1] << 8)}"

            disasm.append(line)

        return disasm, ir_events


class AKAODungeon(AKAOFF7):
    """Handler for Chocobo's Mysterious Dungeon (AKAO version 1.2), which is close to FF7's.

    - Songs are compressed, in another way than FF7's
    - FF7's commands E8-FF come after an FC, with other numbers
    - Key split instruments, whose tables are among the voices' data
    """

    START_VOLUME = 110 / 127  # 8005FE28
    SPLIT_PATCH = 0x114

    # FC subcodes. Those that do the same as a command of FF7 get its number, the others get 0x100 + their own
    SUBCODES = {**{sub: 0xE8 + sub for sub in range(0x12)}, 0x15: 0xFD, 0x16: 0xFE}
    # Lengths without the FC (80081158). The game's table has zeros for 12, 17 and 18, which look-ahead code doesn't know
    SUBCODE_LENGTHS = [3, 4, 3, 4, 3, 1, 3, 4, 4, 4, 2, 5, 3, 1, 2, 3, 2, 1, 3, 1, 3, 3, 3, 2, 3]

    HALTS = {0xA0, *range(0xE1, 0x100)} - {*SUBCODES.values()}
    OPCODE_NAMES = {
        **AKAOFF7.OPCODE_NAMES, 0xE0: 'Unknown Flag', 0xF3: 'Sound Effect',
        0x112: 'Track Vol Fade', 0x113: 'Halt', SPLIT_PATCH: 'Split Patch Change',
        0x117: 'Third Voice Balance', 0x118: 'Third Voice Balance Fade', 0x1FF: 'Halt'
    }

    @staticmethod
    def unpack(data: bytes) -> bytes:
        """Unpack a song: its packed length with these 2 bytes, then groups of 8 items led by a flag byte (8003299C)."""
        end, = struct.unpack_from('<H', data)
        out = bytearray()
        p = 2
        while p < end:
            flags = data[p] | 0x100
            p += 1
            while flags > 1 and p < end:
                if flags & 1:  # A byte as it is
                    out.append(data[p])
                    p += 1
                else:  # A copy from a 1024-byte ring buffer, which starts out as zeros
                    copy, = struct.unpack_from('<H', data, p)
                    p += 2
                    distance = (len(out) - 66 - copy) & 0x3FF or 0x400
                    for _ in range((copy >> 10) + 3):
                        out.append(out[-distance] if distance <= len(out) else 0)
                flags >>= 1
        return bytes(out)

    def _read_command(self, data: bytes, p: int) -> Tuple[int, int, int]:
        """Read a command (see AKAOFF7)."""
        if data[p] != 0xFC:
            return (data[p], 1, self.oplen[data[p] - 0xA0]) if data[p] <= 0xE0 else (0xFF, 1, 1)  # E1-FF end the track
        sub = data[p + 1]
        if sub >= len(self.SUBCODE_LENGTHS):
            return 0xFF, 2, 2
        return self.SUBCODES.get(sub, 0x100 + sub), 2, 1 + self.SUBCODE_LENGTHS[sub]

    def parse_header(self, data: bytes, song_id: int = 0, use_alternate_pointers: bool = False) -> Dict:
        """Parse the header and find the key split instruments and drum kits that the voices use."""
        header = super().parse_header(data, song_id, use_alternate_pointers)
        if header['id'] != song_id & 0xFF:  # Two songs have the number 13, so one of them is 113 here
            raise ValueError(f"Found song {header['id']:02X} instead of {song_id:02X}; check its location in the configuration")
        splits: Dict[int, List[Tuple[int, int, int]]] = {}
        pitches: Dict[int, int] = {}
        for offset in header['track_offsets']:
            for event in self._parse_track_pass1(data, offset, 0, [])[1]:
                if event.type == IREventType.PATCH_CHANGE and event.metadata['split']:
                    assert event.inst_id is not None
                    regions = splits[event.inst_id] = []
                    pos = event.inst_id
                    while pos + 8 <= len(data) and data[pos] < 0x80:  # Sample, lowest and highest key, envelope
                        regions.append((data[pos], data[pos + 1], data[pos + 2]))
                        pos += 8
                elif event.type == IREventType.PERCUSSION_MODE_ON:
                    for i, drum in enumerate(event.metadata['drums']):
                        pitches.setdefault(self.DRUM_OCTAVE * 12 + i, drum[3])
        return {**header, 'split_instruments': splits, 'drum_pitches': pitches}

    def _find_sample(self, header: Dict, state: Pass2State, key: int) -> Optional[int]:
        """Find the sample that plays a note (see AKAOBase)."""
        split, number = state.instrument
        if state.percussion_mode or not split:
            return super()._find_sample(header, state, key)
        # As in the later games: 80063368, or 8006347C after a higher note
        regions = header['split_instruments'].get(number, [])
        return next((sample for sample, _, high in regions if key <= high), regions[-1][0] if regions else None)
