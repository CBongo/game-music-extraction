"""
Base classes and shared utilities for sequence format handlers.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
from typing import Any, List, Tuple, Dict, Optional
import math

# Import IR event classes
from ir_events import IREvent, IREventType


def linear_to_midi(linear_value: float) -> int:
    """Convert linear amplitude (0.0-1.0) to MIDI value (0-127).

    Uses square-root curve to match GM logarithmic interpretation.
    GM synths apply: dB = 40 × log₁₀(cc/127)
    We want linear 0.5 → -6dB (half amplitude)
    Solution: cc = 127 × sqrt(linear)

    Args:
        linear_value: Linear amplitude from 0.0 (silent) to 1.0 (full volume)

    Returns:
        MIDI value from 0 to 127
    """
    if linear_value <= 0:
        return 0
    return int(min(127, max(0, math.sqrt(linear_value) * 127)))


# Global constants
NOTE_NAMES = ["C ", "C#", "D ", "D#", "E ", "F ", "F#",
              "G ", "G#", "A ", "A#", "B "]

# General MIDI instrument names for reference
GM_INSTRUMENTS = [
    "Acoustic Grand Piano", "Bright Acoustic Piano", "Electric Grand Piano", "Honky-tonk Piano",
    "Electric Piano 1", "Electric Piano 2", "Harpsichord", "Clavi",
    "Celesta", "Glockenspiel", "Music Box", "Vibraphone",
    "Marimba", "Xylophone", "Tubular Bells", "Dulcimer",
    "Drawbar Organ", "Percussive Organ", "Rock Organ", "Church Organ",
    "Reed Organ", "Accordion", "Harmonica", "Tango Accordion",
    "Acoustic Guitar (nylon)", "Acoustic Guitar (steel)", "Electric Guitar (jazz)", "Electric Guitar (clean)",
    "Electric Guitar (muted)", "Overdriven Guitar", "Distortion Guitar", "Guitar harmonics",
    "Acoustic Bass", "Electric Bass (finger)", "Electric Bass (pick)", "Fretless Bass",
    "Slap Bass 1", "Slap Bass 2", "Synth Bass 1", "Synth Bass 2",
    "Violin", "Viola", "Cello", "Contrabass",
    "Tremolo Strings", "Pizzicato Strings", "Orchestral Harp", "Timpani",
    "String Ensemble 1", "String Ensemble 2", "SynthStrings 1", "SynthStrings 2",
    "Choir Aahs", "Voice Oohs", "Synth Voice", "Orchestra Hit",
    "Trumpet", "Trombone", "Tuba", "Muted Trumpet",
    "French Horn", "Brass Section", "SynthBrass 1", "SynthBrass 2",
    "Soprano Sax", "Alto Sax", "Tenor Sax", "Baritone Sax",
    "Oboe", "English Horn", "Bassoon", "Clarinet",
    "Piccolo", "Flute", "Recorder", "Pan Flute",
    "Blown Bottle", "Shakuhachi", "Whistle", "Ocarina",
    "Lead 1 (square)", "Lead 2 (sawtooth)", "Lead 3 (calliope)", "Lead 4 (chiff)",
    "Lead 5 (charang)", "Lead 6 (voice)", "Lead 7 (fifths)", "Lead 8 (bass + lead)",
    "Pad 1 (new age)", "Pad 2 (warm)", "Pad 3 (polysynth)", "Pad 4 (choir)",
    "Pad 5 (bowed)", "Pad 6 (metallic)", "Pad 7 (halo)", "Pad 8 (sweep)",
    "FX 1 (rain)", "FX 2 (soundtrack)", "FX 3 (crystal)", "FX 4 (atmosphere)",
    "FX 5 (brightness)", "FX 6 (goblins)", "FX 7 (echoes)", "FX 8 (sci-fi)",
    "Sitar", "Banjo", "Shamisen", "Koto",
    "Kalimba", "Bag pipe", "Fiddle", "Shanai",
    "Tinkle Bell", "Agogo", "Steel Drums", "Woodblock",
    "Taiko Drum", "Melodic Tom", "Synth Drum", "Reverse Cymbal",
    "Guitar Fret Noise", "Breath Noise", "Seashore", "Bird Tweet",
    "Telephone Ring", "Helicopter", "Applause", "Gunshot"
]


# How a note of the sound chip's noise generator is written. Its key means nothing, only the generator's frequency does,
# which all voices share. In the games' music it is always a long noise, such as wind; short ones are in sound effects.
NOISE = 'noise'  # In place of a sample's number
NOISE_NOTE = {'percussion': False, 'program': 122, 'instrument': NOISE, 'named': True, 'note': 60}  # Seashore

# General MIDI drum names by key
GM_DRUMS = {
    35: "Acoustic Bass Drum", 36: "Bass Drum", 37: "Side Stick", 38: "Snare Drum", 39: "Hand Clap",
    40: "Electric Snare", 41: "Low Floor Tom", 42: "Closed Hi-Hat", 43: "High Floor Tom", 44: "Pedal Hi-Hat",
    45: "Low Tom", 46: "Open Hi-Hat", 47: "Low-Mid Tom", 48: "Hi-Mid Tom", 49: "Crash Cymbal 1",
    50: "High Tom", 51: "Ride Cymbal 1", 52: "Chinese Cymbal", 53: "Ride Bell", 54: "Tambourine",
    55: "Splash Cymbal", 56: "Cowbell", 57: "Crash Cymbal 2", 58: "Vibraslap", 59: "Ride Cymbal 2",
    60: "High Bongo", 61: "Low Bongo", 62: "Mute High Conga", 63: "Open High Conga", 64: "Low Conga",
    65: "High Timbale", 66: "Low Timbale", 67: "High Agogo", 68: "Low Agogo", 69: "Cabasa", 70: "Maracas",
    71: "Short Whistle", 72: "Long Whistle", 73: "Short Guiro", 74: "Long Guiro", 75: "Claves",
    76: "High Wood Block", 77: "Low Wood Block", 78: "Mute Cuica", 79: "Open Cuica", 80: "Mute Triangle",
    81: "Open Triangle"
}


class SequenceFormat(ABC):
    """Abstract base class for sequence format handlers."""

    # Attributes that subclasses must define (type hints for Pylance)
    config: Dict
    rom_data: bytes

    # _read_rom_table() is implemented by subclasses but not abstract
    # (type hint for Pylance to recognize the method exists)
    def _read_rom_table(self, address: int, size: int, data_type: str) -> List[int]:
        """Read a table from ROM data.

        Subclasses must implement this method.

        Args:
            address: ROM/file address to read from
            size: Number of items to read
            data_type: Data type code (e.g., 'B' for byte, 'H' for ushort)

        Returns:
            List of integers read from ROM
        """
        raise NotImplementedError("Subclasses must implement _read_rom_table()")

    @abstractmethod
    def parse_header(self, data: bytes, song_id: int = 0, use_alternate_pointers: bool = False) -> Dict:
        """Parse the sequence header and return metadata.

        Args:
            data: Song data buffer
            song_id: Song ID (optional, for format-specific lookups like FF3 instrument table)
            use_alternate_pointers: If True, use alternate voice pointers (format-specific)
        """
        pass

    # Note: parse_track() is DEPRECATED - removed from abstract interface
    # All format handlers now use two-pass architecture:
    #   Pass 1: _parse_track_pass1() returns (disasm, ir_events)
    #   Pass 2: _parse_track_pass2() returns midi_events from IR

    @abstractmethod
    def get_track_offsets(self, data: bytes, header: Dict) -> List[int]:
        """Get list of track data offsets from header info."""
        pass

    @abstractmethod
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
            vaddroffset: Address offset for target address calculations (format-specific)

        Returns:
            Tuple of (disasm_lines, ir_events)
        """
        pass

    @abstractmethod
    def _parse_track_pass2(self, all_track_data: Dict, start_voice_num: int,
                          target_loop_time: int = 0) -> List[Dict]:
        """Pass 2: Expand IR events with loop execution to generate MIDI events.

        This pass takes all track data and executes from a starting voice, expanding loops,
        following GOTOs (including cross-track), and generating timed MIDI events.

        Args:
            all_track_data: Complete track data from parse_all_tracks()
            start_voice_num: Starting voice/track number to execute from
            target_loop_time: Target playthrough time in ticks (0 = no loop expansion)

        Returns:
            List of MIDI event dictionaries
        """
        pass

    def _find_event_by_offset(self, ir_events: List[IREvent], target_offset: int) -> Optional[int]:
        """Find IR event index by byte offset.

        Args:
            ir_events: List of IR events to search
            target_offset: Byte offset to find

        Returns:
            Index of event at or after target_offset, or None if not found
            (GOTO targets may point to opcodes that don't generate IR events)
        """
        # Find the first event at or after the target offset
        for i, event in enumerate(ir_events):
            if event.offset >= target_offset:
                return i
        return None

    CONTROL_FLOW = (IREventType.LOOP_START, IREventType.LOOP_END, IREventType.LOOP_BRANCH,
                    IREventType.LOOP_BREAK, IREventType.LOOP_COUNTER_RESET, IREventType.GOTO,
                    IREventType.CALL, IREventType.RETURN, IREventType.GAME_JUMP)

    @abstractmethod
    def _new_loop_state(self) -> Any:
        """Create the loop state that _next_event() updates, for a voice at its start."""
        pass

    @abstractmethod
    def _next_event(self, all_track_data: Dict, voice_num: int, i: int,
                    loops: Any) -> Optional[Tuple[int, int]]:
        """Execute one CONTROL_FLOW event the way the game's driver does.

        Args:
            all_track_data: Complete track data from parse_all_tracks()
            voice_num: Track the event belongs to
            i: Index of the event
            loops: State from _new_loop_state(); modified in place

        Returns:
            (track, index) of the next event to execute, or None to stop the voice
        """
        pass

    @abstractmethod
    def _is_endless_jump(self, event: IREvent, voice_num: int, i: int,
                         target: Tuple[int, int], loops: Any) -> bool:
        """Check if an executed control flow event jumps back unconditionally (song loop)."""
        pass

    def _analyze_track_loops(self, all_track_data: Dict, voice_num: int) -> Dict:
        """Find a voice's song loop by executing its control flow.

        Args:
            all_track_data: Complete track data from parse_all_tracks()
            voice_num: Voice to analyze

        Returns:
            Dict with keys:
                'has_backwards_goto': bool - True if the voice loops
                'intro_time': int - Time units before loop starts (0 if no loop)
                'loop_time': int - Time units for one loop iteration (0 if no loop)
                'goto_target_idx': int - Index of the first event of the loop (None if no loop)
                'target_time': int - intro_time + 2 * loop_time
                'has_notes': bool - False if the voice stays silent
        """
        tracks = all_track_data['tracks']
        time_now = 0
        has_notes = False
        lengths = NoteLengths()
        arrival: Dict[Tuple[int, int], int] = {}  # Time each event was first reached
        loops = self._new_loop_state()
        pos = (voice_num, 0)
        for _ in range(max(len(tracks[voice_num]['ir_events']) * 200, 10000)):
            voice, i = pos
            ir_events = tracks[voice]['ir_events']
            if i >= len(ir_events) or ir_events[i].type == IREventType.HALT:
                break
            event = ir_events[i]
            arrival.setdefault(pos, time_now)

            if event.type not in self.CONTROL_FLOW:
                if event.is_note_event():
                    assert event.duration is not None
                    time_now += lengths.take(event.duration)
                    has_notes = has_notes or event.type == IREventType.NOTE
                else:
                    lengths.update(event)
                pos = (voice, i + 1)
                continue

            target = self._next_event(all_track_data, voice, i, loops)
            if target is None:
                break
            if self._is_endless_jump(event, voice, i, target, loops) and target in arrival:
                intro_time = arrival[target]
                loop_time = time_now - intro_time
                if loop_time == 0:
                    break  # Idle loop that parks the track
                return {
                    'has_backwards_goto': True,
                    'intro_time': intro_time,
                    'loop_time': loop_time,
                    'goto_target_idx': target[1],
                    'target_time': intro_time + 2 * loop_time,
                    'has_notes': has_notes
                }
            pos = target

        return {
            'has_backwards_goto': False,
            'intro_time': 0,
            'loop_time': 0,
            'goto_target_idx': None,
            'target_time': 0,
            'has_notes': has_notes
        }

    def _validate_track_address(self, track_num: int, target_spc_addr: int,
                                source_offset: int, event_type: str, has_timing_events: bool = False) -> bool:
        """Validate that a target address is within the valid range for this track.

        This is a hook for format-specific address validation. Subclasses can override
        to implement their own validation logic appropriate to their addressing scheme.

        Args:
            track_num: Track/voice number
            target_spc_addr: Target SPC RAM address to validate
            source_offset: Byte offset of the instruction containing this target
            event_type: Type of event (e.g., "GOTO", "LOOP_BREAK")
            has_timing_events: True if any notes/rests have been processed yet

        Returns:
            True if valid, False if invalid (warning already printed)
        """
        return True  # Default: no validation

    @staticmethod
    def _parse_int_key(key) -> int:
        """Convert YAML config key to int (handles '0xAA', '170', etc).

        Args:
            key: Config key (str or int)

        Returns:
            Integer value (auto-detects hex with 0x prefix)
        """
        return int(key, 0) if isinstance(key, str) else key

    @staticmethod
    def _make_controller_event(time: int, controller: int, value: int) -> Dict:
        """Create a MIDI controller change event.

        Args:
            time: Time in MIDI ticks
            controller: Controller number (0-127)
            value: Controller value (0-127)

        Returns:
            MIDI controller event dictionary
        """
        return {
            'type': 'controller',
            'time': time,
            'controller': controller,
            'value': value
        }

    def _generate_fade_events(self, event_type: str, start_value: float,
                             target_value: float, fade_duration_midi: int,
                             start_time: int, controller: Optional[int] = None) -> List[Dict]:
        """Generate interpolated MIDI events for a fade.

        This method creates a series of MIDI events spaced 2 ticks apart
        that smoothly transition from start_value to target_value over
        the specified duration. Used for TEMPO_FADE, VOLUME_FADE, PAN_FADE.

        Args:
            event_type: Type of event ('tempo' or 'controller')
            start_value: Starting value
            target_value: Target value
            fade_duration_midi: Duration in MIDI ticks
            start_time: Starting time in MIDI ticks
            controller: Controller number (for controller events, e.g., 10=pan, 11=expression)

        Returns:
            List of MIDI event dictionaries
        """
        events = []
        num_steps = max(1, fade_duration_midi // 2)

        for step in range(num_steps + 1):
            step_time = start_time + (step * 2)

            # Linear interpolation
            if num_steps > 0:
                step_value = start_value + (target_value - start_value) * step / num_steps
            else:
                step_value = target_value

            # Create appropriate event type
            if event_type == 'tempo':
                events.append({
                    'type': 'tempo',
                    'time': step_time,
                    'tempo': step_value
                })
            elif event_type == 'controller':
                if events and events[-1]['value'] == int(step_value):
                    continue
                events.append({
                    'type': 'controller',
                    'time': step_time,
                    'controller': controller,
                    'value': int(step_value)
                })

        return events

    def _load_config_table(self, config_key: str, default_values: List[int],
                          default_size: Optional[int] = None,
                          default_type: str = 'B') -> List[int]:
        """Load optional ROM table from config with fallback to defaults.

        Args:
            config_key: Key name in config dict (e.g., 'duration_table')
            default_values: Fallback values if config key not present
            default_size: Default table size if not in config (None = len(default_values))
            default_type: Default data type code (e.g., 'B' for byte)

        Returns:
            List of integers from either ROM or default values
        """
        if config_key in self.config:
            table_cfg = self.config[config_key]
            if default_size is None:
                default_size = len(default_values)
            return self._read_rom_table(
                table_cfg.get('address'),
                table_cfg.get('size', default_size),
                table_cfg.get('type', default_type)
            )
        else:
            return default_values


# ==============================================================================
# MIDI Render Strategy Classes
# ==============================================================================

class MidiRenderStrategy(ABC):
    """Abstract base for MIDI rendering strategies.

    Strategies control how volume dynamics are represented in MIDI output:
    - VelocityStrategy: Uses note-on velocity (SPC-accurate)
    - ExpressionStrategy: Uses CC11 (Expression controller) with constant velocity
    - CC7Strategy: Uses CC7 (Main Volume) with constant velocity
    """

    def __init__(self, constant_velocity: int = 100):
        """Initialize strategy.

        Args:
            constant_velocity: Fixed velocity for controller strategies (ignored by velocity strategy)
        """
        self.constant_velocity = constant_velocity

    @abstractmethod
    def get_note_velocity(self, state: 'Pass2State', adjusted_velocity: int) -> int:
        """Return velocity value for note-on event.

        Args:
            state: Current Pass2 state
            adjusted_velocity: Calculated velocity after applying volume/multiplier

        Returns:
            MIDI velocity (0-127) to use for note-on
        """
        pass

    @abstractmethod
    def get_note_preamble_events(self, state: 'Pass2State', adjusted_velocity: int) -> List[Dict]:
        """Return MIDI events to emit before a note (e.g., CC11).

        Args:
            state: Current Pass2 state
            adjusted_velocity: Calculated velocity after applying volume/multiplier

        Returns:
            List of MIDI event dicts to prepend before note-on
        """
        pass

    @abstractmethod
    def handle_volume_event(self, state: 'Pass2State', value: int,
                           scaled_value: int) -> List[Dict]:
        """Handle VOLUME IR event, return MIDI events to emit.

        Args:
            state: Current Pass2 state (may be modified)
            value: Raw volume value from IR event
            scaled_value: Scaled MIDI value (0-127)

        Returns:
            List of MIDI event dicts to emit
        """
        pass

    @abstractmethod
    def handle_volume_fade(self, state: 'Pass2State',
                          start_scaled: int, target_scaled: int,
                          fade_duration_midi: int, generate_fade_events_fn) -> List[Dict]:
        """Handle VOLUME_FADE IR event, return MIDI events to emit.

        Controller strategies return interpolated CC events. With the velocity strategy, notes follow the level.

        Args:
            state: Current Pass2 state
            start_scaled: Starting volume (MIDI 0-127)
            target_scaled: Target volume (MIDI 0-127)
            fade_duration_midi: Fade duration in MIDI ticks
            generate_fade_events_fn: Function to generate interpolated events

        Returns:
            List of MIDI event dicts to emit (empty for velocity strategy)
        """
        pass


class VelocityStrategy(MidiRenderStrategy):
    """Use note velocity for dynamics (SPC-accurate).

    This strategy varies note-on velocity to represent volume changes,
    matching the behavior of the original SPC700 sound chip.
    """

    def get_note_velocity(self, state: 'Pass2State', adjusted_velocity: int) -> int:
        return adjusted_velocity  # Use calculated velocity

    def get_note_preamble_events(self, state: 'Pass2State', adjusted_velocity: int) -> List[Dict]:
        return []  # No preamble events

    def handle_volume_event(self, state: 'Pass2State', value: int,
                           scaled_value: int) -> List[Dict]:
        # Just update state, no controller events
        return []

    def handle_volume_fade(self, state: 'Pass2State',
                          start_scaled: int, target_scaled: int,
                          fade_duration_midi: int, generate_fade_events_fn) -> List[Dict]:
        return []  # No controller events: the notes follow the level


class ExpressionStrategy(MidiRenderStrategy):
    """Use CC11 (Expression) for dynamics.

    This strategy uses MIDI Expression controller (CC11) to represent volume
    changes, with notes played at constant velocity. Better suited for some
    MIDI players that don't handle velocity variation well.
    """

    CONTROLLER_NUM = 11  # Expression

    def get_note_velocity(self, state: 'Pass2State', adjusted_velocity: int) -> int:
        return self.constant_velocity  # Use constant velocity

    def get_note_preamble_events(self, state: 'Pass2State', adjusted_velocity: int) -> List[Dict]:
        # Emit CC11 before each note
        return [{
            'type': 'controller',
            'time': state.total_time,
            'controller': self.CONTROLLER_NUM,
            'value': adjusted_velocity
        }]

    def handle_volume_event(self, state: 'Pass2State', value: int,
                           scaled_value: int) -> List[Dict]:
        # Emit CC11 immediately
        return [{
            'type': 'controller',
            'time': state.total_time,
            'controller': self.CONTROLLER_NUM,
            'value': scaled_value
        }]

    def handle_volume_fade(self, state: 'Pass2State',
                          start_scaled: int, target_scaled: int,
                          fade_duration_midi: int, generate_fade_events_fn) -> List[Dict]:
        # Generate CC11 fade events
        return generate_fade_events_fn(
            'controller', start_scaled, target_scaled,
            fade_duration_midi, state.total_time,
            self.CONTROLLER_NUM
        )


class CC7Strategy(MidiRenderStrategy):
    """Use CC7 (Main Volume) for dynamics.

    This strategy uses MIDI Main Volume controller (CC7) to represent volume
    changes, with notes played at constant velocity. Some MIDI players prefer
    this over Expression (CC11).
    """

    CONTROLLER_NUM = 7  # Main Volume

    def get_note_velocity(self, state: 'Pass2State', adjusted_velocity: int) -> int:
        return self.constant_velocity  # Use constant velocity

    def get_note_preamble_events(self, state: 'Pass2State', adjusted_velocity: int) -> List[Dict]:
        # Emit CC7 before each note
        return [{
            'type': 'controller',
            'time': state.total_time,
            'controller': self.CONTROLLER_NUM,
            'value': adjusted_velocity
        }]

    def handle_volume_event(self, state: 'Pass2State', value: int,
                           scaled_value: int) -> List[Dict]:
        # Emit CC7 immediately
        return [{
            'type': 'controller',
            'time': state.total_time,
            'controller': self.CONTROLLER_NUM,
            'value': scaled_value
        }]

    def handle_volume_fade(self, state: 'Pass2State',
                          start_scaled: int, target_scaled: int,
                          fade_duration_midi: int, generate_fade_events_fn) -> List[Dict]:
        # Generate CC7 fade events
        return generate_fade_events_fn(
            'controller', start_scaled, target_scaled,
            fade_duration_midi, state.total_time,
            self.CONTROLLER_NUM
        )


def create_render_strategy(strategy_name: str, constant_velocity: int = 100) -> MidiRenderStrategy:
    """Create a render strategy instance from config name.

    Args:
        strategy_name: Strategy name ('velocity', 'expression', 'cc7')
        constant_velocity: Fixed velocity for controller strategies

    Returns:
        MidiRenderStrategy instance
    """
    strategies = {
        'velocity': VelocityStrategy,
        'expression': ExpressionStrategy,
        'cc7': CC7Strategy,
    }
    strategy_class = strategies.get(strategy_name, VelocityStrategy)
    return strategy_class(constant_velocity)


@dataclass
class ROMTable:
    """Configuration for a table to read from ROM."""
    address: int
    size: int  # number of items
    data_type: str = 'B'  # struct format code (B=byte, H=ushort, etc.)


@dataclass
class SongMetadata:
    """Metadata for a single song."""
    id: int
    title: Optional[str] = None
    sector: Optional[int] = None
    length: int = 0
    offset: Optional[int] = None
    file_path: Optional[str] = None  # ISO path or default_source_file path, or name of a PSF file; `offset` is its address in memory
    disc: Optional[int] = None  # For a game on several discs (see `discs` in ff9.yaml)
    time_signature: Optional[str] = None  # Such as "3/4", for songs whose data doesn't have it
    pickup: Optional[str] = None  # Length of a short first bar, such as "1/4"; needs time_signature
    feel: Optional[str] = None  # 'compound' writes 4/4 with triplets as 12/8, 'swing' long-short pairs as eighths, 'straight' neither; None to judge
    game_value: int = 0  # Value that the game sets while the song plays: jumps that need more are left out (PSX FE07)
    key: Optional[str] = None  # Such as "D major" or "G# minor", where the estimate is wrong


@dataclass
class NoteLengths:
    """Tracks the commands that override the lengths given with notes, ties and rests."""
    once: int = 0  # For the next note only (0 = none)
    fixed: int = 0  # For all notes until changed (0 = none)
    last: int = 0

    def update(self, event: IREvent) -> None:
        """Execute an event if it is a length command."""
        if event.type == IREventType.UTILITY_DURATION:
            self.once = self.last = int(event.value or 0)
            self.fixed = 0
        elif event.type == IREventType.FIXED_DURATION:
            delta = int(event.value or 0)
            self.fixed = max(1, min(255, self.last + delta)) if delta else 0

    def take(self, duration: int) -> int:
        """Get the playing length of the next note, given its length in the sequence."""
        self.last = self.fixed or self.once or duration
        self.once = 0
        return self.last


def instrument_name(program: int, instrument: str, named: bool, player: str = '') -> str:
    """Name an instrument with the game's own number, such as "Flute 2 (17)", for the second player of sample 17.

    Args:
        program: GM program
        instrument: The game's number of the sample
        named: False if the sample has no GM instrument yet
        player: Text to add if several play it
    """
    if not named:
        return f"Instrument {instrument}{player}"
    name, _, kind = GM_INSTRUMENTS[program].partition(' (')
    return f"{name}{player} ({kind[:-1] + ', ' if kind else ''}{instrument})"


def merge_tempos(tracks: List[List[Dict]], default_tempo: float) -> None:
    """Replace the tempo commands of all voices by one list of tempo changes, in the first track.

    The voices share one tempo: a fade starts at the current tempo, whichever voice set it, and
    any later tempo command cancels it (FF6 11AF and 11B8, FF8 8001C39C and 8001C3E8, FF9 8005EDA0
    and 8005EDEC, CC 80053FFC and 80054048).
    """
    commands = sorted((e for track in tracks for e in track if e['type'] in ('tempo', 'tempo_fade')),
                      key=lambda e: e['time'])
    if not any(e['type'] == 'tempo_fade' for e in commands):
        return
    for track in tracks:
        track[:] = [e for e in track if e['type'] not in ('tempo', 'tempo_fade')]
    tempos: Dict[int, float] = {}
    current = default_tempo
    for index, command in enumerate(commands):
        start, target = command['time'], command['tempo']
        if command['type'] == 'tempo' or not command['duration']:
            tempos[start] = current = target
            continue
        cancelled = commands[index + 1]['time'] if index + 1 < len(commands) else math.inf
        initial, steps = current, command['duration'] // 2  # One step for each native tick
        for step in range(steps + 1):
            if start + step * 2 >= cancelled:
                break
            tempos[start + step * 2] = current = initial + (target - initial) * step / steps
    tracks[0].extend({'type': 'tempo', 'time': time, 'tempo': tempo} for time, tempo in sorted(tempos.items()))


@dataclass
class FadingLevel:
    """A level that commands set at once or fade over time (1.0 = full)."""
    value: float
    step: float = 0.0  # Change per native tick
    ticks: int = 0  # Native ticks left in the fade

    def fade(self, target: float, ticks: int) -> None:
        self.step = (target - self.value) / ticks
        self.ticks = ticks

    def advance(self, ticks: int) -> None:
        ticks = min(ticks, self.ticks)
        self.value += self.step * ticks
        self.ticks -= ticks


def follow_level(note: Dict, first: int, last: int, start: int, stop: int) -> None:
    """Add a stretch of time to a sounding note, in which its level goes from first to last between start and stop.

    Sets 'levels' (at the start and end of the note) and, if the level changes, 'change' (when that begins and ends).
    """
    before = note.get('levels')
    note['levels'] = (before[0] if before else first, last)
    times = [start] if before and before[1] != first else []
    if last != first:
        times += [start, stop]
    if times:
        note['change'] = (note.get('change', times)[0], times[-1])


SLIDES = (IREventType.PITCH_SLIDE, IREventType.PORTAMENTO_ON, IREventType.PORTAMENTO_OFF)


@dataclass
class PitchSlides:
    """Pitch slides of a voice. Notes get them as 'slides': (start after the note's, length, semitones), in MIDI ticks.

    A note that portamento reaches from the one before has 'glide' instead: (length, semitones from that note).
    """
    tick_scale: int
    pending: Optional[Tuple[int, int]] = None  # Length and semitones, for the next note or tie
    every: Optional[Tuple[int, int, int]] = None  # Delay, length and semitones, for all notes
    portamento: int = 0  # Length, for all notes
    previous: Optional[int] = None  # Pitch at the end of the last note, unless a rest came after it

    def command(self, event: IREvent) -> None:
        """Take a slide command."""
        if event.type == IREventType.PITCH_SLIDE:
            self.pending = (event.duration or 0, int(event.value or 0))
        elif event.type == IREventType.PORTAMENTO_OFF:
            self.every, self.portamento = None, 0
        elif len(event.operands) >= 3:
            self.every = (event.operands[0], event.operands[1], event.operands[2] - (event.operands[2] & 0x80) * 2)
        else:
            self.portamento, self.previous = event.operands[0], None

    def note(self, note: Dict) -> None:
        """Give a new note its slides."""
        if note['percussion'] or note['instrument'] == NOISE:
            self.pending = self.previous = None
            return
        if self.portamento and self.previous not in (None, note['note']):
            note['glide'] = (self.portamento * self.tick_scale, note['note'] - self.previous)
        if self.every and self.every[2]:
            note['slides'] = [(self.every[0] * self.tick_scale, self.every[1] * self.tick_scale, self.every[2])]
        self.previous = note['note']
        self.add(note, 0)

    def add(self, note: Optional[Dict], start: int) -> None:
        """Give the waiting slide to a note, from a time after its start: 0, or where a tie extends it."""
        if note and self.pending and self.pending[1] and note['instrument'] != NOISE:
            note.setdefault('slides', []).append((start, self.pending[0] * self.tick_scale, self.pending[1]))
            self.previous = (self.previous or note['note']) + self.pending[1]
        self.pending = None

    def rest(self) -> None:
        """Portamento starts anew after a rest."""
        self.previous = None


@dataclass
class Pass2State:
    """Mutable state for Pass 2 MIDI event generation.

    This dataclass consolidates all state variables used during Pass 2 processing,
    eliminating ~70 lines of duplicated initialization code between PSX and SNES formats.

    Volume representation is normalized to float (0.0-1.0 range, 1.0 = normal) across
    both PSX and SNES formats for consistency and cleaner math.
    """

    # Configuration (immutable after init)
    midi_strategy: str = 'velocity'
    constant_velocity: int = 100
    render_strategy: Optional[MidiRenderStrategy] = None  # Strategy instance (replaces midi_strategy branching)
    apply_multiplier: bool = True
    apply_master_volume_config: bool = True
    velocity_scale: float = 1.0
    tick_scale: int = 2

    # Playback state (mutable)
    total_time: int = 0
    octave: int = 4
    tempo: float = 120.0  # BPM
    current_pan: int = 64
    program: int = 0  # GM program last selected
    perc_key: int = 0  # Drum key of the current patch (0 = melodic; SNES)
    instrument: Tuple[bool, int] = (False, 0)  # The game's number (True if a key split instrument; PSX)
    sample: str = '00'  # Number of the sample last selected (SNES)
    named: bool = False  # Whether it has a GM instrument yet (SNES)
    noise: bool = False  # The noise generator replaces the sample
    noise_selected: bool = False  # Whether the last MIDI program change was for it
    percussion_mode: bool = False  # PSX drum kit mode: the note number selects a drum
    drums: Optional[List[Tuple[float, int, int, int]]] = None  # Expression, pan, sample and key of each drum, if the kit sets them (FF7)
    transpose_octaves: int = 0  # From the patch map
    transpose_semitones: float = 0.0  # From the sequence

    # Volume state (mutable) - NORMALIZED TO FLOAT (1.0 = normal)
    master_volume: float = 1.0
    volume_multiplier: float = 1.0

    # Volume fade state (mutable) - BOTH PSX AND SNES

    # Articulation state (mutable)
    slur_enabled: bool = False
    roll_enabled: bool = False
    slur_start: int = -1  # When the slur began (MIDI ticks)
    roll_start: int = -1
    staccato_percentage: float = 100
    lengths: 'NoteLengths' = field(default_factory=lambda: NoteLengths())
    gate_time: int = 2  # Native ticks before full duration when note-off happens
    last_length: int = 0  # Native length of the last note or tie
    tie_broken: bool = False  # The driver released the last note, so a tie doesn't extend it (CT)

    # Execution state (mutable)
    current_voice_num: int = 0
    i: int = 0  # Event stream pointer
    iteration_count: int = 0
    midi_events: List[Dict] = field(default_factory=list)

    # References (immutable) - set during initialization
    ir_events: List[IREvent] = field(default_factory=list)

    def apply_lengths(self, event: IREvent) -> IREvent:
        """Give a note, tie or rest its playing length.

        This has to happen during playback: before a loop start, a length command affects
        the first play only.
        """
        if event.is_note_event():
            assert event.duration is not None, "Note events must have duration"
            event = replace(event, duration=self.lengths.take(event.duration))
        return event

    def noise_note(self) -> Dict:
        """What the noise generator changes about the next note, if it is on. Writes the program changes for it."""
        if self.noise != self.noise_selected:
            self.midi_events.append({'type': 'program_change', 'time': self.total_time,
                                     'patch': NOISE_NOTE['program'] if self.noise else self.program})
            self.noise_selected = self.noise
        return NOISE_NOTE if self.noise else {}

    def begin_slur(self) -> None:
        """Turn on a slur."""
        self.slur_enabled, self.slur_start = True, self.total_time

    def begin_roll(self) -> None:
        """Turn on a roll."""
        self.roll_enabled, self.roll_start = True, self.total_time

    def end_slur(self, slur: bool = True, roll: bool = True) -> None:
        """End a slur, a roll or both, and release the note before it as usual.

        The driver looks ahead to the next note, so the last note of a slur is not held. It looks when a note
        or rest starts, so a rest or patch change doesn't end a slur that began just before it.
        """
        slur = slur and self.slur_start < self.total_time
        roll = roll and self.roll_start < self.total_time
        held = self.slur_enabled or self.roll_enabled
        self.slur_enabled = self.slur_enabled and not slur
        self.roll_enabled = self.roll_enabled and not roll
        if slur and (last := self.last_note()) and last['time'] + last['written_duration'] == self.total_time:
            last['slurred'] = False
        if not held or self.slur_enabled or self.roll_enabled:
            return
        self.release_last_note()

    def release_last_note(self) -> None:
        """Shorten a held note that ends now to its usual length."""
        last = self.last_note()
        if last and last['time'] + last['duration'] == self.total_time:
            last['duration'] -= (self.last_length - self.gated(self.last_length)) * self.tick_scale
            last['slurred'] = False

    def last_note(self) -> Optional[Dict]:
        """The latest note event."""
        return next((e for e in reversed(self.midi_events) if e['type'] == 'note'), None)

    def gated(self, length: int) -> int:
        """Native ticks that a note, or the last tie of a note, sounds without a slur.

        The drivers release a note when its counter reaches exactly the gate time. A shorter note starts
        below that, and is held until the next one.
        """
        return length - self.gate_time if length > self.gate_time else length

    def tied_note(self) -> Optional[Dict]:
        """The note that a tie starting now extends. After a rest there is none."""
        if self.tie_broken:
            return None
        last = self.last_note()
        return last if last and last['time'] + last['written_duration'] == self.total_time else None

    def apply_transpose(self, event: IREvent) -> None:
        """Execute a TRANSPOSE event."""
        semitones = float(event.value or 0)
        self.transpose_semitones = semitones + (self.transpose_semitones if event.metadata['relative'] else 0)

    @property
    def transpose_notes(self) -> int:
        """Sequence transposition, rounded to a whole semitone."""
        return math.floor(self.transpose_semitones + 0.5)
