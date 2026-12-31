"""
SNES music format handler for AKAO-based games.
Supports FF2, FF3, FF5, CT, SD3, SoM via config-driven architecture.
"""

import math
import struct
from dataclasses import dataclass, field
from typing import List, Tuple, Dict, Optional

# Import base classes
from format_base import FadingLevel, SequenceFormat, NOTE_NAMES, SLIDES, Pass2State, PitchSlides, create_render_strategy, follow_level, linear_to_midi

# Import IR event classes
from ir_events import (
    IREvent, IREventType, make_adsr, make_echo_off, make_echo_on, make_goto, make_halt, make_loop_break,
    make_loop_counter_reset, make_loop_end, make_loop_mark, make_loop_start, make_master_volume, make_note,
    make_octave_dec, make_octave_inc, make_octave_set, make_pan, make_pan_fade, make_pan_sweep, make_patch_change,
    make_percussion_mode_off, make_percussion_mode_on, make_pitch_slide, make_portamento_off, make_portamento_on, make_rest,
    make_roll_off, make_roll_on, make_slur_off, make_slur_on, make_staccato, make_tempo, make_tempo_fade,
    make_tie, make_transpose, make_tremolo_off, make_tremolo_on, make_utility_duration, make_vibrato_off,
    make_vibrato_on, make_volume, make_volume_fade, make_volume_multiplier
)


# FF6's pitch register values for the notes of octave 4 (178F)
PITCH_TABLE = (0x879, 0x8FA, 0x983, 0xA14, 0xAAD, 0xB50, 0xBFC, 0xCB2, 0xD74, 0xE41, 0xF1A, 0x1000)


OVERFLOW = 108  # From this note on, the pitch has more than 14 bits whatever the sample's tuning


def overflowed_note(note: int, transpose: int) -> int:
    """MIDI note that sounds for one whose pitch overflows.

    The driver keeps the key in 8 bits and doubles the pitch for each octave (0554). The sound chip only gets the
    lowest 14 bits, so what is left is an ordinary pitch. The sample's own tuning is not included.
    """
    octave, step = divmod((note - transpose - 10) & 0xFF, 12)
    pitch = (PITCH_TABLE[step] << octave >> 4) & 0x3FFF
    return round(69 + 12 * math.log2(pitch / 0x1000)) + transpose if pitch else note


def snes_addr_to_offset(snes_addr: int, has_header: bool = True) -> int:
    """Convert SNES address to ROM file offset.

    SNES uses bank/offset addressing where addresses are in format 0xBBOOOO
    Bank BB and offset OOOO map to file as: bank * 0x8000 + (offset - 0x8000)
    If ROM has SMC header, add 0x200 bytes
    """
    bank = (snes_addr >> 16) & 0xFF
    offset = snes_addr & 0xFFFF
    file_offset = bank * 0x8000 + (offset - 0x8000)
    if has_header:
        file_offset += 0x200
    return file_offset


@dataclass
class LoopSlot:
    """One of a voice's repeat slots, as kept by the drivers."""
    start: Optional[Tuple[int, int]] = None  # (track, event index) of the loop body
    end: Optional[Tuple[int, int]] = None  # Event after the loop end, once it was reached
    plays_left: Optional[int] = 1  # None = repeat forever
    counter: int = 0  # Counter for selective repeats


@dataclass
class SNESLoopState:
    """A voice's ring of repeat slots. Jumping out of a loop can leave its slot current."""
    index: int = 0
    slots: List[LoopSlot] = field(default_factory=lambda: [LoopSlot() for _ in range(4)])
    voice_counter: int = 0  # Selective repeat counter of drivers that keep one per voice
    octaves: Dict[Tuple[int, int], int] = field(default_factory=dict)  # Octave at each loop start


@dataclass
class PanSweep:
    """Triangle wave that swings a voice's pan, in MIDI units (0-127)."""
    step: float  # Change per update, on the first leg
    first_leg: int  # Updates until the first turn: from the middle to one side
    leg: int  # Updates between turns: from side to side
    delay: int = 0  # Ticks to wait at each note
    left: int = 0
    wait: int = 0
    offset: float = 0.0

    def __post_init__(self) -> None:
        self.left = self.first_leg

    def update(self) -> float:
        """Move one step and return its size."""
        step = self.step
        self.offset += step
        self.left -= 1
        if not self.left:
            self.step = -step
            self.left = self.leg
        return step


@dataclass
class VoicePan:
    """Pan of a voice in MIDI units: the level that commands set or fade, and a sweep around it.

    The drivers update both on every tick, after the commands and before they write the volumes to the DSP.
    """
    style: str  # pan_sweep in the config
    updates_per_tick: float = 1.0
    level: FadingLevel = field(default_factory=lambda: FadingLevel(64.0))
    sweep: Optional[PanSweep] = None
    settings: Dict = field(default_factory=dict)  # Of the last sweep command
    before_sweep: float = 64.0  # SD3
    updates: float = 0.0  # Fraction of an update left over

    @property
    def moving(self) -> bool:
        return bool(self.level.ticks or self.sweep)

    @property
    def value(self) -> int:
        offset = self.sweep.offset if self.sweep and self.style != 'sd3' else 0.0
        return round(min(max(self.level.value + offset, 0), 127))

    def start_sweep(self, settings: Dict) -> None:
        """Start a sweep. Without settings, SD3's EA goes on with the last one."""
        if self.style == 'sd3':
            self.before_sweep = self.level.value
        self.settings = settings or self.settings
        self.sweep = PanSweep(**self.settings) if self.settings else None

    def stop_sweep(self) -> None:
        if self.sweep and self.style == 'sd3':
            self.level.value = self.before_sweep  # 13DC
        self.sweep = None

    def start_note(self) -> None:
        """In FF2 every note starts the sweep again (0BEF, 0C21)."""
        if self.sweep and self.style == 'ff2':
            self.sweep = PanSweep(**self.settings)
            self.sweep.wait = self.sweep.delay
            self.updates = 0.0

    def tick(self) -> None:
        fading = self.level.ticks > 0
        self.level.advance(1)
        if not self.sweep:
            return
        if self.sweep.wait:
            self.sweep.wait -= 1
            return
        if self.style == 'sd3':
            # The sweep moves the pan itself (0DAF), and stands still during a fade (0CCE)
            if not fading:
                self.level.value = min(max(self.level.value + self.sweep.update(), 0), 127)
            return
        self.updates += self.updates_per_tick
        while self.updates >= 1:
            self.sweep.update()
            self.updates -= 1


class SNESUnified(SequenceFormat):
    """Unified SNES music format handler - config-driven for all SNES AKAO games."""

    # OPCODE_NAMES will be built from config in __init__

    def __init__(self, config: Dict, rom_data: bytes):
        """Initialize with game-specific config and ROM data."""
        self.config = config
        self.rom_data: bytes = rom_data
        self.has_smc_header = len(rom_data) % 1024 == 512  # SMC header is 512 bytes
        self.smc_header_size = 512 if self.has_smc_header else 0

        # PHASE 1: Config-driven parameters (new!)
        self.spc_load_address = config.get('spc_load_address', 0x2000)
        self.note_divisor = config.get('note_divisor', 15)
        self.loop_rules = config.get('loop_rules', {})
        self.slur_lookahead = config.get('slur_lookahead', False)
        self.patch_breaks_tie = config.get('patch_breaks_tie', False)
        self.gate_time = config.get('gate_time', 2)
        self.first_opcode = config.get('first_opcode', 0xD2)
        self.tie_note_value = config.get('tie_note_value', 12)
        self.rest_note_value = config.get('rest_note_value', 13)

        # Read opcode encoding method from config (top-level property)
        # "includes_opcode": Table value = opcode + operands (1-based)
        # "operands_only": Table value = operands only (0-based) [default]
        opcode_encoding = config.get('opcode_encoding', 'operands_only')
        self.opcode_table_includes_opcode = (opcode_encoding == 'includes_opcode')

        # Auto-detect ROM mapping mode (LoROM vs HiROM)
        self.rom_mapping = self._detect_rom_mapping()

        # Load duration table from config or use defaults
        self.duration_table = self._load_config_table(
            'duration_table',
            [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
            default_size=self.note_divisor
        )

        # Load opcode length table from config or use defaults
        self.opcode_table = self._load_config_table(
            'opcode_table',
            [1] * 46,
            default_size=46
        )

        # Get state defaults from config
        self.default_tempo = config.get('default_tempo', 255)
        self.default_octave = config.get('default_octave', 4)
        self.default_velocity = config.get('default_velocity', 64)

        # Calculate tempo_factor from component values
        # tempo_factor = timer_period_us * timer_count * tempo_resolution
        timer_period_us = config.get('timer_period_us', 4500)
        timer_count = config.get('timer_count', 48)
        tempo_resolution = config.get('tempo_resolution', 256)
        self.tempo_factor = timer_period_us * timer_count * tempo_resolution

        # Build patch map from config (instrument_id -> PatchInfo)
        self.patch_map = {}
        if 'patch_map' in config:
            for inst_id_str, patch_info in config['patch_map'].items():
                # Convert hex string to int (handles both "0x00" and "00" formats)
                if isinstance(inst_id_str, str):
                    inst_id = int(inst_id_str, 0)  # base 0 auto-detects hex with 0x prefix
                else:
                    inst_id = inst_id_str
                self.patch_map[inst_id] = patch_info

        # Build patch_map_low for FF3 dual_map handler (optional)
        self.patch_map_low = {}
        if 'patch_map_low' in config:
            for inst_id_str, patch_info in config['patch_map_low'].items():
                if isinstance(inst_id_str, str):
                    inst_id = int(inst_id_str, 0)
                else:
                    inst_id = inst_id_str
                self.patch_map_low[inst_id] = patch_info

        # Get base address for song pointers
        self.base_address = config.get('base_address', 0x04C000)

        # PHASE 2: Build opcode dispatch table from config
        self.opcode_dispatch = self._build_opcode_dispatch()

        # Calculate base_offset once for reuse
        base_offset = self._snes_addr_to_offset(self.base_address)

        # Set instrument table offset
        # FF3/SoM-style: offset from base_address (configured in YAML)
        # FF2-style: read from master pointer table (handled in _read_song_pointer_table)
        inst_table_offset_config = config.get('instrument_table_offset')
        if inst_table_offset_config is not None:
            # FF3/SoM style: base + offset
            self.instrument_table_offset = base_offset + inst_table_offset_config

        # Percussion table configuration (CT/FF3-specific)
        # Apply same base_offset adjustment as instrument_table_offset
        perc_table_offset_config = config.get('percussion_table_offset')
        if perc_table_offset_config is not None:
            self.percussion_table_offset = base_offset + perc_table_offset_config
            self.percussion_table_stride = config.get('percussion_table_stride', 0x24)
        else:
            self.percussion_table_offset = None
            self.percussion_table_stride = 0x24

        # Instrument mapping configuration (game-wide)
        self.instrument_mapping = config.get('instrument_mapping')
        if self.instrument_mapping is None:
            self.instrument_mapping = {'type': 'direct', 'param': 0}

        # Read song pointer table (may set instrument_table_offset for FF2 style)
        self.song_pointers = self._read_song_pointer_table()

        # Build opcode names for disassembly from config
        self.OPCODE_NAMES = self._build_opcode_names()

    def _build_opcode_names(self) -> Dict[int, str]:
        """Build opcode name dictionary from YAML config for disassembly.

        Returns:
            Dict mapping opcode byte -> human-readable name
        """
        # Semantic to display name mapping
        semantic_names = {
            'tempo': 'Tempo',
            'tempo_fade': 'Tempo Fade',
            'volume': 'Voice Volume',
            'volume_fade': 'Volume Fade',
            'volume_change': 'Volume Change',
            'pan': 'Balance/Pan',
            'pan_fade': 'Pan Fade',
            'octave_set': 'Set Octave',
            'octave_inc': 'Inc Octave',
            'octave_dec': 'Dec Octave',
            'transpose_set': 'Set Transpose',
            'transpose_change': 'Change Transpose',
            'detune': 'Detune',
            'patch_change': 'Patch Change',
            'adsr_attack': 'ADSR Attack',
            'adsr_decay': 'ADSR Decay',
            'adsr_sustain': 'ADSR Sustain',
            'adsr_release': 'ADSR Release',
            'adsr_default': 'Default ADSR',
            'loop_start': 'Begin Repeat',
            'loop_end': 'End Repeat',
            'loop_break': 'Selective Repeat',
            'loop_exit': 'Exit On Last Repeat',
            'loop_counter_reset': 'Reset Repeat Counter',
            'goto': 'Goto',
            'halt': 'Halt',
            'vibrato_on': 'Vibrato',
            'vibrato_off': 'Vibrato Off',
            'tremolo_on': 'Tremolo',
            'tremolo_off': 'Tremolo Off',
            'pitch_slide': 'Pitch Slide',
            'portamento_on': 'Portamento',
            'portamento_off': 'Portamento Off',
            'echo_on': 'Enable Echo',
            'echo_off': 'Disable Echo',
            'echo_volume': 'Echo Volume',
            'echo_volume_fade': 'Echo Volume Fade',
            'echo_feedback': 'Echo Feedback',
            'echo_feedback_fade': 'Echo Feedback Fade',
            'filter_fade': 'Filter Fade',
            'volume_multiplier': 'Volume Multiplier',
            'ignore_volume_mult': 'Ignore Vol Mult',
            'master_volume': 'Master Volume',
            'master_volume_ignore': 'Ignore Master Volume',
            'reset_crpt': 'Reset Loop Counter',
            'noise_on': 'Enable Noise',
            'noise_off': 'Disable Noise',
            'pitchmod_on': 'Enable Pitchmod',
            'pitchmod_off': 'Disable Pitchmod',
            'advance_cue': 'Advance Cue',
            'zero_cue': 'Zero Cue',
            'branch_if_dd': 'Branch If $DD',
            'noise_clock': 'Set Noise Clock',
            'slur_on': 'Begin Slur',
            'slur_off': 'End Slur',
            'roll_on': 'Begin Roll',
            'roll_off': 'End Roll',
            'utility_rest': 'Utility Rest',
            'play_sfx': 'Play SFX',
            'nop': 'NOP',
            'echo_settings': 'Echo Settings',
            'pan_sweep_on': 'Pan Sweep On',
            'pan_sweep_off': 'Pan Sweep Off',
            'adsr_set': 'Set Envelope',
            'gain_set': 'Set Gain',
            'staccato_set': 'Set Staccato',
            'note_length': 'Set Note Length',
            'goto_indexed': 'Goto Indexed',
        }

        names = {}
        opcodes_config = self.config.get('opcodes', {})

        for opcode_key, op_config in opcodes_config.items():
            # Convert opcode key to int
            if isinstance(opcode_key, str):
                opcode = int(opcode_key, 0)
            else:
                opcode = opcode_key

            semantic = op_config.get('semantic', 'unknown')
            # Use semantic mapping, or capitalize semantic as fallback
            names[opcode] = semantic_names.get(semantic, semantic.replace('_', ' ').title())

        return names

    def _build_opcode_dispatch(self) -> Dict[int, Dict]:
        """Build opcode dispatch table from YAML config.

        Returns:
            Dict mapping opcode byte -> dispatch config with keys:
                'semantic': str - what this opcode does (e.g., 'tempo', 'octave_set')
                'params': int - number of operand bytes
                'handler': str - special handler name if needed
        """
        dispatch = {}

        opcodes_config = self.config.get('opcodes', {})

        for opcode_key, op_config in opcodes_config.items():
            # Convert opcode key to int (handles 0xD2, "0xD2", 210, etc.)
            if isinstance(opcode_key, str):
                opcode = int(opcode_key, 0)  # base 0 auto-detects hex
            else:
                opcode = opcode_key

            dispatch[opcode] = {
                'semantic': op_config.get('semantic', 'unknown'),
                'params': op_config.get('params', 0),
                'handler': op_config.get('handler', None),
                'restore_octave': op_config.get('restore_octave', False),
                'steps_per_semitone': op_config.get('steps_per_semitone', 1)
            }

        return dispatch

    # Copy all methods from SNESFF2 with modifications for config-driven parameters
    # These are inherited from the base SequenceFormat or copied identically:
    # Methods copied from SNESFF2:

    def _detect_rom_mapping(self) -> str:
        """Auto-detect ROM mapping mode (LoROM vs HiROM).

        Based on snesutil.pl:openrom logic - checks ROM header at two possible locations
        and validates with complement checksum.

        Returns:
            "lorom" or "hirom"
        """
        offset = self.smc_header_size

        # Read potential headers at LoROM and HiROM locations
        lorom_header_offset = offset + 0x7FC0
        hirom_header_offset = offset + 0xFFC0

        # Read 32-byte headers
        if lorom_header_offset + 32 <= len(self.rom_data):
            lorom_header = self.rom_data[lorom_header_offset:lorom_header_offset + 32]
        else:
            lorom_header = None

        if hirom_header_offset + 32 <= len(self.rom_data):
            hirom_header = self.rom_data[hirom_header_offset:hirom_header_offset + 32]
        else:
            hirom_header = None

        # Check complement checksums (bytes 28-29 = checksum, 30-31 = inverse checksum)
        # Format: A21C7v2 = 21 byte title, 7 single bytes, 2 words (little-endian)
        lorom_valid = False
        hirom_valid = False

        if lorom_header:
            # Checksum at offset 28-29, inverse at 30-31
            checksum = struct.unpack('<H', lorom_header[28:30])[0]
            inverse = struct.unpack('<H', lorom_header[30:32])[0]
            if (checksum ^ 0xFFFF) == inverse:
                lorom_valid = True

        if hirom_header:
            checksum = struct.unpack('<H', hirom_header[28:30])[0]
            inverse = struct.unpack('<H', hirom_header[30:32])[0]
            if (checksum ^ 0xFFFF) == inverse:
                hirom_valid = True

        # If checksum validation worked, use that
        if lorom_valid and not hirom_valid:
            return "lorom"
        elif hirom_valid and not lorom_valid:
            return "hirom"

        # Fallback: check mapping mode byte (offset 21 in header)
        # Bit 0-3 = mode: 0 = LoROM, 1 = HiROM
        if lorom_header and (lorom_header[21] & 0xF) == 0:
            return "lorom"
        if hirom_header and (hirom_header[21] & 0xF) == 1:
            return "hirom"

        # Default to LoROM (most common)
        return "lorom"


    def rom_offset_to_display_addr(self, offset: int) -> str:
        """Convert ROM file offset to SNES bank/address display format.

        Args:
            offset: ROM file offset (includes SMC header if present)

        Returns:
            Formatted string like "06/F727" (bank/address)
        """
        # Remove SMC header from offset
        rom_offset = offset - self.smc_header_size

        if self.rom_mapping == "hirom":
            # HiROM: bank = (offset / 0x10000) | 0xC0, addr = offset & 0xFFFF
            bank = (rom_offset // 0x10000) | 0xC0
            addr = rom_offset & 0xFFFF
        else:
            # LoROM: bank = offset / 0x8000, addr = (offset % 0x8000) + 0x8000
            bank = rom_offset // 0x8000
            addr = (rom_offset % 0x8000) + 0x8000

        return f"{bank:02X}/{addr:04X}"


    def _new_loop_state(self) -> SNESLoopState:
        """Create the loop state for a voice at its start."""
        return SNESLoopState()

    def _next_event(self, all_track_data: Dict, voice_num: int, i: int,
                    loops: SNESLoopState) -> Optional[Tuple[int, int]]:
        """Execute one control flow event (see SequenceFormat).

        The drivers differ in how a selective repeat counts and leaves the loop; the
        loop_rules in the game configuration describe that.
        """
        event = all_track_data['tracks'][voice_num]['ir_events'][i]
        following = (voice_num, i + 1)
        slot = loops.slots[loops.index]
        counter = self.loop_rules.get('branch_counter')

        if event.type == IREventType.LOOP_START:
            loops.index = (loops.index + 1) % len(loops.slots)
            loops.slots[loops.index] = LoopSlot(start=following, plays_left=event.loop_count)
            return following

        if event.type == IREventType.LOOP_END:
            if slot.start is None:
                return following
            if counter == 'loop_end':
                slot.counter += 1
            if slot.plays_left == 1:
                loops.index = (loops.index - 1) % len(loops.slots)
                return following
            if slot.plays_left is not None:
                slot.plays_left -= 1
            slot.end = following
            return slot.start

        if event.type == IREventType.LOOP_COUNTER_RESET:
            loops.voice_counter = 0
            return following

        if event.type == IREventType.LOOP_BREAK and event.target_offset is None:
            if slot.plays_left != 1 or slot.end is None:
                return following
            loops.index = (loops.index - 1) % len(loops.slots)
            return slot.end

        if event.type == IREventType.LOOP_BREAK:
            if counter == 'voice':
                loops.voice_counter += 1
                count = loops.voice_counter
            elif counter == 'branch':
                slot.counter += 1
                count = slot.counter
            else:
                count = slot.counter + 1
            if count != event.condition:
                return following
            if self.loop_rules.get('branch_exits') and slot.plays_left == 1:
                loops.index = (loops.index - 1) % len(loops.slots)
            elif self.loop_rules.get('branch_uses_play') and slot.plays_left is not None:
                slot.plays_left -= 1

        assert event.target_offset is not None, "Jump event must have target_offset"
        return self._find_track_and_event_by_offset(all_track_data, event.target_offset, voice_num)

    def _is_endless_jump(self, event: IREvent, voice_num: int, i: int,
                         target: Tuple[int, int], loops: SNESLoopState) -> bool:
        """Check if an executed control flow event jumps back unconditionally (song loop)."""
        if event.type == IREventType.GOTO:
            return target[0] != voice_num or target[1] <= i
        return event.type == IREventType.LOOP_END and loops.slots[loops.index].plays_left is None \
            and target != (voice_num, i + 1)

    def _find_track_and_event_by_offset(self, all_track_data: Dict, target_offset: int,
                                        voice_num: int) -> Optional[Tuple[int, int]]:
        """Find which track/event corresponds to a data buffer offset.

        SNES-specific helper for cross-track GOTO support.
        Works for SNES formats where tracks are parsed from a shared buffer.
        NOT applicable to PSX which uses different memory layout.

        Args:
            all_track_data: Complete track data from parse_all_tracks()
            target_offset: Target byte offset in data buffer
            voice_num: Track to search first, as tracks can share data

        Returns:
            (track_num, event_idx) if found, None otherwise
        """
        # For each track, check if this offset falls within its range
        tracks = all_track_data['tracks']
        for track_num in sorted(tracks, key=lambda t: t != voice_num):
            ir_events = tracks[track_num]['ir_events']
            if not ir_events:
                continue

            # Check if target_offset is within this track's event range
            first_offset = ir_events[0].offset
            last_offset = ir_events[-1].offset

            if first_offset <= target_offset <= last_offset:
                # Find exact event at this offset
                for idx, event in enumerate(ir_events):
                    if event.offset == target_offset:
                        return (track_num, idx)

        return None


    def _find_track_containing_offset(self, all_track_data: Dict, target_offset: int) -> Optional[int]:
        """Find which track owns a given offset based on track boundaries.

        Works for SNES formats where tracks are parsed from a shared buffer.
        NOT applicable to PSX which uses different memory layout.

        Args:
            all_track_data: Complete track data from parse_all_tracks()
            target_offset: Target byte offset in data buffer

        Returns:
            track_num if offset falls within that track's boundary, None otherwise
        """
        for track_num in all_track_data['tracks']:
            boundaries = all_track_data['header']['track_boundaries'].get(track_num)
            if boundaries is None:
                continue

            start_offset, end_offset = boundaries
            if start_offset <= target_offset < end_offset:
                return track_num

        return None


    def _read_3byte_pointers(self, offset: int, count: int) -> List[int]:
        """Read a table of 3-byte SNES pointers from ROM."""
        pointers = []
        for i in range(count):
            ptr_offset = offset + i * 3
            ptr_bytes = self.rom_data[ptr_offset:ptr_offset + 3]
            # 3-byte little-endian pointer
            ptr = struct.unpack('<I', ptr_bytes + b'\x00')[0]  # Pad to 4 bytes
            pointers.append(ptr)
        return pointers


    def _read_song_instrument_table(self, song_id: int) -> List[int]:
        """Read the instrument table for a specific song.

        Returns a list of instrument IDs (indexes into the patch_map).
        In Perl: my (@inst) = map { $_ == 0 ? () : ($_) }
                   &read2ptrs($ptr{songinst} + $i * 0x20, 0x10);

        Note: For SD3-style games with song-embedded instrument tables,
        this returns an empty list since the table is parsed during song loading.
        """
        # SD3-style: Instrument table is embedded in song data, not in a separate location
        if not hasattr(self, 'instrument_table_offset') or self.instrument_table_offset is None:
            return []

        # Each song has 16 (0x10) 2-byte instrument pointers at songinst + song_id * 0x20
        offset = self.instrument_table_offset + song_id * 0x20
        instruments = []

        for i in range(0x10):
            ptr_offset = offset + i * 2
            inst_bytes = self.rom_data[ptr_offset:ptr_offset + 2]
            inst_id = struct.unpack('<H', inst_bytes)[0]
            # Filter out 0 entries (unused instrument slots)
            if inst_id != 0:
                instruments.append(inst_id)

        return instruments


    def _read_song_percussion_table(self, song_id: int) -> List[Dict]:
        """Read the percussion table for a specific song (CT/FF3-specific).

        Returns a list of 12 percussion entries, each with:
            - instrument_id: Instrument ID (applies patch mapping)
            - note: Note value (may override mapped note)
            - pan: Pan of this percussion note (bit 7 set = leave the voice's pan alone; CT 0726)

        In Perl (ctmus.pl lines 194-211):
            my (@perc) = map { [$_ >> 16, ($_ >> 8) & 0xff, $_ & 0xff] }
                        &readptrs($ptr{percmap} + $i * 0x24, 0xc);
        """
        if self.percussion_table_offset is None:
            return []

        # Each song has 12 (0xC) 3-byte percussion entries at percussion_table_offset + song_id * stride
        offset = self.percussion_table_offset + song_id * self.percussion_table_stride
        percussion_entries = []

        for i in range(0xC):  # 12 percussion notes
            entry_offset = offset + i * 3
            entry_bytes = self.rom_data[entry_offset:entry_offset + 3]
            if len(entry_bytes) < 3:
                break

            # Perl code: map { [$_ >> 16, ($_ >> 8) & 0xff, $_ & 0xff] } &readptrs(...)
            # readptrs reads 3-byte little-endian values
            # Bytes in ROM: [instrument_id, note, pan]
            # When read as 24-bit LE and shifted: [pan, note, instrument_id]
            # But the result array is [instrument_id, note, pan] so the Perl is returning
            # the values in the order they appear in ROM
            instrument_id = entry_bytes[0]  # Byte 0 = instrument_id
            note = entry_bytes[1]           # Byte 1 = note
            pan = entry_bytes[2]            # Byte 2 = pan

            percussion_entries.append({
                'instrument_id': instrument_id,
                'note': note,
                'pan': pan
            })

        return percussion_entries


    def _pan_to_midi(self, value: int) -> int:
        """Convert a pan operand to 0 (left) - 127 (right). The drivers use all 8 bits (0x80 = center) or only 7."""
        return round(value * 127 / 255) if self.config.get('pan_range') == 255 else value & 0x7F

    def _sweep_updates_per_tick(self, all_track_data: Dict) -> float:
        """How often the driver moves a pan sweep in each native tick.

        FF2 does it on every timer period (11D0), the other drivers on every tick. FF2's songs with a sweep keep one tempo.
        """
        if self.config['pan_sweep'] != 'ff2':
            return 1.0
        events = (e for track in all_track_data['tracks'].values() for e in track['ir_events'])
        bpm = next((e.value for e in events if e.type in (IREventType.TEMPO, IREventType.TEMPO_FADE) and e.value), self.default_tempo)
        return 60_000_000 / (bpm * self.config['timer_period_us'] * self.config['timer_count'])

    def _pan_sweep_settings(self, operands: List[int]) -> Dict:
        """Arguments for PanSweep from the operands of a pan sweep command.

        Empty without operands (SD3's EA), or if they turn the sweep off.
        """
        style = self.config['pan_sweep']
        if not operands:
            return {}
        if style == 'sd3':
            # 13AB: length, signed step. The counter holds 8 bits, 0 = 256
            length, step = operands
            return {'step': (step - 256 if step & 0x80 else step) / 2, 'first_leg': length or 256,
                    'leg': (2 * length & 0xFF) or 256}
        if style == 'ff2':
            # 0EE9: delay, period, size. The turns take one update more than the counters say (1276)
            delay, period, size = operands
            if not period:
                return {}
            half = period >> 1 or 1
            return {'step': (size << 8) // half / 512, 'first_leg': half + 1, 'leg': period + 1, 'delay': delay}
        # Period, size (bit 7: start to the left). FF6 13F4 and CT 1998 make the period even; FF5 07E3 and SoM 0763 don't
        if not operands[1]:
            return {}
        period = operands[0] + 1
        if style == 'ff6' and period < 256:
            period = period & 0xFE or 2
        half = period >> 1 or 1
        size = operands[1] & 0x7F
        if operands[1] & 0x80:
            size ^= 0x7F
        step = size if half >= 128 else (size << 8) // half
        return {'step': (step or 1) / 512 * (-1 if operands[1] & 0x80 else 1), 'first_leg': half, 'leg': period}

    def _scale_volume_to_midi(self, ir_volume, volume_multiplier, master_volume, velocity_scale):
        """Scale IR volume (0-255) to MIDI (0-127) with sqrt curve for GM compatibility.

        This scaling is applied consistently to:
        - VOLUME opcode values
        - VOLUME_FADE start and target values
        - NOTE event velocities (velocity strategy only)

        Args:
            ir_volume: Volume value from IR (0-255 range, can be float from fade)
            volume_multiplier: Current volume multiplier (0.0-1.0, or 1.0 for none)
            master_volume: Current master volume (0.0-1.0, or 1.0 for none)
            velocity_scale: Global velocity scaling factor (default 1.0)

        Returns:
            int: MIDI velocity/controller value (0-127 range)
        """
        # Normalize to 0.0-1.0 linear range
        linear = ir_volume / 255.0

        # Apply multipliers (all in linear domain)
        if volume_multiplier != 1.0:
            linear *= volume_multiplier
        if master_volume != 1.0:
            linear *= master_volume
        linear *= velocity_scale

        # Convert to MIDI with sqrt curve for GM compatibility
        return linear_to_midi(linear)

    def _sounding_ticks(self, state: Pass2State, length: int, earlier: int = 0) -> int:
        """Native ticks that a note sounds, up to the end of its last tie.

        Args:
            state: Pass 2 state
            length: Native length of the note, or of its last tie
            earlier: Native length of the note and ties before that; the driver holds the note through them
        """
        if state.slur_enabled or state.roll_enabled:
            return earlier + length
        if state.staccato_percentage == 100:
            return earlier + state.gated(length)
        if self.config.get('duration_formula') == 'sd3':
            longest = max(length - state.gate_time, 1)
            return earlier + min(int(longest * state.staccato_percentage / 100) + 1, longest)  # 0EA0
        # FF2 0A1F: the ratio applies to the note and all its ties. The first tick is counted as the note starts (0915)
        total = earlier + length
        shortened = total * (int(state.staccato_percentage) * 256 // 100) // 256
        return min(max(shortened - 1, 1) if shortened else total, earlier + state.gated(length))

    def _calculate_bpm(self, tempo_value: int) -> float:
        """Convert raw tempo value to BPM using config formula.

        Args:
            tempo_value: Raw tempo value from opcode

        Returns:
            Tempo in BPM
        """
        tempo_formula = self.config.get('tempo_formula', 'normal')
        if tempo_formula == 'inverted':
            timer_period_us = self.config.get('timer_period_us', 125)
            timer_count = self.config.get('timer_count', 48)
            return 60_000_000.0 / (tempo_value * timer_period_us * timer_count)
        else:
            # CT's driver (1722) runs a little faster than the tempo value says
            tempo_value += tempo_value * self.config.get('tempo_boost', 0) // 256
            return (60_000_000.0 * tempo_value) / self.tempo_factor

    def _normalize_volume(self, raw_volume: int) -> int:
        """Normalize raw volume value to 0-255 IR range.

        Args:
            raw_volume: Raw volume value from opcode

        Returns:
            Normalized volume (0-255)
        """
        volume_range = self.config.get('volume_range', 255)
        if volume_range < 255:
            return int((raw_volume / volume_range) * 255)
        return raw_volume

    def _calculate_target_address(self, operands: List[int],
                                  low_idx: int, high_idx: int,
                                  handler: str, vaddroffset: int) -> Tuple[int, int]:
        """Calculate target offset and SPC address from operands.

        Args:
            operands: Instruction operands
            low_idx: Index of low byte in operands
            high_idx: Index of high byte in operands
            handler: Handler type ('vaddroffset' or None)
            vaddroffset: Offset value if using vaddroffset formula

        Returns:
            (target_offset, target_spc_addr) tuple
        """
        if handler == "vaddroffset":
            raw_addr = operands[low_idx] + operands[high_idx] * 256
            target_offset = ((raw_addr + vaddroffset - self.spc_load_address) & 0xFFFF)
            target_spc_addr = target_offset + self.spc_load_address
        else:
            target_spc_addr = operands[low_idx] + operands[high_idx] * 256
            target_offset = target_spc_addr - self.spc_load_address
        return target_offset, target_spc_addr

    def _parse_track_pass2(self, all_track_data: Dict, start_voice_num: int,
                          target_loop_time: int = 0) -> List[Dict]:
        """Pass 2: Expand IR events with loop execution to generate MIDI events.

        This pass takes all track data and executes from a starting voice, expanding loops,
        following GOTOs (including cross-track), and generating timed MIDI events.

        Args:
            all_track_data: Complete track data from parse_all_tracks()
            start_voice_num: Starting track/voice number (0-7)
            target_loop_time: Target absolute time for all tracks (0 = no looping)

        Returns:
            List of MIDI event dictionaries
        """
        # Read MIDI rendering configuration
        midi_config = self.config.get('midi_render', {})

        # Initialize Pass 2 state
        # Create render strategy instance
        midi_strategy = midi_config.get('strategy', 'velocity')
        constant_velocity = midi_config.get('constant_velocity', 100)
        render_strategy = create_render_strategy(midi_strategy, constant_velocity)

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
            gate_time=self.gate_time,

            # References
            current_voice_num=start_voice_num,
            ir_events=all_track_data['tracks'][start_voice_num]['ir_events']
        )

        slides = PitchSlides(state.tick_scale)
        level = FadingLevel(self.default_velocity / 255)
        pan = VoicePan(self.config['pan_sweep'], self._sweep_updates_per_tick(all_track_data))
        first_update = 0 if self.config.get('updates_on_note_tick', True) else 1

        def midi_level(value: float) -> int:
            return self._scale_volume_to_midi(value * 255, state.volume_multiplier, state.master_volume, state.velocity_scale)

        def advance(ticks: int, note: Optional[Dict] = None) -> None:
            """Let time pass. A sounding note gets the loudest level it reaches as its velocity,
            because many notes start silent and fade in."""
            first = midi_level(level.value)
            fading = min(ticks, level.ticks + first_update)
            level.advance(ticks - first_update)
            if note:
                follow_level(note, first, midi_level(level.value), state.total_time, state.total_time + fading * state.tick_scale)
                note['velocity'] = max(note['velocity'], render_strategy.get_note_velocity(state, midi_level(level.value)))
            for tick in range(first_update, ticks):
                if not pan.moving:
                    break
                pan.tick()
                if pan.value != state.current_pan:
                    # On its first tick a note sounds with the updated pan
                    before_note = tick == 0 and note is not None and state.midi_events[-1] is note
                    write_pan(tick, -1 if before_note else len(state.midi_events))
            state.total_time += ticks * state.tick_scale

        def write_pan(tick: int = 0, position: Optional[int] = None) -> None:
            state.current_pan = pan.value
            state.midi_events.insert(len(state.midi_events) if position is None else position, {
                'type': 'controller',
                'time': state.total_time + tick * state.tick_scale,
                'controller': 10,  # Pan CC
                'value': pan.value
            })

        def set_pan(value: float) -> None:
            pan.level = FadingLevel(value)  # Ends any fade, but not a sweep
            write_pan()

        loops = self._new_loop_state()
        endless_jump_times: Dict[Tuple[int, int], int] = {}

        # Iteration limit (failsafe)
        max_iterations = max(len(state.ir_events) * 1000, 50000)

        # Emergency brakes
        import time
        start_time = time.time()
        max_time_seconds = 2.0  # Emergency brake: 2 second time limit
        max_midi_events = 50000  # Emergency brake: max MIDI events per track

        # Scale target_loop_time from native ticks to MIDI ticks
        target_loop_time_midi = target_loop_time * state.tick_scale if target_loop_time > 0 else 0

        while state.i < len(state.ir_events) and state.iteration_count < max_iterations:
            state.iteration_count += 1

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

            if state.i < 0 or state.i >= len(state.ir_events):
                print(f"WARNING: Track {start_voice_num} invalid event index {state.i}, stopping")
                break
            event = state.apply_lengths(state.ir_events[state.i])

            if event.type == IREventType.NOTE:
                state.tie_broken = False
                # Extract state from metadata (stored in pass 1)
                # NOTE: state.octave and state.velocity are tracked as state variables, not in metadata
                # This allows loops to modify them during playback
                state.perc_key = event.metadata['perc_key']
                state.transpose_octaves = event.metadata['transpose']

                # Calculate MIDI note
                assert event.note_num is not None, "NOTE event must have note_num"
                assert event.duration is not None, "NOTE event must have duration"
                transpose = round(12 * state.transpose_octaves)
                midi_note = 12 * state.octave + transpose + event.note_num + state.transpose_notes

                # Check if we're in percussion mode
                if state.perc_key:
                    midi_note = state.perc_key
                elif event.metadata.get('table_note'):
                    midi_note = event.metadata['table_note'] + transpose
                elif midi_note - transpose >= OVERFLOW and self.config.get('pitch_overflows'):
                    midi_note = overflowed_note(midi_note, transpose)
                midi_note = min(midi_note, 127)  # A few sound effects go higher

                native_duration = event.duration

                # Scale ORIGINAL native duration to MIDI ticks
                # This is ALWAYS used for time advancement (next event timing)
                midi_dur = native_duration * state.tick_scale

                gate_adjusted_dur = self._sounding_ticks(state, native_duration) * state.tick_scale
                state.last_length = native_duration

                # A drum can set the voice's pan, which stays after it
                if event.metadata.get('pan') is not None:
                    set_pan(event.metadata['pan'])
                pan.start_note()

                # Calculate MIDI velocity using helper method
                adjusted_velocity = midi_level(level.value)

                # Use render strategy to determine note velocity and preamble events
                assert state.render_strategy is not None, "render_strategy must be initialized"
                note_velocity = state.render_strategy.get_note_velocity(state, adjusted_velocity)
                preamble_events = state.render_strategy.get_note_preamble_events(state, adjusted_velocity)
                state.midi_events.extend(preamble_events)
                noise = state.noise_note()

                # Add MIDI note event
                state.midi_events.append({
                    'type': 'note',
                    'time': state.total_time,
                    'offset': event.offset,  # Source address, for checks against the driver
                    'duration': gate_adjusted_dur,  # Adjusted for articulation
                    'written_duration': midi_dur,  # Full length, for notation
                    'percussion': bool(state.perc_key),
                    'program': event.metadata.get('program', state.program),
                    'instrument': event.metadata.get('sample', state.sample),
                    'named': event.metadata.get('named', state.named),
                    'note': midi_note,
                    'velocity': note_velocity,
                    'slurred': state.slur_enabled,  # Into the next note
                    **noise
                })
                slides.note(state.midi_events[-1])

                # ALWAYS advance time by FULL MIDI duration (unmodified by staccato/gate)
                advance(native_duration, state.midi_events[-1])

                state.i += 1

            elif event.type == IREventType.REST:
                if self.slur_lookahead:
                    state.end_slur()
                # Rest just advances time
                slides.rest()
                assert event.duration is not None, "REST event must have duration"
                advance(event.duration)

                state.i += 1

            elif event.type in SLIDES:
                slides.command(event)
                state.i += 1

            elif event.type == IREventType.TIE:
                # Tie extends the last note
                # Scale native duration to MIDI ticks
                assert event.duration is not None, "TIE event must have duration"
                native_duration = event.duration
                tie_dur = native_duration * state.tick_scale
                note = state.tied_note()
                slides.add(note, note['written_duration'] if note else 0)
                if note:
                    earlier = note['written_duration'] // state.tick_scale
                    note['duration'] = self._sounding_ticks(state, native_duration, earlier) * state.tick_scale
                    note['written_duration'] += tie_dur
                    note['slurred'] = state.slur_enabled
                state.last_length = native_duration
                advance(native_duration, note)

                state.i += 1

            elif event.type == IREventType.TEMPO:
                # Tempo change
                assert event.value is not None, "TEMPO event must have value"
                state.midi_events.append({
                    'type': 'tempo',
                    'time': state.total_time,
                    'tempo': event.value
                })
                state.tempo = event.value
                state.i += 1

            elif event.type == IREventType.TEMPO_FADE:
                # All voices share the tempo, so merge_tempos() works out the fade
                assert event.duration is not None and event.value is not None, "TEMPO_FADE must have duration and value"
                state.midi_events.append({
                    'type': 'tempo_fade',
                    'time': state.total_time,
                    'duration': event.duration * state.tick_scale,
                    'tempo': event.value
                })
                state.i += 1

            elif event.type == IREventType.PATCH_CHANGE:
                # Patch change
                assert event.gm_patch is not None, "PATCH_CHANGE event must have gm_patch"
                if self.slur_lookahead:
                    state.end_slur()
                state.tie_broken = self.patch_breaks_tie
                if event.gm_patch < 0:
                    # Percussion mode
                    state.perc_key = abs(event.gm_patch)
                    state.transpose_octaves = event.transpose
                else:
                    # Regular instrument
                    state.perc_key = 0
                    state.program = event.gm_patch
                    state.instrument = (False, event.inst_id or 0)
                    state.sample, state.named = event.metadata['sample'], event.metadata['named']
                    state.transpose_octaves = event.transpose
                    state.midi_events.append({
                        'type': 'program_change',
                        'time': state.total_time,
                        'patch': event.gm_patch
                    })
                    state.noise_selected = False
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
                if event.metadata.get('relative'):
                    # SD3 12A3: keeps 7 bits, and a running fade goes on
                    level.value = (level.value + event.value) % (128 / 127)
                else:
                    level = FadingLevel(event.value)  # Ends any fade
                state.midi_events.extend(render_strategy.handle_volume_event(
                    state, int(level.value * 255), midi_level(level.value)))

                state.i += 1

            elif event.type == IREventType.PAN:
                # Update current pan value
                assert event.value is not None, "PAN event must have value"
                set_pan(event.value)
                state.i += 1

            elif event.type == IREventType.VOLUME_FADE:
                # Volume fade - behavior depends on strategy
                assert event.duration is not None and event.value is not None, "VOLUME_FADE must have duration and value"

                state.midi_events.extend(render_strategy.handle_volume_fade(
                    state, midi_level(level.value), midi_level(event.value), event.duration * state.tick_scale,
                    self._generate_fade_events))
                level.fade(event.value, event.duration)

                state.i += 1

            elif event.type == IREventType.PAN_FADE:
                # advance() writes the fade as CC 10 events
                assert event.duration is not None and event.value is not None, "PAN_FADE must have duration and value"
                pan.level.fade(event.value, event.duration)
                state.i += 1

            elif event.type == IREventType.PAN_SWEEP:
                if event.value:
                    pan.start_sweep(event.metadata)
                else:
                    pan.stop_sweep()
                if pan.value != state.current_pan:
                    write_pan()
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
                if self.slur_lookahead:
                    state.end_slur(roll=False)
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
                state.begin_roll()
                state.i += 1

            elif event.type == IREventType.ROLL_OFF:
                if self.slur_lookahead:
                    state.end_slur(slur=False)
                state.roll_enabled = False
                state.i += 1

            elif event.type == IREventType.STACCATO:
                # Set staccato percentage for all subsequent notes
                assert event.value is not None, "STACCATO event must have value"
                state.staccato_percentage = event.value
                state.i += 1

            elif event.type in (IREventType.UTILITY_DURATION, IREventType.FIXED_DURATION):
                state.lengths.update(event)
                state.i += 1

            elif event.type == IREventType.TRANSPOSE:
                state.apply_transpose(event)
                state.i += 1

            elif event.type == IREventType.MASTER_VOLUME:
                # Set master volume (SoM 0xF8) - global volume multiplier
                # Value is normalized float 0.0-1.0 from Pass 1
                assert event.value is not None, "MASTER_VOLUME event must have value"
                if state.apply_master_volume_config:
                    state.master_volume = float(event.value)
                # If disabled, keep state.master_volume at 1.0 (no effect)
                state.i += 1

            elif event.type == IREventType.VOLUME_MULTIPLIER:
                # Set volume multiplier (CT/FF3 0xF4/0xFD) - per-track multiplier
                # Value is normalized float 0.0-1.0 from Pass 1
                assert event.value is not None, "VOLUME_MULTIPLIER event must have value"
                if state.apply_multiplier:
                    state.volume_multiplier = float(event.value)
                # If disabled, keep state.volume_multiplier at 1.0 (no effect)
                state.i += 1

            elif event.type == IREventType.NOISE:
                state.noise = bool(event.value)
                state.i += 1

            elif event.type == IREventType.PERCUSSION_MODE_ON:
                # Percussion mode handling is done in Pass 1
                state.i += 1

            elif event.type == IREventType.PERCUSSION_MODE_OFF:
                # Percussion mode handling is done in Pass 1
                state.i += 1

            elif event.type in self.CONTROL_FLOW:
                if event.type == IREventType.LOOP_START:
                    loops.octaves[(state.current_voice_num, state.i + 1)] = state.octave
                target = self._next_event(all_track_data, state.current_voice_num, state.i, loops)
                if target is None:
                    break  # Invalid target - halt

                if self._is_endless_jump(event, state.current_voice_num, state.i, target, loops):
                    # Stop at the loop point if no loop playback was requested, or if
                    # the loop body takes no time (an idle loop that parks the voice)
                    if target_loop_time <= 0 or endless_jump_times.get(target) == state.total_time:
                        break
                    endless_jump_times[target] = state.total_time
                if event.restore_octave and target in loops.octaves:
                    state.octave = loops.octaves[target]
                state.current_voice_num, state.i = target
                state.ir_events = all_track_data['tracks'][state.current_voice_num]['ir_events']

            elif event.type == IREventType.HALT:
                if self.slur_lookahead:
                    state.end_slur()
                # End of track
                break

            else:
                # Other event types (vibrato, tremolo, etc.) are not yet expanded
                # Just skip for now
                state.i += 1

        # Check if we hit the iteration limit
        if state.iteration_count >= max_iterations:
            print(f"WARNING: Track {start_voice_num} hit max iteration limit ({max_iterations}), possible infinite loop")

        return state.midi_events

    def _read_song_pointer_table(self) -> Dict[int, Tuple[int, int]]:
        """Read song pointer table - supports both FF2 and FF3 styles via config."""
        ptr_table_config = self.config.get('song_pointer_table')

        if ptr_table_config:
            # FF3/SoM style: Direct song pointers at base + offset
            base_offset = self._snes_addr_to_offset(self.base_address)
            table_offset = ptr_table_config.get('offset', 0x3E96)
            song_count = ptr_table_config.get('count', 85)
            song_pointers = {}
            raw_song_pointers = self._read_3byte_pointers(base_offset + table_offset, song_count)

            for i in range(song_count):
                if ptr_table_config.get('style') == 'direct':
                    rom_offset = self._snes_addr_to_offset(raw_song_pointers[i])

                elif ptr_table_config.get('style') == 'offsets':
                    # FF2 style: song offsets from base table method
                    rom_offset = base_offset + raw_song_pointers[i]
                
                else:
                    raise ValueError(f"Unknown song pointer table style: {ptr_table_config.get('style')}")

                # Read actual length from 2-byte size field at start of song data
                if rom_offset + 2 <= len(self.rom_data):
                    length = struct.unpack('<H', self.rom_data[rom_offset:rom_offset + 2])[0]
                    song_pointers[i] = (rom_offset, length)

            return song_pointers
 
        else:
            raise ValueError("Song pointer table configuration missing in YAML")

    def _snes_addr_to_offset(self, snes_addr: int) -> int:
        """Convert SNES address (bank/addr format) to ROM file offset.

        Handles both LoROM and HiROM mapping modes.
        """
        bank = (snes_addr >> 16) & 0xFF
        addr = snes_addr & 0xFFFF

        if self.rom_mapping == "hirom":
            rom_offset = ((bank - 0xC0) * 0x10000) + addr
        else:
            # LoROM
            rom_offset = (bank * 0x8000) + (addr - 0x8000)

        return rom_offset + self.smc_header_size

    def _read_rom_table(self, address: int, size: int, data_type: str) -> List[int]:
        """Read a table from the ROM using instance method for address conversion."""
        file_offset = self._snes_addr_to_offset(address)

        type_map = {
            'byte': 'B', 'B': 'B',
            'ubyte': 'B', 'unsigned char': 'B',
            'short': 'H', 'H': 'H', 'ushort': 'H',
            'int': 'I', 'I': 'I', 'uint': 'I'
        }
        format_char = type_map.get(data_type, data_type)

        item_size = struct.calcsize(format_char)
        bytes_to_read = size * item_size

        data = self.rom_data[file_offset:file_offset + bytes_to_read]
        return list(struct.unpack(f'<{size}{format_char}', data))

    def parse_header(self, data: bytes, song_id: int = 0, use_alternate_pointers: bool = False) -> Dict:
        """Parse song header - supports both FF2 and FF3/SoM styles via config.

        FF2 style: Simple voice pointers at fixed offsets
        FF3/SoM style: vaddroffset calculation + dual voice pointer sets
        """
        vaddroffset_config = self.config.get('vaddroffset_formula')

        if vaddroffset_config:
            # FF3/SoM style: Calculate vaddroffset
            if len(data) < 36:
                return {'track_offsets': [], 'instrument_table': [], 'vaddroffset': 0}

            # Read vaddroffset_raw and emptyvoice
            vaddroffset_raw = struct.unpack('<H', data[0:2])[0]
            emptyvoice_offset = vaddroffset_config.get('emptyvoice_offset', 2)
            emptyvoice = struct.unpack('<H', data[emptyvoice_offset:emptyvoice_offset+2])[0]

            # Apply vaddroffset formula from config
            formula_type = vaddroffset_config.get('type')
            if formula_type == 'subtract_constant':
                constant = vaddroffset_config.get('constant', 0x11C24)
                vaddroffset = (constant - vaddroffset_raw) & 0xFFFF
            else:
                vaddroffset = 0

            # Read both standard and alternate voice pointers
            vptr_offset = self.config.get('vptr_offset', 4)
            active_vstart = struct.unpack('<8H', data[vptr_offset:vptr_offset+0x10])

            if self.config.get('has_alternate_voice_pointers', False) and use_alternate_pointers:
                active_vstart = struct.unpack('<8H', data[vptr_offset+0x10:vptr_offset+0x20])

            # Process active voice pointers
            track_offsets = []
            adjusted_voice_pointers = []
            for ptr in active_vstart:
                if ptr != emptyvoice:
                    adjusted_ptr = (ptr + vaddroffset) & 0xFFFF
                    adjusted_voice_pointers.append(adjusted_ptr)
                    # Convert SPC address to buffer offset
                    buffer_offset = adjusted_ptr - self.spc_load_address
                    if buffer_offset >= 0 and buffer_offset < len(data):
                        track_offsets.append(buffer_offset)
                else:
                    adjusted_voice_pointers.append(0)

            # Read instrument table
            instrument_table = self._read_song_instrument_table(song_id)

            # Read percussion table (CT/FF3-specific)
            percussion_table = self._read_song_percussion_table(song_id)

            return {
                'track_offsets': track_offsets,
                'voice_pointers': adjusted_voice_pointers,
                'instrument_table': instrument_table,
                'percussion_table': percussion_table,
                'vaddroffset': vaddroffset
            }
        else:
            # FF2 style: Simple header parsing
            if len(data) < 16:
                raise ValueError(f"Song data too short: {len(data)} bytes (need at least 16 for voice pointers)")

            # Read voice pointers (now at offset 0 since size bytes were removed)
            voice_pointers = struct.unpack('<8H', data[0:16])

            # Compute track offsets from voice pointers
            # A pointer < 0x100 indicates unused voice (matches Perl script threshold)
            track_offsets = []
            for ptr in voice_pointers:
                if ptr >= 0x100:  # Valid voice pointer
                    # Convert SPC RAM address to offset in our data buffer
                    buffer_offset = ptr - self.spc_load_address
                    track_offsets.append(buffer_offset)

            return {
                'voice_pointers': voice_pointers,
                'track_offsets': track_offsets,
                'num_voices': len(track_offsets)
            }

    def buffer_offset_to_spc_addr(self, offset: int) -> int:
        """Convert buffer offset to SPC RAM address.

        The song data buffer contains only music data (size bytes already removed).
        SPC loads data at configurable address (default 0x2000).

        Args:
            offset: Offset within the song data buffer

        Returns:
            SPC RAM address
        """
        return offset + self.spc_load_address

    def get_track_offsets(self, data: bytes, header: Dict) -> List[int]:
        """Get list of voice offsets within song data.

        Voice pointers are SPC-700 RAM addresses where the song data is loaded.
        Pointers < 0x100 indicate unused voices (matches Perl script threshold).
        The data buffer no longer includes size bytes.
        """
        offsets = []
        for ptr in header['voice_pointers']:
            if ptr >= 0x100:  # Valid voice pointer (matches Perl: next if $vstart[$v] < 0x100)
                # Convert SPC RAM address to offset in our data buffer
                buffer_offset = ptr - self.spc_load_address
                offsets.append(buffer_offset)
        return offsets

    def _resolve_patch(self, inst_id: int, handler: Optional[Dict] = None,
                      instrument_table: Optional[List[int]] = None) -> tuple[int, int, int]:
        """Resolve an instrument ID to GM patch, transpose, and percussion key.

        This centralizes the patch mapping logic used by both patch_change and percussion mode.

        Args:
            inst_id: Raw instrument ID (from operand or percussion table)
            handler: Optional handler config (for patch_change opcodes with inst_table lookup)
            instrument_table: Instrument table for inst_table lookups

        Returns:
            Tuple of (gm_patch, transpose_octaves, perc_key, sample, named)
            - gm_patch: General MIDI patch number (negative = percussion GM key)
            - transpose_octaves: Octave transpose for this instrument, with twelfths if it has a `tune` in semitones
            - perc_key: Percussion key (0 if not percussion, abs(gm_patch) if percussion)
            - sample: Number of the sample that inst_id stands for, as text
            - named: False if the sample has no gm_patch yet
        """
        actual_inst_id = inst_id
        patch_map_to_use = self.patch_map

        # If handler is provided, resolve inst_id through instrument_table
        if handler and instrument_table is not None:
            handler_type = handler.get('type', 'inst_table')
            handler_param = handler.get('param', 0)

            if handler_type == "inst_table":
                # FF2/SoM style: inst_id is index into inst_table
                patch_index = inst_id - handler_param
                if 0 <= patch_index < len(instrument_table):
                    actual_inst_id = instrument_table[patch_index]
                else:
                    actual_inst_id = 0
            elif handler_type == "dual_map":
                # FF3/CT style: inst_id >= 0x20 uses high map, < 0x20 uses low map
                if inst_id >= handler_param:
                    patch_index = inst_id - handler_param
                    if 0 <= patch_index < len(instrument_table):
                        actual_inst_id = instrument_table[patch_index]
                    else:
                        actual_inst_id = 0
                else:
                    # Use low patch map directly (inst_id stays the same)
                    actual_inst_id = inst_id
                    if self.patch_map_low:
                        patch_map_to_use = self.patch_map_low

        # Note: When called without handler (e.g., percussion mode), always use patch_map
        # patch_map_low is only for opcodes with dual_map handler

        patch_info = patch_map_to_use.get(actual_inst_id, {})
        gm_patch = patch_info.get('gm_patch', 0)
        sample = f"{'low ' if patch_map_to_use is self.patch_map_low else ''}{actual_inst_id:02X}"
        perc_key = max(0, -gm_patch)
        transpose = patch_info.get('transpose', 0)
        if patch_info.get('tune'):
            transpose += patch_info['tune'] / 12
        return gm_patch, transpose, perc_key, sample, 'gm_patch' in patch_info

    def _parse_track_pass1(self, data: bytes, offset: int, track_num: int,
                          instrument_table: List[int], vaddroffset: int = 0,
                          track_boundaries: Optional[Dict[int, Tuple[int, int]]] = None,
                          percussion_table: Optional[List[Dict]] = None) -> Tuple[List, List[IREvent]]:
        """Pass 1: Linear parse to build disassembly and intermediate representation.

        This pass does NOT execute loops or generate MIDI events. It simply parses
        the opcode stream linearly, building IR events that represent the sequence
        structure. Disassembly is generated with loop awareness to avoid duplicates.

        Args:
            percussion_table: List of percussion entries for CT/FF3 (12 entries with instrument_id, note, volume)

        Returns:
            Tuple of (disassembly_lines, ir_events)
        """
        disasm = []
        ir_events = []

        # Track state for disassembly and IR building
        octave = self.default_octave
        tempo = self.default_tempo
        perc_key = 0
        percussion_mode = False  # Track percussion mode state
        transpose_octaves = 0
        inst_id = 0  # Current instrument ID from table

        # Track loop depth for disassembly indentation (but don't execute loops)

        # Start from voice offset
        p = offset

        targets: List[int] = []  # Jump targets; code after the end of the track can be reachable

        while p < len(data):
            cmd = data[p]

            # Convert buffer offset to SPC RAM address for display (config-driven)
            spc_addr = p + self.spc_load_address
            line = f"      {spc_addr:04X}: {cmd:02X} "

            # Check if it's a note (< first_opcode, config-driven)
            note_offset = p  # Of the command, also when a length byte follows
            if cmd < self.first_opcode:
                # Note encoding: check if inverted (SD3-style) or normal
                note_encoding = self.config.get('note_encoding', 'normal')
                if note_encoding == 'inverted':
                    # SD3-style: duration = cmd / divisor, note = cmd % divisor
                    dur_idx = cmd // self.note_divisor
                    note_num = cmd % self.note_divisor
                else:
                    # Normal: note = cmd / divisor, duration = cmd % divisor
                    note_num = cmd // self.note_divisor
                    dur_idx = cmd % self.note_divisor

                # Handle utility duration (SD3-style ONLY: dur_idx == 13 means read next byte)
                # Only SD3 uses this feature (identified by 'inverted' note encoding)
                note_encoding = self.config.get('note_encoding', 'normal')
                utility_dur_idx = self.note_divisor - 1  # For divisor 14, utility is index 13
                if note_encoding == 'inverted' and dur_idx == utility_dur_idx and p + 1 < len(data):
                    # SD3 only: Read next byte as raw duration value
                    p += 1
                    cmd2 = data[p]
                    dur = cmd2  # Raw duration from next byte
                    line = f"      {spc_addr:04X}: {cmd:02X} {cmd2:02X}"
                else:
                    # Normal: use duration table
                    dur = self.duration_table[dur_idx]

                # Apply game-specific duration formula if configured
                duration_formula = self.config.get('duration_formula')
                if duration_formula == 'sd3':
                    # SD3 formula: dur = dur + 1 (shift is tick scaling, happens in Pass 2)
                    dur = dur + 1

                if note_num < 12:
                    # Check if percussion mode is active
                    if percussion_mode and percussion_table and note_num < len(percussion_table):
                        # Percussion mode: lookup in percussion table
                        perc_entry = percussion_table[note_num]
                        perc_inst_id = perc_entry['instrument_id']
                        perc_note = perc_entry['note']
                        perc_pan = perc_entry['pan']

                        # Resolve patch mapping for percussion instrument
                        # Use game-wide instrument mapping
                        gm_patch, perc_transpose, resolved_perc_key, sample, named = self._resolve_patch(
                            perc_inst_id, self.instrument_mapping, instrument_table
                        )

                        # Create IR event for percussion note
                        event = make_note(note_offset, perc_note % 12 if perc_note else note_num, dur)
                        event.metadata = {
                            'pan': None if perc_pan & 0x80 else self._pan_to_midi(perc_pan),
                            'perc_key': resolved_perc_key,  # GM percussion key
                            'transpose': perc_transpose,
                            # The table's note replaces the voice's note and octave, for a drum without a GM drum key
                            'table_note': perc_note or None,
                            'track_num': 9,  # MIDI percussion channel
                            'inst_id': perc_inst_id,
                            'program': max(gm_patch, 0),
                            'sample': sample,
                            'named': named,
                            'percussion_mode': True
                        }
                        ir_events.append(event)

                        # Build disassembly line - show original note value from the score
                        note_name = NOTE_NAMES[note_num]
                        line += f"           Note {note_name:<2} ({note_num:02}) Dur {dur:<3} [PERC inst={perc_inst_id:02X} pan={perc_pan} key={resolved_perc_key}]"
                    else:
                        # Normal note - create IR event
                        event = make_note(note_offset, note_num, dur)
                        # Store current state in event for pass 2
                        # NOTE: octave and velocity are NOT stored here - tracked as state in Pass 2
                        # because loops can modify them during execution
                        event.metadata = {
                            'perc_key': perc_key,
                            'transpose': transpose_octaves,
                            'track_num': track_num,
                            'inst_id': inst_id
                        }
                        ir_events.append(event)

                        # Build disassembly line
                        # Format: "4E            Note F  (05) Dur 48"
                        note_name = NOTE_NAMES[note_num]
                        if perc_key:
                            line += f"           Note {note_name:<2} ({note_num:02}) Dur {dur:<3} [PERC key={perc_key}]"
                        else:
                            line += f"           Note {note_name:<2} ({note_num:02}) Dur {dur}"

                elif note_num == self.rest_note_value:
                    # Rest - create IR event
                    event = make_rest(note_offset, dur)
                    ir_events.append(event)
                    line += f"           Rest         Dur {dur}"

                elif note_num == self.tie_note_value:
                    # Tie - create IR event
                    event = make_tie(note_offset, dur)
                    ir_events.append(event)
                    line += f"           Tie          Dur {dur}"

                else:
                    # Unknown note value
                    line += f"           OP_NOTE_UNKNOWN ({note_num:02}) Dur {dur}"
                
                p += 1
                disasm.append(line)

            else:
                # Command opcode (config-driven first_opcode)
                raw_oplen = self.opcode_table[cmd - self.first_opcode]
                # SD3 uses 0xFF as a magic value meaning "no parameters" (treat as oplen=1)
                # Also treat 0 as 1 to prevent infinite loops
                if raw_oplen == 0xFF or raw_oplen == 0:
                    oplen = 1
                    num_params = 0
                else:
                    # Check if opcode_table includes opcode byte or just operands
                    if self.opcode_table_includes_opcode:
                        # Table value = opcode + operands (e.g., 4 means opcode + 3 params)
                        oplen = raw_oplen
                        num_params = oplen - 1 if oplen > 0 else 0
                    else:
                        # Table value = operands only (e.g., 3 means 3 params)
                        num_params = raw_oplen
                        oplen = num_params + 1  # Add 1 for the opcode itself
                operands = list(data[p+1:p+1+num_params])

                # Format operands with proper spacing
                operand_str = ' '.join(f"{op:02X}" for op in operands)
                # Pad operands to align text descriptions (assume max 3 operands = 8 chars)
                line += f"{operand_str:<8}   {self.OPCODE_NAMES.get(cmd, f'OP_{cmd:02X}')}"

                # Create IR events for opcodes that affect playback
                # Use opcode_dispatch table for config-driven handling
                op_info = self.opcode_dispatch.get(cmd)
                semantic = op_info['semantic'] if op_info else None
                handler = op_info.get('handler') if op_info else None

                if semantic == "tempo" and len(operands) >= 1:
                    tempo = operands[0]
                    ir_events.append(make_tempo(p, self._calculate_bpm(tempo), operands))

                elif semantic == "tempo_fade" and len(operands) >= 2:
                    # Operands: duration (one byte, in FF2 two, low byte first) and target tempo
                    duration = int.from_bytes(operands[:-1], 'little')
                    target_tempo = operands[-1]
                    target_bpm = self._calculate_bpm(target_tempo)
                    event = make_tempo_fade(p, duration, target_bpm, operands)
                    ir_events.append(event)

                elif semantic == "patch_change" and len(operands) >= 1:
                    # Use game-wide mapping, fall back to opcode-specific
                    if handler is None:
                        handler = self.instrument_mapping

                    # Use helper function to resolve patch mapping
                    inst_id = operands[0]
                    gm_patch, transpose_octaves, perc_key, sample, named = self._resolve_patch(
                        inst_id, handler, instrument_table
                    )

                    # Add disassembly annotation
                    if gm_patch < 0:
                        # Percussion mode
                        line += f" -> PERC key={perc_key}"
                    elif gm_patch > 0:
                        # Regular instrument
                        line += f" -> GM patch {gm_patch}"

                    # Create IR event for patch change
                    event = make_patch_change(p, inst_id, gm_patch, transpose_octaves, operands, sample=sample, named=named)
                    ir_events.append(event)

                elif semantic == "octave_set" and len(operands) >= 1:
                    # Set octave
                    octave = operands[0]
                    event = make_octave_set(p, octave, operands)
                    ir_events.append(event)

                elif semantic == "octave_inc":
                    # Increment octave
                    octave += 1
                    event = make_octave_inc(p)
                    ir_events.append(event)

                elif semantic == "octave_dec":
                    # Decrement octave
                    octave -= 1
                    event = make_octave_dec(p)
                    ir_events.append(event)

                elif semantic in ("transpose_set", "transpose_change") and len(operands) >= 1:
                    amount = struct.unpack('b', bytes(operands[:1]))[0] / op_info['steps_per_semitone']
                    event = make_transpose(p, amount, semantic == "transpose_change", operands)
                    ir_events.append(event)

                elif semantic == "volume" and len(operands) >= 1:
                    # Normalize volume to 0.0-1.0 range for IR
                    # Games use different ranges: FF2=255, CT=127, etc.
                    ir_events.append(make_volume(p, operands[0] / self.config.get('volume_range', 255), operands))

                elif semantic == "volume_change" and len(operands) >= 1:
                    event = make_volume(p, operands[0] / self.config.get('volume_range', 255), operands)
                    event.metadata = {'relative': True}
                    ir_events.append(event)

                elif semantic == "volume_fade" and len(operands) >= 2:
                    # Operands: duration (one byte, in FF2 two, low byte first) and target volume
                    # Normalize target volume to 0.0-1.0 range for IR (same as VOLUME opcode)
                    duration = int.from_bytes(operands[:-1], 'little')
                    raw_target_volume = operands[-1]
                    volume_range = self.config.get('volume_range', 255)
                    normalized_target_volume = raw_target_volume / volume_range
                    event = (make_volume_fade(p, duration, normalized_target_volume, operands) if duration
                             else make_volume(p, normalized_target_volume, operands))
                    ir_events.append(event)

                elif semantic == "expression":
                    # Alias for volume (PSX naming convention)
                    if len(operands) >= 1:
                        raw_volume = operands[0]
                        volume_range = 127  # PSX uses 0-127 for expression
                        normalized_volume = raw_volume / volume_range
                        event = make_volume(p, normalized_volume, operands)
                        ir_events.append(event)

                elif semantic == "expression_fade":
                    # Alias for volume_fade (PSX naming convention)
                    if len(operands) >= 2:
                        target_value = operands[0]
                        fade_time = operands[1]
                        normalized_target = target_value / 127.0  # PSX uses 0-127
                        event = make_volume_fade(p, fade_time, normalized_target, operands)
                        ir_events.append(event)

                elif semantic == "track_volume":
                    # Per-track volume (0xA3 in PSX games)
                    if len(operands) >= 1:
                        volume = operands[0]
                        event = make_master_volume(p, volume / 127.0, operands)
                        ir_events.append(event)

                elif semantic == "track_volume_fade":
                    # Track volume fade (CC FE 12)
                    if len(operands) >= 2:
                        target_volume = operands[0]
                        fade_time = operands[1]
                        event = make_volume_fade(p, fade_time, target_volume / 127.0, operands)
                        event.metadata = {'is_track_volume': True}
                        ir_events.append(event)

                elif semantic == "pan" and len(operands) >= 1:
                    ir_events.append(make_pan(p, self._pan_to_midi(operands[0]), operands))

                elif semantic == "pan_fade" and len(operands) >= 2:
                    # Operands: duration (one byte, in FF2 two, low byte first) and target pan
                    duration = int.from_bytes(operands[:-1], 'little')
                    target_pan = self._pan_to_midi(operands[-1])
                    event = make_pan_fade(p, duration, target_pan, operands) if duration else make_pan(p, target_pan, operands)
                    ir_events.append(event)

                elif semantic == "pan_sweep_on":
                    settings = self._pan_sweep_settings(operands)
                    ir_events.append(make_pan_sweep(p, bool(settings or not operands), settings, operands))

                elif semantic == "pan_sweep_off":
                    ir_events.append(make_pan_sweep(p, False))

                elif semantic == "loop_start" and len(operands) >= 1:
                    # Begin repeat - just record it, don't execute
                    if self.loop_rules.get('count_is_total'):
                        plays = operands[0] or 256
                    else:
                        plays = operands[0] + 1 if operands[0] else None  # 0 = forever
                    event = make_loop_start(p, plays, operands)
                    ir_events.append(event)

                elif semantic == "loop_end":
                    # End repeat - just record it, don't execute
                    # set flag if this game restores octave after repeat
                    restore_octave = op_info.get('restore_octave', False) if op_info else False
                    event = make_loop_end(p, restore_octave)
                    ir_events.append(event)

                elif semantic == "loop_mark":
                    # Mark loop point (SD3-style) - used with goto for infinite loops
                    event = make_loop_mark(p)
                    ir_events.append(event)

                elif semantic == "loop_break" and len(operands) >= 3:
                    # Selective repeat - conditional jump - just record
                    # Handler determines address calculation
                    if handler == "vaddroffset":
                        # SoM/FF3 style: apply vaddroffset formula
                        # Formula: target_offset = ((op1 + op2*256) + vaddroffset - spc_load_address) & 0xFFFF
                        raw_addr = operands[1] + operands[2] * 256
                        target_offset = ((raw_addr + vaddroffset - self.spc_load_address) & 0xFFFF)
                        target_spc_addr = target_offset + self.spc_load_address
                    else:
                        # FF2 style: operands directly encode SPC address
                        # Formula: target_offset = (op1 + op2*256) - spc_load_address
                        target_spc_addr = operands[1] + operands[2] * 256
                        target_offset = target_spc_addr - self.spc_load_address
                    # Add calculated target address to disassembly line
                    line += f" ${target_spc_addr:04X}"
                    targets.append(target_offset)
                    event = make_loop_break(p, operands[0], target_offset, operands)
                    ir_events.append(event)

                elif semantic == "loop_exit":
                    # Leave the loop on its last play
                    ir_events.append(make_loop_break(p, None, None))

                elif semantic == "loop_counter_reset":
                    ir_events.append(make_loop_counter_reset(p))

                elif semantic == "vibrato_on" and len(operands) >= 3:
                    # Vibrato settings
                    event = make_vibrato_on(p, operands)
                    ir_events.append(event)

                elif semantic == "vibrato_off":
                    # Vibrato off
                    event = make_vibrato_off(p)
                    ir_events.append(event)

                elif semantic == "tremolo_on" and len(operands) >= 3:
                    # Tremolo settings
                    event = make_tremolo_on(p, operands)
                    ir_events.append(event)

                elif semantic == "tremolo_off":
                    # Tremolo off
                    event = make_tremolo_off(p)
                    ir_events.append(event)

                elif semantic == "pitch_bend":
                    # Pitch bend - absolute (PSX 0xD8)
                    if len(operands) >= 1:
                        bend_value = operands[0]
                        # Store as signed value - may need adjustment based on game
                        event = IREvent(type=IREventType.UNKNOWN, offset=p, value=bend_value, operands=operands)
                        event.metadata = {'semantic': 'pitch_bend'}
                        ir_events.append(event)

                elif semantic == "pitch_bend_add":
                    # Pitch bend - relative (PSX 0xD9)
                    if len(operands) >= 1:
                        bend_delta = operands[0]
                        event = IREvent(type=IREventType.UNKNOWN, offset=p, value=bend_delta, operands=operands)
                        event.metadata = {'semantic': 'pitch_bend_add', 'is_relative': True}
                        ir_events.append(event)

                elif semantic == "reverb_on":
                    # Enable reverb (PSX 0xC2)
                    event = IREvent(type=IREventType.UNKNOWN, offset=p, operands=operands)
                    event.metadata = {'semantic': 'reverb_on'}
                    ir_events.append(event)

                elif semantic == "reverb_off":
                    # Disable reverb (PSX 0xC3)
                    event = IREvent(type=IREventType.UNKNOWN, offset=p, operands=operands)
                    event.metadata = {'semantic': 'reverb_off'}
                    ir_events.append(event)

                elif semantic == "reverb_depth" or semantic == "reverb_volume":
                    # Set reverb depth/volume (PSX 0xEA, FF8 FE02)
                    if len(operands) >= 1:
                        depth = operands[0]
                        event = IREvent(type=IREventType.UNKNOWN, offset=p, value=depth, operands=operands)
                        event.metadata = {'semantic': 'reverb_depth'}
                        ir_events.append(event)

                elif semantic == "pitch_slide" and len(operands) >= 2:
                    # Slide of the next note
                    semitones = operands[1] - (operands[1] & 0x80) * 2
                    ir_events.append(make_pitch_slide(p, operands[0], semitones, operands))

                elif semantic == "portamento_on" and len(operands) >= 3:
                    # Slide of every note: delay, length, semitones
                    event = make_portamento_on(p, operands)
                    ir_events.append(event)

                elif semantic == "portamento_off":
                    # Portamento off
                    event = make_portamento_off(p)
                    ir_events.append(event)

                elif semantic == "slur_on":
                    # Slur on - legato articulation
                    event = make_slur_on(p)
                    ir_events.append(event)

                elif semantic == "slur_off":
                    # Slur off - restore normal articulation
                    event = make_slur_off(p)
                    ir_events.append(event)

                elif semantic == "roll_on":
                    # Roll on - similar to slur, notes play full duration
                    event = make_roll_on(p)
                    ir_events.append(event)

                elif semantic == "roll_off":
                    # Roll off - restore normal articulation
                    event = make_roll_off(p)
                    ir_events.append(event)

                elif semantic == "staccato_set" and len(operands) >= 1:
                    # Staccato - set note duration multiplier (percentage)
                    percentage = operands[0] if 0 < operands[0] < 100 else 100  # Others turn it off (FF2 0F37)
                    event = make_staccato(p, percentage, operands)
                    ir_events.append(event)

                elif semantic == "note_length" and len(operands) >= 1:
                    # Note length in 1/16 (SD3 multiplies by the value with its nibbles swapped); 0 = full
                    sixteenths = ((operands[0] << 4) | (operands[0] >> 4)) & 0xFF
                    ir_events.append(make_staccato(p, sixteenths * 100 / 256 if sixteenths else 100, operands))

                elif semantic == "utility_duration" and len(operands) >= 1:
                    # Utility duration - override duration table for next note
                    duration_value = operands[0]
                    event = make_utility_duration(p, duration_value, operands)
                    ir_events.append(event)

                elif semantic == "master_volume" and len(operands) >= 1:
                    # Master volume (SoM 0xF8) - global volume multiplier
                    # Normalize to 0.0-1.0 range (operand is $00-$FF)
                    master_vol = operands[0] / 256.0
                    event = make_master_volume(p, master_vol, operands)
                    ir_events.append(event)

                elif semantic == "volume_multiplier" and len(operands) >= 1:
                    # Volume multiplier (CT/FF3 0xF4/0xFD) - per-track volume multiplier
                    # Normalize to 0.0-1.0 range (operand is $00-$FF)
                    vol_mult = operands[0] / 256.0
                    event = make_volume_multiplier(p, vol_mult, operands)
                    ir_events.append(event)

                elif semantic == "percussion_mode_on":
                    # Percussion mode on - notes will index percussion table
                    percussion_mode = True
                    event = make_percussion_mode_on(p)
                    ir_events.append(event)

                elif semantic == "percussion_mode_off":
                    # Percussion mode off - restore normal note handling
                    percussion_mode = False
                    event = make_percussion_mode_off(p)
                    ir_events.append(event)

                elif semantic == "goto" and len(operands) >= 2:
                    # Goto with address - handler determines address calculation
                    if handler == "vaddroffset":
                        # SoM/FF3 style: apply vaddroffset formula
                        # Formula: target_offset = ((op1 + op2*256) + vaddroffset - spc_load_address) & 0xFFFF
                        raw_addr = operands[0] + operands[1] * 256
                        target_offset = ((raw_addr + vaddroffset - self.spc_load_address) & 0xFFFF)
                        target_spc_addr = target_offset + self.spc_load_address
                    else:
                        # FF2 style: operands directly encode SPC address
                        # Formula: target_offset = (op1 + op2*256) - spc_load_address
                        target_spc_addr = operands[0] + operands[1] * 256
                        target_offset = target_spc_addr - self.spc_load_address

                    # Add calculated target address to disassembly line
                    line += f" ${target_spc_addr:04X}"
                    event = make_goto(p, target_offset, operands)
                    ir_events.append(event)
                    disasm.append(line)

                    targets.append(target_offset)
                    p = min((t for t in targets if t > p), default=len(data))
                    continue

                elif semantic == "halt_or_loop":
                    # SD3-specific: D0 opcode can be either HALT or LOOP depending on context
                    # Check if a LOOP_MARK event precedes this opcode anywhere in the track
                    # If so, convert to a GOTO that loops back to the mark
                    loop_mark_event = None
                    for prev_event in reversed(ir_events):
                        if prev_event.type == IREventType.LOOP_MARK:
                            loop_mark_event = prev_event
                            break

                    if loop_mark_event is not None:
                        # SD3-style loop: D0 after LOOP_MARK becomes GOTO to marked position
                        target_offset = loop_mark_event.offset
                        target_spc_addr = target_offset + self.spc_load_address
                        line = f"      {spc_addr:04X}: {cmd:02X}         Loop -> ${target_spc_addr:04X}"
                        event = make_goto(p, target_offset, operands)
                        ir_events.append(event)
                        disasm.append(line)
                    else:
                        # Normal halt - no loop mark
                        line = f"      {spc_addr:04X}: {cmd:02X}         Halt"
                        event = make_halt(p, operands)
                        ir_events.append(event)
                        disasm.append(line)
                    p = min((t for t in targets if t > p), default=len(data))
                    continue

                elif semantic == "halt":
                    # Halt - end of track
                    event = make_halt(p, operands)
                    ir_events.append(event)
                    disasm.append(line)
                    p = min((t for t in targets if t > p), default=len(data))
                    continue

                elif semantic == "echo_on":
                    # Echo on - SPC700 hardware effect
                    event = make_echo_on(p, operands)
                    ir_events.append(event)

                elif semantic == "echo_off":
                    # Echo off - SPC700 hardware effect
                    event = make_echo_off(p, operands)
                    ir_events.append(event)

                elif semantic in ("noise_on", "noise_off"):
                    ir_events.append(IREvent(IREventType.NOISE, p, value=int(semantic == "noise_on"), operands=operands))

                elif semantic == "adsr_default":
                    # ADSR default envelope - SPC700 hardware effect
                    event = make_adsr(p, "default", 0, operands)
                    ir_events.append(event)

                elif semantic == "adsr_attack" and len(operands) >= 1:
                    # ADSR attack - SPC700 hardware effect
                    event = make_adsr(p, "attack", operands[0], operands)
                    ir_events.append(event)

                elif semantic == "adsr_decay" and len(operands) >= 1:
                    # ADSR decay - SPC700 hardware effect
                    event = make_adsr(p, "decay", operands[0], operands)
                    ir_events.append(event)

                elif semantic == "adsr_sustain" and len(operands) >= 1:
                    # ADSR sustain - SPC700 hardware effect
                    event = make_adsr(p, "sustain", operands[0], operands)
                    ir_events.append(event)

                elif semantic == "adsr_release" and len(operands) >= 1:
                    # ADSR release - SPC700 hardware effect
                    event = make_adsr(p, "release", operands[0], operands)
                    ir_events.append(event)

                else:
                    # Unknown/unimplemented opcode - generate NO-OP IR event
                    # This ensures all opcodes can be targets of GOTOs
                    if semantic:
                        # Known semantic but no handler - create placeholder NO-OP
                        event = IREvent(IREventType.NOP, p, operands=operands)
                        ir_events.append(event)
                    # If no semantic at all, don't create IR event (truly unknown)

                p += oplen  # oplen includes the opcode byte itself
                disasm.append(line)

        return disasm, ir_events

