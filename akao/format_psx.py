"""
PSX music format handler for AKAO-based games.
Supports FF7, FF8, FF9, Chrono Cross via config-driven architecture.
"""

import io
import struct
import sys
from typing import List, Tuple, Dict, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from extractor import SequenceExtractor

# Import base classes
from format_base import SequenceFormat, NOTE_NAMES, Pass2State, create_render_strategy, linear_to_midi

# Import IR event classes
from ir_events import (
    IREvent, IREventType,
    make_note, make_rest, make_tie, make_tempo, make_tempo_fade,
    make_octave_set, make_octave_inc, make_octave_dec,
    make_volume, make_volume_fade, make_pan_fade,
    make_patch_change, make_time_signature, make_loop_start, make_loop_end, make_loop_branch, make_loop_break, make_goto,
    make_vibrato_on, make_vibrato_off, make_tremolo_on, make_tremolo_off,
    make_slur_on, make_slur_off, make_roll_on, make_roll_off,
    make_staccato, make_utility_duration, make_master_volume, make_volume_multiplier,
    make_percussion_mode_on, make_percussion_mode_off, make_halt, make_unknown
)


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


class AKAOBase(SequenceFormat):
    """Base class for PSX AKAO formats with shared Pass 2 and loop analysis logic."""

    # Default values (subclasses should override in __init__ if needed)
    default_octave = 4
    default_velocity = 100
    default_tempo = 120

    # Attributes that subclasses must initialize
    config: Dict
    rom_data: bytes
    exe_iso_reader: Optional['SequenceExtractor'] = None
    patch_map: Dict[int, Dict]  # Optional patch mapping

    CONTROL_FLOW = (IREventType.LOOP_START, IREventType.LOOP_END, IREventType.LOOP_BRANCH,
                    IREventType.LOOP_BREAK, IREventType.GOTO)

    def _next_index(self, ir_events: List[IREvent], i: int,
                    loop_stack: List[List[int]]) -> Optional[int]:
        """Execute the control flow event at index i.

        Follows the driver code, which is the same in FF8, FF9 and Chrono Cross
        (SLUS_010.41 0x8005545C-0x8005567B). The octave is not restored on repeat.

        Args:
            ir_events: IR events for the track
            i: Index of a CONTROL_FLOW event
            loop_stack: [start index, completed plays] per open loop; modified in place

        Returns:
            Index of the next event to execute, or None to stop the track
        """
        event = ir_events[i]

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

    @staticmethod
    def _is_endless_jump(event: IREvent, i: int, next_idx: int) -> bool:
        """Check if a control flow event jumps back unconditionally (song loop)."""
        if event.type == IREventType.GOTO:
            return next_idx <= i
        return event.type == IREventType.LOOP_END and event.loop_count is None

    def _analyze_track_loops(self, ir_events: List[IREvent]) -> Dict:
        """Find the song loop by executing the track's control flow.

        Returns:
            Same keys as SequenceFormat._analyze_track_loops
        """
        time_now = 0
        arrival: Dict[int, int] = {}  # Time each event was first reached
        loop_stack: List[List[int]] = []
        i = 0
        for _ in range(max(len(ir_events) * 200, 10000)):
            if i >= len(ir_events) or ir_events[i].type == IREventType.HALT:
                break
            event = ir_events[i]
            arrival.setdefault(i, time_now)

            if event.type not in self.CONTROL_FLOW:
                if event.is_note_event():
                    assert event.duration is not None
                    time_now += event.duration
                i += 1
                continue

            next_idx = self._next_index(ir_events, i, loop_stack)
            if next_idx is None:
                break
            if self._is_endless_jump(event, i, next_idx) and next_idx in arrival:
                intro_time = arrival[next_idx]
                loop_time = time_now - intro_time
                if loop_time == 0:
                    break  # Idle loop that parks the track
                return {
                    'has_backwards_goto': True,
                    'intro_time': intro_time,
                    'loop_time': loop_time,
                    'goto_target_idx': next_idx,
                    'target_time': intro_time + 2 * loop_time
                }
            i = next_idx

        return {
            'has_backwards_goto': False,
            'intro_time': 0,
            'loop_time': 0,
            'goto_target_idx': None,
            'target_time': 0
        }

    def _calculate_adjusted_velocity(self, base_velocity: int,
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

    def _calculate_fade_delta(self, start_value, target_value, duration_ticks):
        """Calculate per-tick delta for parameter fade (SPC-style).

        This implements the SPC fade algorithm:
        delta = (target - start) / duration

        Used for VOLUME_FADE internal fade state in velocity strategy.

        Args:
            start_value: Current parameter value (any range)
            target_value: Target parameter value (same range as start)
            duration_ticks: Fade duration in native ticks

        Returns:
            float: Delta to add/subtract per tick
        """
        if duration_ticks <= 0:
            return 0.0
        return float(target_value - start_value) / float(duration_ticks)

    def _resolve_patch_info(self, inst_id: int) -> Tuple[int, int, str]:
        """Look up GM patch, transpose, and annotation for instrument.

        Args:
            inst_id: Instrument ID from opcode

        Returns:
            Tuple of (gm_patch, transpose_octaves, disasm_annotation)
        """
        if hasattr(self, 'patch_map') and inst_id in self.patch_map:
            patch_info = self.patch_map[inst_id]
            gm_patch = patch_info['gm_patch']
            transpose_octaves = patch_info.get('transpose', 0)

            if gm_patch < 0:
                annotation = f" -> PERC key={abs(gm_patch)}"
            else:
                annotation = f" -> GM patch {gm_patch}"
        else:
            gm_patch = 0
            transpose_octaves = 0
            annotation = ""

        return gm_patch, transpose_octaves, annotation

    def _parse_track_pass2(self, all_track_data: Dict, start_voice_num: int,
                          target_loop_time: int = 0) -> List[Dict]:
        """Pass 2: Expand IR events with loop execution to generate MIDI events.

        Args:
            all_track_data: Complete track data from parse_all_tracks() (includes state.loop_info per track)
            start_voice_num: Starting voice/track number to execute from
            target_loop_time: Target playthrough time in ticks (0 = no loop expansion)

        Returns:
            List of MIDI event dictionaries
        """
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
            velocity=self.default_velocity,
            tempo=self.default_tempo,
            current_channel=start_voice_num,

            # References
            current_voice_num=start_voice_num,
            ir_events=all_track_data['tracks'][start_voice_num]['ir_events'],
            loop_info=all_track_data['tracks'][start_voice_num].get('loop_info', {})
        )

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

        loop_stack: List[List[int]] = []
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

            event = state.ir_events[state.i]

            if event.type == IREventType.NOTE:
                # Generate MIDI note
                assert event.note_num is not None and event.duration is not None, "NOTE event must have note_num and duration"
                note_num = event.note_num
                dur = event.duration  # Native duration from Pass 1

                # Apply state.octave and transposition
                midi_note = (state.octave * 12) + note_num + (state.transpose_octaves * 12)
                midi_note = max(0, min(127, midi_note))

                # Get state.velocity from event metadata or current state
                base_velocity = event.metadata.get('velocity', state.velocity)

                # Apply volume multipliers
                adjusted_velocity = self._calculate_adjusted_velocity(
                    base_velocity, state.volume_multiplier, state.master_volume, state.velocity_scale,
                    state.apply_multiplier, state.apply_master_volume_config
                )

                # Use render strategy to determine note velocity and preamble events
                assert state.render_strategy is not None, "render_strategy must be initialized"
                note_velocity = state.render_strategy.get_note_velocity(state, adjusted_velocity)
                preamble_events = state.render_strategy.get_note_preamble_events(state, adjusted_velocity, state.current_channel)
                state.midi_events.extend(preamble_events)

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
                    gate_adjusted_dur = (native_duration - state.gate_time) * state.tick_scale

                state.midi_events.append({
                    'type': 'note',
                    'time': state.total_time,
                    'duration': gate_adjusted_dur,  # Adjusted for articulation
                    'written_duration': midi_dur,  # Full length, for notation
                    'note': midi_note,
                    'velocity': note_velocity,  # Uses strategy-determined state.velocity
                    'channel': state.current_channel
                })

                # ALWAYS advance time by FULL MIDI duration (unmodified by staccato/gate)
                state.total_time += midi_dur
                state.i += 1

            elif event.type == IREventType.REST:
                # Scale native duration to MIDI ticks
                assert event.duration is not None, "REST event must have duration"
                midi_dur = event.duration * state.tick_scale
                state.total_time += midi_dur
                state.i += 1

            elif event.type == IREventType.TIE:
                # Extend previous note
                # Scale native duration to MIDI ticks
                assert event.duration is not None, "TIE event must have duration"
                tie_dur = event.duration * state.tick_scale
                # Other events may lie between the note and the tie; a tie after a rest
                # has nothing to extend
                note = next((e for e in reversed(state.midi_events) if e['type'] == 'note'), None)
                if note and note['time'] + note['written_duration'] == state.total_time:
                    note['duration'] += tie_dur
                    note['written_duration'] += tie_dur
                state.total_time += tie_dur
                state.i += 1

            elif event.type == IREventType.PATCH_CHANGE:
                # Extract from IR event
                assert event.gm_patch is not None, "PATCH_CHANGE event must have gm_patch"
                gm_patch = event.gm_patch
                state.transpose_octaves = event.transpose

                # Percussion mode check
                if gm_patch < 0:
                    state.perc_key = abs(gm_patch)
                else:
                    state.perc_key = 0
                    state.midi_events.append({
                        'type': 'program_change',
                        'time': state.total_time,
                        'patch': gm_patch
                    })

                state.i += 1

            elif event.type == IREventType.TEMPO:
                # Tempo change - add to state.midi_events (will be placed on track 0)
                assert event.value is not None, "TEMPO event must have value"
                state.midi_events.append({
                    'type': 'tempo',
                    'time': state.total_time,
                    'tempo': event.value
                })
                state.tempo = event.value
                state.i += 1

            elif event.type == IREventType.TEMPO_FADE:
                # Tempo fade - generate state.tempo events at 2-tick intervals
                assert event.duration is not None and event.value is not None, "TEMPO_FADE must have duration and value"
                fade_duration = event.duration * state.tick_scale  # Convert to MIDI ticks
                target_tempo = event.value
                start_tempo = state.tempo

                # Generate interpolated state.tempo events
                fade_events = self._generate_fade_events(
                    'tempo', start_tempo, target_tempo, fade_duration, state.total_time
                )
                state.midi_events.extend(fade_events)

                # Update current state.tempo to target
                state.tempo = target_tempo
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
                # IR stores normalized value (0.0-1.0 float)
                assert event.value is not None, "VOLUME event must have value"
                state.velocity = int(event.value * 255)

                # Use render strategy to handle volume event
                assert state.render_strategy is not None, "render_strategy must be initialized"
                scaled_value = self._calculate_adjusted_velocity(
                    state.velocity, state.volume_multiplier, state.master_volume, state.velocity_scale,
                    state.apply_multiplier, state.apply_master_volume_config
                )
                volume_events = state.render_strategy.handle_volume_event(state, state.velocity, scaled_value, state.current_channel)
                state.midi_events.extend(volume_events)

                state.i += 1

            elif event.type == IREventType.PAN:
                # Update current pan value
                assert event.value is not None, "PAN event must have value"
                state.current_pan = int(event.value)
                # Generate immediate MIDI CC 10 pan event
                state.midi_events.append({
                    'type': 'controller',
                    'time': state.total_time,
                    'channel': state.current_channel,
                    'controller': 10,  # Pan CC
                    'value': state.current_pan
                })
                state.i += 1

            elif event.type == IREventType.VOLUME_FADE:
                # Volume fade - behavior depends on strategy
                assert event.duration is not None and event.value is not None, "VOLUME_FADE must have duration and value"

                target_volume_ir = int(event.value * 255)  # IR value (0.0-1.0) → 0-255
                fade_duration_native = event.duration  # Native ticks
                fade_duration_midi = fade_duration_native * state.tick_scale  # Convert to MIDI ticks
                start_volume_ir = state.velocity  # Current velocity state (IR value 0-255)

                # Scale BOTH start and target to MIDI range with multipliers
                start_volume_midi = self._calculate_adjusted_velocity(
                    start_volume_ir, state.volume_multiplier, state.master_volume, state.velocity_scale,
                    state.apply_multiplier, state.apply_master_volume_config
                )
                target_volume_midi = self._calculate_adjusted_velocity(
                    target_volume_ir, state.volume_multiplier, state.master_volume, state.velocity_scale,
                    state.apply_multiplier, state.apply_master_volume_config
                )

                # Use render strategy to handle volume fade
                assert state.render_strategy is not None, "render_strategy must be initialized"
                fade_events = state.render_strategy.handle_volume_fade(
                    state, start_volume_ir, target_volume_ir,
                    start_volume_midi, target_volume_midi,
                    fade_duration_midi, fade_duration_native,
                    state.current_channel,
                    self._generate_fade_events, self._calculate_fade_delta
                )
                state.midi_events.extend(fade_events)

                # Update velocity state to target (IR value) for all strategies
                state.velocity = int(target_volume_ir)

                state.i += 1

            elif event.type == IREventType.PAN_FADE:
                # Pan fade - generate CC 10 events at 2-tick intervals
                assert event.duration is not None and event.value is not None, "PAN_FADE must have duration and value"
                fade_duration = event.duration * state.tick_scale  # Convert to MIDI ticks
                target_pan = event.value
                start_pan = state.current_pan

                # Generate interpolated pan events
                fade_events = self._generate_fade_events(
                    'controller', start_pan, target_pan, fade_duration,
                    state.total_time, state.current_channel, 10  # CC 10 = pan
                )
                state.midi_events.extend(fade_events)

                # Update current pan to target
                state.current_pan = int(target_pan)
                state.i += 1

            elif event.type == IREventType.SLUR_ON:
                state.slur_enabled = True
                # Emit MIDI CC 68 (legato pedal) = 127
                state.midi_events.append({
                    'type': 'controller',
                    'time': state.total_time,
                    'controller': 68,  # Legato pedal CC
                    'value': 127
                })
                state.i += 1

            elif event.type == IREventType.SLUR_OFF:
                state.slur_enabled = False
                # Emit MIDI CC 68 (legato pedal) = 0
                state.midi_events.append({
                    'type': 'controller',
                    'time': state.total_time,
                    'controller': 68,  # Legato pedal CC
                    'value': 0
                })
                state.i += 1

            elif event.type == IREventType.ROLL_ON:
                state.roll_enabled = True
                state.i += 1

            elif event.type == IREventType.ROLL_OFF:
                state.roll_enabled = False
                state.i += 1

            elif event.type == IREventType.STACCATO:
                # Set staccato percentage for all subsequent notes
                assert event.value is not None, "STACCATO event must have value"
                state.staccato_percentage = int(event.value)
                state.i += 1

            elif event.type == IREventType.UTILITY_DURATION:
                # Pass 1 already applied this to the note, tie or rest that follows
                state.i += 1

            elif event.type == IREventType.MASTER_VOLUME:
                # Set master volume (SoM 0xF8) - global volume multiplier
                assert event.value is not None, "MASTER_VOLUME event must have value"
                state.master_volume = float(event.value)
                state.i += 1

            elif event.type == IREventType.VOLUME_MULTIPLIER:
                # Set volume multiplier (CT/FF3 0xF4) - per-track multiplier
                assert event.value is not None, "VOLUME_MULTIPLIER event must have value"
                state.volume_multiplier = float(event.value)
                state.i += 1

            elif event.type == IREventType.PERCUSSION_MODE_ON:
                # Percussion mode handling is done in Pass 1
                state.i += 1

            elif event.type == IREventType.PERCUSSION_MODE_OFF:
                # Percussion mode handling is done in Pass 1
                state.i += 1

            elif event.type in self.CONTROL_FLOW:
                next_idx = self._next_index(state.ir_events, state.i, loop_stack)
                if next_idx is None:
                    break  # Invalid target - halt

                if self._is_endless_jump(event, state.i, next_idx):
                    # Stop at the loop point if no loop playback was requested, or if
                    # the loop body takes no time (an idle loop that parks the track)
                    if target_loop_time <= 0 or endless_jump_times.get(state.i) == state.total_time:
                        break
                    endless_jump_times[state.i] = state.total_time
                state.i = next_idx

            elif event.type == IREventType.HALT:
                # End of track
                break

            else:
                # Unknown event type - skip
                state.i += 1

        return state.midi_events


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
        0xC0: 'trance(?) absolute', 0xC1: 'trance(?) relative',
        0xC2: 'Reverb On', 0xC3: 'Reverb Off',
        0xC4: 'Noise On', 0xC5: 'Noise Off',
        0xC6: 'FM On', 0xC7: 'FM Off',
        0xC8: 'Begin Repeat', 0xC9: 'End Repeat', 0xCA: 'Repeat Always',
        0xCC: 'Slur on', 0xCD: 'Slur off',
        0xD4: 'Vibrato Active', 0xD5: 'Vibrato Inactive',
        0xD6: 'Tremolo Active', 0xD7: 'Tremolo Inactive',
        0xD8: 'Set Pitch Bend', 0xD9: 'Add Pitch Bend',
        0xDD: 'Vibrato Fade', 0xDE: 'Tremolo Fade',
        0xDF: 'Ping-pong Fade',
        0xFF: 'Halt'
    }

    FE_OPCODE_NAMES = {
        0x00: 'Set Tempo', 0x01: 'Tempo Fade',
        0x02: 'Set Reverb Vol', 0x03: 'Reverb Vol Fade',
        0x04: 'Perc Mode On', 0x05: 'Perc Mode Off',
        0x06: 'Goto Relative', 0x07: 'Branch if vblk+6c >= op1',
        0x08: 'Goto if arg == rptcount',
        0x09: 'Goto if arg == rptcount w/pop',
        0x0e: 'Call Sub', 0x0f: 'Return From Sub',
        0x10: 'Set NextAvailPV', 0x11: 'Clear NextAvailPV',
        0x12: 'Track Vol Fade',
        0x14: 'Program Change', 0x15: 'Time Signature',
        0x16: 'Measure #'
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
                4,4,2,2,0,0,3,1,  # 08-0F
                2,1,3,1,2,3,3,0,  # 10-17
                0,4,1,1,2,1,1,0,  # 18-1F
            ]
        )

        # Apply overrides
        self.oplen[0xA0-0xA0] = 1  # halt
        self.oplen[0xC9-0xA0] = 2  # end repeat
        self.oplen[0xCA-0xA0] = 1  # repeat always
        self.oplen[0xCB-0xA0] = 1
        self.oplen[0xCD-0xA0] = 1  # nop
        # E3-EF, FF all = 1
        for i in range(0xE3, 0xF0):
            if i - 0xA0 < len(self.oplen):
                self.oplen[i-0xA0] = 1
        if 0xFF-0xA0 < len(self.oplen):
            self.oplen[0xFF-0xA0] = 1

        # FE opcode overrides
        self.fe_oplen[0x06] = 3
        self.fe_oplen[0x07] = 4
        self.fe_oplen[0x0e] = 3
        self.fe_oplen[0x0f] = 1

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

        # Initialize patch map (populated from config if provided)
        self.patch_map = {}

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

    def _resolve_patch_info(self, inst_id: int) -> Tuple[int, int, str]:
        """Resolve instrument ID to GM patch, transpose, and annotation.

        Args:
            inst_id: Raw instrument ID from AKAO data

        Returns:
            Tuple of (gm_patch, transpose_octaves, annotation)
            - gm_patch: GM patch number (negative for percussion)
            - transpose_octaves: Octave transpose value
            - annotation: Human-readable description for disassembly
        """
        if hasattr(self, 'patch_map') and inst_id in self.patch_map:
            patch_info = self.patch_map[inst_id]
            gm_patch = patch_info['gm_patch']
            transpose_octaves = patch_info.get('transpose', 0)

            # Generate annotation
            if gm_patch < 0:
                annotation = f"PERC key={abs(gm_patch)}"
            else:
                annotation = f"GM patch {gm_patch}"

            return gm_patch, transpose_octaves, annotation
        else:
            # No patch mapping configured - default to Grand Piano
            return 0, 0, "GM patch 0"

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

        # Voice mask (channel usage) at 0x20
        voice_mask = struct.unpack('<I', data[0x20:0x24])[0]
        voice_count = bin(voice_mask).count('1')

        # Patch/perc data offsets at 0x30 and 0x34 (relative to file start)
        patch_offset = struct.unpack('<I', data[0x30:0x34])[0]
        perc_offset = struct.unpack('<I', data[0x34:0x38])[0]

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
            'patch_offset': patch_offset,
            'perc_offset': perc_offset,
            'track_offsets': track_offsets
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
        velocity = self.default_velocity
        tempo = self.default_tempo
        current_patch = 0  # Current GM patch
        inst_id = 0  # Raw instrument ID
        transpose_octaves = 0
        util_dur = 0  # Utility duration override (one-shot)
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
                    # Use utility duration if set, otherwise use duration table
                    dur = util_dur if util_dur else self.duration_table[dur_idx]
                    util_dur = 0  # Reset after use (one-shot)
                    line += "            "
                else:
                    # Extended note: F0-FD = notenum 0-13, next byte = duration
                    if p >= len(data):
                        disasm.append(f"  Error: Unexpected end of data reading duration")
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
                        'velocity': velocity,
                        'patch': current_patch,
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

                line += f"Dur {dur:02X}"
                # Note: total_time tracking removed - Pass 2 will calculate timing

            # Build full opcode (handle FE prefix for two-byte opcodes)
            else:
                p_start = p - 1  # Position of opcode byte

                if cmd == 0xFE:
                    # Two-byte opcode: FE prefix
                    if p >= len(data):
                        disasm.append(f"  Error: Unexpected end of data reading FE opcode")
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

                    elif semantic == "patch_change":
                        inst_id = operands[0]
                        gm_patch, transpose_octaves, annotation = self._resolve_patch_info(inst_id)

                        # Add annotation to disasm line
                        if annotation:
                            line += f" -> {annotation}"

                        current_patch = gm_patch
                        event = make_patch_change(p_start, inst_id, gm_patch, transpose_octaves, operands)
                        ir_events.append(event)

                    elif semantic == "utility_duration":
                        util_dur = operands[0]
                        event = make_utility_duration(p_start, util_dur, operands)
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
                        velocity = operands[0]
                        event = make_volume(p_start, velocity / 127.0, operands)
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
                        target_value = operands[0]
                        fade_time = operands[1]
                        event = make_volume_fade(p_start, fade_time, target_value / 127.0, operands)
                        ir_events.append(event)

                    elif semantic == "track_volume":
                        # Per-track volume (0xA3)
                        volume = operands[0]
                        event = make_master_volume(p_start, volume / 127.0, operands)
                        ir_events.append(event)

                    elif semantic == "track_volume_fade":
                        # Track volume fade (CC FE 12)
                        target_volume = operands[0]
                        fade_time = operands[1]
                        # Create IR event for track volume fade
                        event = make_volume_fade(p_start, fade_time, target_volume / 127.0, operands)
                        event.metadata = {'is_track_volume': True}
                        ir_events.append(event)

                    elif semantic == "pan":
                        # Stereo pan (0xAA)
                        pan_value = operands[0]
                        event = make_pan_fade(p_start, pan_value, 0, operands)  # 0 fade time = instant
                        ir_events.append(event)

                    elif semantic == "pan_fade":
                        # Pan fade over time (0xAB)
                        target_pan = operands[0]
                        fade_time = operands[1]
                        event = make_pan_fade(p_start, target_pan, fade_time, operands)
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

                    elif semantic == "vibrato_on":
                        # Enable vibrato with parameters
                        vibrato_param = operands[0]
                        event = make_vibrato_on(p_start, operands)
                        ir_events.append(event)

                    elif semantic == "vibrato_off":
                        # Disable vibrato
                        event = make_vibrato_off(p_start)
                        ir_events.append(event)

                    elif semantic == "tremolo_on":
                        # Enable tremolo with parameters
                        tremolo_param = operands[0]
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

                    elif semantic == "percussion_mode_on":
                        # Enable percussion mode
                        event = make_percussion_mode_on(p_start)
                        ir_events.append(event)

                    elif semantic == "percussion_mode_off":
                        # Disable percussion mode
                        event = make_percussion_mode_off(p_start)
                        ir_events.append(event)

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

    # Opcode names (FF7-specific)
    OPCODE_NAMES = {
        0xA0: 'Halt', 0xA1: 'Program Change',
        0xA2: 'Utility Duration', 0xA3: 'Set Track Vol',
        0xA5: 'Set Octave', 0xA6: 'Inc Octave', 0xA7: 'Dec Octave',
        0xA8: 'Set Expression', 0xA9: 'Expression Fade',
        0xAA: 'Set Pan', 0xAB: 'Pan Fade',
        0xC8: 'Begin Repeat', 0xC9: 'End Repeat', 0xCA: 'Repeat Always',
        0xCC: 'Slur on', 0xCD: 'Slur off',
        0xE8: 'Set Tempo', 0xE9: 'Tempo Fade',
        0xEC: 'Percussion Mode On', 0xED: 'Percussion Mode Off',
        0xEE: 'Goto', 0xF0: 'Conditional Repeat',
        0xF1: 'Conditional Repeat', 0xFC: 'Extended Patch Change',
        0xFD: 'Time Signature', 0xFE: 'Measure #',
        0xFF: 'Halt'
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

        # Tempo calculation
        self.tempo_factor = config.get('tempo_factor', 13107200000)

        # Duration table (hardcoded from ff7mus.pl)
        self.duration_table = config.get('duration_table', {}).get('values', [
            0xC0, 0x60, 0x30, 0x18, 0x0C, 0x06,
            0x03, 0x20, 0x10, 0x08, 0x04
        ])

        # Opcode length table (from ff7mus.pl lines 163-198)
        # Base table for opcodes 0xA0-0xFF (96 entries)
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

        # FF7-specific overrides (from ff7mus.pl lines 176-198)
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
        self.oplen[0xFC-0xA0] = 1  # extended patch change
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
            'track_offsets': track_offsets
        }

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
        velocity = self.default_velocity
        util_dur = 0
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
                dur = util_dur if util_dur else self.duration_table[dur_idx] if dur_idx < len(self.duration_table) else 0x0C
                util_dur = 0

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
                idx = cmd - 0xA0
                oplen = self.oplen[idx] if idx < len(self.oplen) else 1
                operands = list(data[p+1:p+oplen]) if oplen > 1 else []
                p += oplen

                line += f"{' '.join(f'{b:02X}' for b in operands):<12}{self.OPCODE_NAMES.get(cmd, f'Unknown_{cmd:02X}')}"

                # Process opcode
                if cmd in (0xA0, 0xFF):  # Halt
                    ir_events.append(make_halt(p-oplen))
                    if furthest_target < p:
                        disasm.append(line)
                        break
                elif cmd in (0xA1, 0xF2) and operands:  # Program change
                    ir_events.append(make_patch_change(p-oplen, operands[0], 0, 0))
                elif cmd == 0xA2 and operands:  # Utility duration
                    util_dur = operands[0]
                    ir_events.append(make_utility_duration(p-oplen, util_dur))
                elif cmd == 0xA3 and operands:  # Track vol (CC7)
                    ir_events.append(make_volume(p-oplen, operands[0] / 127.0, operands))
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
                    velocity = operands[0]
                    ir_events.append(make_volume(p-oplen, operands[0] / 127.0, operands))
                elif cmd == 0xA9 and len(operands) >= 2:  # Expression fade
                    ir_events.append(make_volume_fade(p-oplen, operands[1], operands[0] / 127.0, operands))
                elif cmd == 0xAB and len(operands) >= 2:  # Pan fade
                    ir_events.append(make_pan_fade(p-oplen, operands[0], operands[1], operands))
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
                elif cmd == 0xCD:  # Slur off
                    ir_events.append(make_slur_off(p-oplen))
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
                elif cmd == 0xEC:  # Percussion mode on
                    ir_events.append(make_percussion_mode_on(p-oplen))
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
