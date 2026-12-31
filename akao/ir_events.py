#!/usr/bin/env python3
"""
Intermediate Representation (IR) for game music sequences.
Represents parsed music data before loop expansion and MIDI generation.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple
from enum import Enum


class IREventType(Enum):
    """Types of IR events."""
    NOTE = "note"
    REST = "rest"
    TIE = "tie"
    TEMPO = "tempo"
    TEMPO_FADE = "tempo_fade"
    TIME_SIGNATURE = "time_signature"
    PATCH_CHANGE = "patch_change"
    OCTAVE_SET = "octave_set"
    OCTAVE_INC = "octave_inc"
    OCTAVE_DEC = "octave_dec"
    VOLUME = "volume"
    VOLUME_FADE = "volume_fade"
    PAN = "pan"
    PAN_FADE = "pan_fade"
    VIBRATO_ON = "vibrato_on"
    VIBRATO_OFF = "vibrato_off"
    TREMOLO_ON = "tremolo_on"
    TREMOLO_OFF = "tremolo_off"
    PITCH_SLIDE = "pitch_slide"  # Of the next note, or of the sounding one at a tie
    PORTAMENTO_ON = "portamento_on"
    PORTAMENTO_OFF = "portamento_off"
    SLUR_ON = "slur_on"
    SLUR_OFF = "slur_off"
    ROLL_ON = "roll_on"
    ROLL_OFF = "roll_off"
    EARLY_RELEASE = "early_release"  # Whether notes end a little before the next one (PSX)
    PERCUSSION_MODE_ON = "percussion_mode_on"
    PERCUSSION_MODE_OFF = "percussion_mode_off"
    LOOP_START = "loop_start"
    LOOP_END = "loop_end"
    LOOP_BRANCH = "loop_branch"  # Jump on a given iteration, staying in the loop (PSX)
    LOOP_BREAK = "loop_break"  # Selective repeat / conditional jump
    LOOP_COUNTER_RESET = "loop_counter_reset"
    LOOP_MARK = "loop_mark"  # Mark loop point for goto (SD3-style)
    GOTO = "goto"
    CALL = "call"  # Jump to a subroutine (PSX)
    RETURN = "return"
    GAME_JUMP = "game_jump"  # Jump if a value set by the game is at least `condition` (PSX)
    HALT = "halt"
    ENVELOPE = "envelope"
    GAIN = "gain"
    STACCATO = "staccato"
    UTILITY_DURATION = "utility_duration"
    FIXED_DURATION = "fixed_duration"  # Length for all following notes (PSX)
    TRANSPOSE = "transpose"
    MASTER_VOLUME = "master_volume"
    VOLUME_MULTIPLIER = "volume_multiplier"
    ECHO_VOLUME = "echo_volume"
    ECHO_SETTINGS = "echo_settings"
    PAN_SWEEP = "pan_sweep"
    NOISE = "noise"  # Whether the sound chip's noise generator replaces the voice's sample
    NOP = "nop"
    UNKNOWN = "unknown"


@dataclass
class IREvent:
    """Base class for all IR events.

    Each event represents a parsed opcode or note event from the original sequence.
    Events are stored in linear order as they appear in the source data, without
    loop expansion. The second pass will expand loops and generate MIDI events.
    """
    type: IREventType
    offset: int  # Byte offset in original data

    # Optional fields used by various event types
    # Note/Rest/Tie events
    note_num: Optional[int] = None  # 0-11 for C to B
    duration: Optional[int] = None  # In MIDI ticks

    # State change events
    value: Optional[int|float] = None  # Generic value field
    operands: List[int] = field(default_factory=list)  # Raw operand bytes

    # For loop events
    loop_count: Optional[int] = None
    target_offset: Optional[int] = None  # Jump target for goto/loop_break
    condition: Optional[int] = None  # For conditional jumps (selective repeat)
    restore_octave: Optional[bool] = None  # For loop_end, restore octave to value at loop_start

    # For patch changes - track instrument context
    inst_id: Optional[int] = None  # Game-specific instrument ID
    gm_patch: Optional[int] = None  # General MIDI patch (negative = percussion)
    transpose: int = 0  # Octave transpose for this instrument

    # Additional metadata
    metadata: Dict[str, Any] = field(default_factory=dict)

    def is_note_event(self) -> bool:
        """Check if this is a note, rest, or tie event."""
        return self.type in (IREventType.NOTE, IREventType.REST, IREventType.TIE)

    def is_loop_event(self) -> bool:
        """Check if this is a loop control event."""
        return self.type in (IREventType.LOOP_START, IREventType.LOOP_END,
                           IREventType.LOOP_BRANCH, IREventType.LOOP_BREAK, IREventType.LOOP_MARK, IREventType.GOTO,
                           IREventType.CALL, IREventType.RETURN, IREventType.GAME_JUMP)


@dataclass
class IRVoice:
    """Represents a single voice/track's parsed event stream.

    Contains the linear event sequence and disassembly, ready for expansion
    and MIDI generation in pass 2.
    """
    voice_num: int
    events: List[IREvent] = field(default_factory=list)
    disasm: List[str] = field(default_factory=list)

    # Initial state for this voice
    initial_octave: int = 4
    initial_velocity: int = 100
    initial_tempo: int = 120

    def __len__(self) -> int:
        """Return number of events in this voice."""
        return len(self.events)

    def get_note_events(self) -> List[IREvent]:
        """Get only note/rest/tie events."""
        return [e for e in self.events if e.is_note_event()]

    def get_loop_events(self) -> List[IREvent]:
        """Get only loop control events."""
        return [e for e in self.events if e.is_loop_event()]


@dataclass
class IRSequence:
    """Represents a complete multi-voice sequence.

    Contains all voices for a song, ready for MIDI generation.
    """
    song_id: int
    title: str
    voices: List[IRVoice] = field(default_factory=list)

    # Global sequence properties
    base_tempo: int = 120
    time_signature: tuple = (4, 4)

    def __len__(self) -> int:
        """Return number of voices in this sequence."""
        return len(self.voices)

    def add_voice(self, voice: IRVoice):
        """Add a voice to this sequence."""
        self.voices.append(voice)


# Helper functions for creating common event types

def make_note(offset: int, note_num: int, duration: int) -> IREvent:
    """Create a note event."""
    return IREvent(
        type=IREventType.NOTE,
        offset=offset,
        note_num=note_num,
        duration=duration
    )


def make_rest(offset: int, duration: int) -> IREvent:
    """Create a rest event."""
    return IREvent(
        type=IREventType.REST,
        offset=offset,
        duration=duration
    )


def make_tie(offset: int, duration: int) -> IREvent:
    """Create a tie event."""
    return IREvent(
        type=IREventType.TIE,
        offset=offset,
        duration=duration
    )


def make_tempo(offset: int, bpm: float, operands: Optional[List[int]] = None) -> IREvent:
    """Create a tempo change event.

    Args:
        offset: Byte offset in original data
        bpm: Tempo in beats per minute (floating point)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.TEMPO,
        offset=offset,
        value=bpm,  # Store BPM directly (format-independent)
        operands=operands or []
    )


def make_tempo_fade(offset: int, duration: int, target_bpm: float,
                    operands: Optional[List[int]] = None) -> IREvent:
    """Create a tempo fade event.

    Args:
        offset: Byte offset in original data
        duration: Fade duration in native ticks
        target_bpm: Target tempo in beats per minute (floating point)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.TEMPO_FADE,
        offset=offset,
        duration=duration,
        value=target_bpm,
        operands=operands or []
    )


def make_time_signature(offset: int, ticks_per_beat: int, beats: int,
                        operands: Optional[List[int]] = None) -> Optional[IREvent]:
    """Create a time signature event.

    Args:
        offset: Byte offset in original data
        ticks_per_beat: Native ticks per beat (0xC0 = whole note)
        beats: Beats per measure
        operands: Raw operand bytes from the original format

    Returns:
        The event, or None if the operands are not a metre (some songs use 0/0)
    """
    if beats == 0 or ticks_per_beat not in (0xC0, 0x60, 0x30, 0x18, 0x0C):
        return None
    return IREvent(
        type=IREventType.TIME_SIGNATURE,
        offset=offset,
        operands=operands or [],
        metadata={'beats': beats, 'beat_type': 0xC0 // ticks_per_beat}
    )


def make_patch_change(offset: int, inst_id: int, gm_patch: Optional[int] = None,
                     transpose: int = 0, operands: Optional[List[int]] = None, split: bool = False,
                     sample: str = '', named: bool = True) -> IREvent:
    """Create a patch change event.

    Args:
        offset: Byte offset of the opcode
        inst_id: The game's instrument number
        gm_patch: GM program or negative drum key; None if it depends on the notes (PSX)
        transpose: Octaves to transpose
        operands: Raw operand bytes
        split: True if inst_id is a key split instrument rather than a sample (PSX)
        sample: Number of the sample that inst_id stands for (SNES)
        named: False if it has no GM instrument yet (SNES)
    """
    return IREvent(
        type=IREventType.PATCH_CHANGE,
        offset=offset,
        inst_id=inst_id,
        gm_patch=gm_patch,
        transpose=transpose,
        operands=operands or [],
        metadata={'split': split, 'sample': sample, 'named': named}
    )


def make_octave_set(offset: int, octave: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create an octave set event."""
    return IREvent(
        type=IREventType.OCTAVE_SET,
        offset=offset,
        value=octave,
        operands=operands or []
    )


def make_octave_inc(offset: int) -> IREvent:
    """Create an octave increment event."""
    return IREvent(type=IREventType.OCTAVE_INC, offset=offset)


def make_octave_dec(offset: int) -> IREvent:
    """Create an octave decrement event."""
    return IREvent(type=IREventType.OCTAVE_DEC, offset=offset)


def make_volume(offset: int, volume: float, operands: Optional[List[int]] = None) -> IREvent:
    """Create a volume change event.

    Args:
        offset: Byte offset in original data
        volume: Volume level (normalized 0.0-1.0 range, where 1.0 = 100%)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.VOLUME,
        offset=offset,
        value=volume,
        operands=operands or []
    )


def make_volume_fade(offset: int, duration: int, target_volume: float,
                     operands: Optional[List[int]] = None) -> IREvent:
    """Create a volume fade event.

    Args:
        offset: Byte offset in original data
        duration: Fade duration in native ticks
        target_volume: Target volume level (normalized 0.0-1.0 range, where 1.0 = 100%)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.VOLUME_FADE,
        offset=offset,
        duration=duration,
        value=target_volume,
        operands=operands or []
    )


def make_pan(offset: int, pan: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a pan change event."""
    return IREvent(
        type=IREventType.PAN,
        offset=offset,
        value=pan,
        operands=operands or []
    )


def make_pan_sweep(offset: int, on: bool, settings: Optional[Dict[str, Any]] = None,
                   operands: Optional[List[int]] = None) -> IREvent:
    """Create a pan sweep event. The settings are those of the platform's own sweep; none = go on with the last ones."""
    return IREvent(
        type=IREventType.PAN_SWEEP,
        offset=offset,
        value=int(on),
        operands=operands or [],
        metadata=settings or {}
    )


def make_pan_fade(offset: int, duration: int, target_pan: int,
                  operands: Optional[List[int]] = None) -> IREvent:
    """Create a pan fade event.

    Args:
        offset: Byte offset in original data
        duration: Fade duration in native ticks
        target_pan: Target pan value (0-127 MIDI scale)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.PAN_FADE,
        offset=offset,
        duration=duration,
        value=target_pan,
        operands=operands or []
    )


def make_loop_start(offset: int, count: Optional[int] = None,
                    operands: Optional[List[int]] = None) -> IREvent:
    """Create a loop start event.

    Args:
        offset: Byte offset in original data
        count: Total number of plays (SNES only, None = repeat forever; PSX has it on the loop end)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.LOOP_START,
        offset=offset,
        loop_count=count,
        operands=operands or []
    )


def make_loop_end(offset: int, restore_octave: bool = False,
                  loop_count: Optional[int] = None) -> IREvent:
    """Create a loop end event.

    Args:
        offset: Byte offset in original data
        restore_octave: Reset the octave to its value at the loop start on repeat
        loop_count: Total number of plays (PSX only; None = repeat forever)
    """
    return IREvent(
        type=IREventType.LOOP_END, 
        offset=offset, 
        restore_octave=restore_octave,
        loop_count=loop_count
    )


def make_loop_mark(offset: int) -> IREvent:
    """Create a loop mark event (marks loop point for goto)."""
    return IREvent(type=IREventType.LOOP_MARK, offset=offset)


def make_loop_counter_reset(offset: int) -> IREvent:
    """Create an event that resets the voice's selective repeat counter (SoM)."""
    return IREvent(type=IREventType.LOOP_COUNTER_RESET, offset=offset)


def make_loop_branch(offset: int, condition: int, target_offset: int,
                     operands: Optional[List[int]] = None) -> IREvent:
    """Create a loop branch event (jump on iteration, without leaving the loop)."""
    return IREvent(
        type=IREventType.LOOP_BRANCH,
        offset=offset,
        condition=condition,
        target_offset=target_offset,
        operands=operands or []
    )


def make_loop_break(offset: int, condition: Optional[int], target_offset: Optional[int],
                   operands: Optional[List[int]] = None) -> IREvent:
    """Create a loop break (selective repeat) event.

    Without a condition and target it leaves the loop on the last play (SD3).
    """
    return IREvent(
        type=IREventType.LOOP_BREAK,
        offset=offset,
        condition=condition,
        target_offset=target_offset,
        operands=operands or []
    )


def make_goto(offset: int, target_offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a goto event."""
    return IREvent(
        type=IREventType.GOTO,
        offset=offset,
        target_offset=target_offset,
        operands=operands or []
    )


def make_call(offset: int, target_offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a subroutine call event."""
    return IREvent(type=IREventType.CALL, offset=offset, target_offset=target_offset, operands=operands or [])


def make_return(offset: int) -> IREvent:
    """Create an event that goes back to after the latest call."""
    return IREvent(type=IREventType.RETURN, offset=offset)


def make_game_jump(offset: int, condition: int, target_offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a jump that depends on a value set by the game (see SongMetadata.game_value)."""
    return IREvent(type=IREventType.GAME_JUMP, offset=offset, condition=condition, target_offset=target_offset,
                   operands=operands or [])


def make_halt(offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a halt event."""
    return IREvent(
        type=IREventType.HALT,
        offset=offset,
        operands=operands or []
    )


def make_vibrato_on(offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a vibrato on event."""
    return IREvent(
        type=IREventType.VIBRATO_ON,
        offset=offset,
        operands=operands or [],
        metadata={'params': operands} if operands else {}
    )


def make_vibrato_off(offset: int) -> IREvent:
    """Create a vibrato off event."""
    return IREvent(type=IREventType.VIBRATO_OFF, offset=offset)


def make_tremolo_on(offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a tremolo on event."""
    return IREvent(
        type=IREventType.TREMOLO_ON,
        offset=offset,
        operands=operands or [],
        metadata={'params': operands} if operands else {}
    )


def make_tremolo_off(offset: int) -> IREvent:
    """Create a tremolo off event."""
    return IREvent(type=IREventType.TREMOLO_OFF, offset=offset)


def make_pitch_slide(offset: int, length: int, semitones: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a slide of the next note's pitch, from its start, by a number of semitones."""
    return IREvent(type=IREventType.PITCH_SLIDE, offset=offset, duration=length, value=semitones, operands=operands or [])


def make_portamento_on(offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a portamento on event."""
    return IREvent(
        type=IREventType.PORTAMENTO_ON,
        offset=offset,
        operands=operands or [],
        metadata={'params': operands} if operands else {}
    )


def make_portamento_off(offset: int) -> IREvent:
    """Create a portamento off event."""
    return IREvent(type=IREventType.PORTAMENTO_OFF, offset=offset)


def make_slur_on(offset: int) -> IREvent:
    """Create a slur on event."""
    return IREvent(type=IREventType.SLUR_ON, offset=offset)


def make_slur_off(offset: int) -> IREvent:
    """Create a slur off event."""
    return IREvent(type=IREventType.SLUR_OFF, offset=offset)


def make_roll_on(offset: int) -> IREvent:
    """Create a roll on event."""
    return IREvent(type=IREventType.ROLL_ON, offset=offset)


def make_roll_off(offset: int) -> IREvent:
    """Create a roll off event."""
    return IREvent(type=IREventType.ROLL_OFF, offset=offset)


def make_early_release(offset: int, on: bool) -> IREvent:
    """Create an event that turns the gap before the next note on or off."""
    return IREvent(type=IREventType.EARLY_RELEASE, offset=offset, value=int(on))


def make_percussion_mode_on(offset: int, drums: Optional[List[Tuple[float, int, int, int]]] = None,
                            operands: Optional[List[int]] = None) -> IREvent:
    """Create a percussion mode on event.

    Args:
        offset: Byte offset of the opcode
        drums: Expression and pan (0-127) that each drum gives the voice, its sample and the key that plays it (FF7)
        operands: Raw operand bytes
    """
    return IREvent(type=IREventType.PERCUSSION_MODE_ON, offset=offset, operands=operands or [],
                   metadata={'drums': drums} if drums else {})


def make_percussion_mode_off(offset: int) -> IREvent:
    """Create a percussion mode off event."""
    return IREvent(type=IREventType.PERCUSSION_MODE_OFF, offset=offset)


def make_staccato(offset: int, percentage: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a staccato event.

    Args:
        offset: Byte offset in original data
        percentage: Note duration multiplier (0-100+)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.STACCATO,
        offset=offset,
        value=percentage,
        operands=operands or []
    )


def make_utility_duration(offset: int, duration: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a utility duration event.

    This overrides the duration table for the next note only.

    Args:
        offset: Byte offset in original data
        duration: Duration value to use for next note (in native ticks)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.UTILITY_DURATION,
        offset=offset,
        value=duration,
        operands=operands or []
    )


def make_fixed_duration(offset: int, delta: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create a fixed duration event.

    All following notes, ties and rests last as long as the previous one plus delta (in
    native ticks). A delta of 0 goes back to the lengths in the sequence.
    """
    return IREvent(
        type=IREventType.FIXED_DURATION,
        offset=offset,
        value=delta,
        operands=operands or []
    )


def make_transpose(offset: int, semitones: float, relative: bool = False,
                   operands: Optional[List[int]] = None) -> IREvent:
    """Create a transpose event, which sets or (if relative) changes the track's transposition."""
    return IREvent(
        type=IREventType.TRANSPOSE,
        offset=offset,
        value=semitones,
        operands=operands or [],
        metadata={'relative': relative}
    )


def make_master_volume(offset: int, volume: float, operands: Optional[List[int]] = None) -> IREvent:
    """Create a master volume event.

    Sets a global volume multiplier that affects all subsequent volume changes.
    Used in SoM (0xF8).

    Args:
        offset: Byte offset in original data
        volume: Master volume value (normalized 0.0-1.0 range, where 1.0 = 100%)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.MASTER_VOLUME,
        offset=offset,
        value=volume,
        operands=operands or []
    )


def make_volume_multiplier(offset: int, multiplier: float, operands: Optional[List[int]] = None) -> IREvent:
    """Create a volume multiplier event.

    Sets a per-track volume multiplier that affects note velocities.
    Used in CT/FF3 (0xF4/0xFD).

    Args:
        offset: Byte offset in original data
        multiplier: Volume multiplier value (normalized 0.0-1.0 range, where 1.0 = 100%)
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.VOLUME_MULTIPLIER,
        offset=offset,
        value=multiplier,
        operands=operands or []
    )


def make_echo_on(offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create an echo enable event.

    Enables SPC700 echo/reverb effect for this voice.
    Hardware effect - tracked for completeness but not rendered in MIDI.

    Args:
        offset: Byte offset in original data
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.ECHO_SETTINGS,
        offset=offset,
        value=1,  # 1 = on
        operands=operands or []
    )


def make_echo_off(offset: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create an echo disable event.

    Disables SPC700 echo/reverb effect for this voice.
    Hardware effect - tracked for completeness but not rendered in MIDI.

    Args:
        offset: Byte offset in original data
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.ECHO_SETTINGS,
        offset=offset,
        value=0,  # 0 = off
        operands=operands or []
    )


def make_adsr(offset: int, adsr_param: str, value: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create an ADSR envelope event.

    Sets SPC700 ADSR (Attack/Decay/Sustain/Release) envelope parameters.
    Hardware effect - tracked for completeness but not rendered in MIDI.

    Args:
        offset: Byte offset in original data
        adsr_param: Which ADSR parameter ("attack", "decay", "sustain", "release", "default")
        value: Parameter value
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.ENVELOPE,
        offset=offset,
        value=value,
        metadata={'adsr_param': adsr_param},
        operands=operands or []
    )


def make_unknown(offset: int, opcode: int, operands: Optional[List[int]] = None) -> IREvent:
    """Create an unknown opcode event.

    Represents an opcode that is not recognized or not yet implemented.
    Tracked for debugging and completeness but not rendered in output.

    Args:
        offset: Byte offset in original data
        opcode: The unknown opcode value
        operands: Raw operand bytes from the original format
    """
    return IREvent(
        type=IREventType.UNKNOWN,
        offset=offset,
        value=opcode,
        operands=operands or []
    )
