"""
Output generation for AKAO music sequences.

Generates MIDI files and text disassembly from parsed track data.
"""

import sys
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from midiutil import MIDIFile
from midiutil.MidiFile import GenericEvent, writeVarLength

from format_base import instrument_name, merge_tempos
from ir_events import IREventType


# Note names for text output
NOTE_NAMES = ["C ", "C#", "D ", "D#", "E ", "F ", "F#",
              "G ", "G#", "A ", "A#", "B "]


DRUM_CHANNEL = 9
MELODIC_CHANNELS = [c for c in range(16) if c != DRUM_CHANNEL]


class MidiPort(GenericEvent):
    """MIDI port meta event (FF 21), for songs that need more than one set of 16 channels."""
    evtname = 'MidiPort'

    def __init__(self, port: int):
        self.port = port
        super().__init__(0, 0)

    def serialize(self, previous_event_tick):
        return bytes(writeVarLength(self.tick - previous_event_tick)) + bytes((0xFF, 0x21, 1, self.port))


def disassemble_to_text(song, track_data: Dict, console_type: str,
                       format_handler) -> str:
    """Generate text disassembly of sequence from pre-parsed track data.

    Args:
        song: Song metadata (must have .id and .title attributes)
        track_data: Output from parse_all_tracks()
        console_type: 'snes' or 'psx'
        format_handler: Format handler instance (for SNES-specific methods)

    Returns:
        Formatted disassembly text
    """
    output = []
    header = track_data['header']

    # Different header formats for different console types
    if console_type == 'snes':
        # SNES format - add song header with title and location
        output.append(f"Song {song.id:02X} - {song.title}:")

        # Add song location info if available (from song_pointers)
        # Check if format handler has song_pointers attribute (SNES-specific)
        if hasattr(format_handler, 'song_pointers') and hasattr(format_handler, 'rom_offset_to_display_addr'):
            if song.id in format_handler.song_pointers:
                song_offset, song_length = format_handler.song_pointers[song.id]
                # Convert ROM offset to display format
                addr_str = format_handler.rom_offset_to_display_addr(song_offset)
                output.append(f"  Start {addr_str}  Length {song_length:04X}")

        # Read and display instrument table
        instrument_table = header.get('instrument_table', [])
        if instrument_table:
            inst_str = ' '.join(f"{inst:02X}" for inst in instrument_table)
            output.append(f"  Instruments: {inst_str}")

        # Read and display percussion table (CT/FF3-specific)
        percussion_table = header.get('percussion_table', [])
        if percussion_table:
            output.append("  Percussion:")
            for i, entry in enumerate(percussion_table):
                if entry['instrument_id'] != 0 or entry['note'] != 0 or entry['pan'] != 0:
                    output.append(f"    {i:02X}: instr {entry['instrument_id']:02X}, note {entry['note']:02X}, pan {entry['pan']:02X}")

        # Voice start addresses
        output.append("  Voice start addresses:")
        voice_addrs = []
        for i, ptr in enumerate(header['voice_pointers']):
            if ptr >= 0x100:
                voice_addrs.append(f"{i}:{ptr:04X}")
        # Print 8 per line
        for i in range(0, len(voice_addrs), 8):
            chunk = voice_addrs[i:i+8]
            output.append(f"    {' '.join(chunk)}")
        output.append("")
    else:
        # PSX AKAO format
        output.append(f"Magic:   {header['magic']}")
        output.append(f"ID:      {header['id']:02X}")
        output.append(f"Length:  {header['length']:04X}")
        output.append(f"Voice mask:  {header['voice_mask']:08X}")
        output.append(f"Voice count: {header['voice_count']}")
        output.append("")

        # List track offsets
        for voice_num in sorted(track_data['tracks'].keys()):
            offset = track_data['tracks'][voice_num]['offset']
            output.append(f"Voice {voice_num:02X} @ {offset:04X}")
        output.append("")

    # Output disassembly for each track
    for voice_num in sorted(track_data['tracks'].keys()):
        # Add voice label for SNES format
        if console_type == 'snes':
            output.append(f"    Voice {voice_num} data:")

        # Use pre-parsed disassembly lines
        disasm_lines = track_data['tracks'][voice_num]['disasm_lines']
        output.extend(disasm_lines)
        output.append("")

    return '\n'.join(output)


def dump_ir_to_text(song, track_data: Dict, loop_analysis: Dict) -> str:
    """Generate IR (Intermediate Representation) dump from pre-parsed track data.

    Args:
        song: Song metadata (must have .id and .title attributes)
        track_data: Output from parse_all_tracks()
        loop_analysis: Output from analyze_song_structure()

    Returns:
        Formatted IR dump text
    """
    output = []
    output.append(f"Song: {song.id:02X} {song.title}")
    output.append(f"Song length: {loop_analysis['song_length']} ticks")
    output.append("")

    for voice_num in sorted(track_data['tracks'].keys()):
        track = track_data['tracks'][voice_num]
        ir_events = track['ir_events']
        loop_info = loop_analysis['tracks'][voice_num]['loop_info']

        output.append(f"=== Voice {voice_num} ===")
        output.append("")

        # Dump IR events
        for idx, event in enumerate(ir_events):
            parts = [f"[{idx:03d}] @0x{event.offset:04X} {event.type.name + ' ':15s}"]

            # Add event-specific fields
            if event.type == IREventType.NOTE:
                note_name = NOTE_NAMES[event.note_num] if event.note_num is not None else '?'
                parts.append(f"note={event.note_num}({note_name:2s}) dur={event.duration}")
                # Add metadata
                if event.metadata:
                    meta_str = ', '.join(f"{k}={v}" for k, v in event.metadata.items())
                    parts.append(f" metadata={{{meta_str}}}")

            elif event.type in (IREventType.REST, IREventType.TIE):
                parts.append(f"dur={event.duration}")

            elif event.type == IREventType.PATCH_CHANGE:
                parts.append(f"inst_id=0x{event.inst_id:02X}")
                if event.gm_patch is None:
                    parts.append(f" split={event.metadata['split']}")
                else:
                    parts.append(f" gm_patch={event.gm_patch} transpose={event.transpose}")

            elif event.type == IREventType.TEMPO:
                parts.append(f"value={event.value}")

            elif event.type in (IREventType.OCTAVE_SET, IREventType.VOLUME, IREventType.PAN,
                                IREventType.UTILITY_DURATION, IREventType.FIXED_DURATION):
                parts.append(f"value={event.value}")

            elif event.type == IREventType.TRANSPOSE:
                parts.append(f"value={event.value} relative={event.metadata['relative']}")

            elif event.type in (IREventType.VOLUME_FADE, IREventType.PAN_FADE, IREventType.TEMPO_FADE):
                parts.append(f"dur={event.duration} target={event.value}")

            elif event.type == IREventType.TIME_SIGNATURE:
                parts.append(f"{event.metadata['beats']}/{event.metadata['beat_type']}")

            elif event.type == IREventType.LOOP_START:
                parts.append(f"count={event.loop_count}")

            elif event.type == IREventType.LOOP_END:
                parts.append(f"restore_octave={event.restore_octave}")
                if event.loop_count is not None:
                    parts.append(f" plays={event.loop_count}")

            elif event.type in (IREventType.GOTO, IREventType.CALL, IREventType.GAME_JUMP, IREventType.LOOP_BRANCH,
                                IREventType.LOOP_BREAK):
                parts.append(f"target=0x{event.target_offset:04X}")
                if event.condition is not None:
                    parts.append(f" cond={event.condition}")

            # Add operands if present
            if event.operands:
                op_str = ' '.join(f"{b:02X}" for b in event.operands)
                parts.append(f" operands=[{op_str}]")

            output.append(''.join(parts))

        # Add loop analysis summary
        output.append("")
        output.append("Loop Analysis:")
        output.append(f"  has_backwards_goto: {loop_info.get('has_backwards_goto', False)}")
        if loop_info.get('has_backwards_goto'):
            output.append(f"  goto_target_index: {loop_info.get('goto_target_idx', 'N/A')}")
        output.append(f"  intro_time: {loop_info.get('intro_time', 0)} ticks")
        output.append(f"  loop_time: {loop_info.get('loop_time', 0)} ticks")
        output.append(f"  target_time: {loop_info.get('target_time', 0)} ticks")
        output.append("")

    return '\n'.join(output)


def time_signatures(song, parsed_tracks: List[Dict]) -> List[Tuple[int, int, int]]:
    """Collect the (time, beats, beat type) of all time signatures.

    A signature in the song's configuration replaces those in the sequence. If a voice sets several at the
    same time, the last one counts.
    """
    if song.time_signature:
        beats, beat_type = song.time_signature.split('/')
        return [(0, int(beats), int(beat_type))]
    signatures = []
    for track in parsed_tracks:
        latest = {e['time']: (e['beats'], e['beat_type']) for e in track['events'] if e['type'] == 'time_signature'}
        signatures.extend((time, *metre) for time, metre in latest.items())
    return signatures


def organize_by_patch(parsed_tracks: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """Regroup the notes of all voices into one track per instrument of the game, plus one for drums.

    Notes keep their pitch: Pass 2 has already applied the patch's transposition. Where voices
    double a note, the longest one is kept; a note that is struck again is cut there.

    Returns:
        Tuple of (patch tracks, tempo events)
    """
    notes: Dict[Tuple, List[Dict]] = {}  # (is drums, GM program, instrument, is named) -> notes
    conductor_events = []
    for track in parsed_tracks:
        for event in track['events']:
            if event['type'] == 'note':
                instrument = (False, event['program'], event['instrument'], event['named'])
                notes.setdefault((True,) if event['percussion'] else instrument, []).append(dict(event))
            elif event['type'] == 'tempo':
                conductor_events.append(event)

    result = []
    for drums, *instrument in sorted(notes):
        kept: List[Dict] = []
        sounding: Dict[int, Dict] = {}  # Latest note of each pitch
        for event in sorted(notes[(drums, *instrument)], key=lambda e: (e['time'], e['note'], -e['written_duration'])):
            last = sounding.get(event['note'])
            if last and last['time'] == event['time']:
                last['velocity'] = max(last['velocity'], event['velocity'])
                continue
            if last:
                gap = event['time'] - last['time']
                last['duration'] = min(last['duration'], gap)
                last['written_duration'] = min(last['written_duration'], gap)
            sounding[event['note']] = event
            kept.append(event)
        result.append({
            'program': None if drums else instrument[0],
            'name': 'Drums' if drums else instrument_name(*instrument),
            'events': kept,
            'has_notes': True,
            'is_patch_based': True
        })
    return result, conductor_events


class MidiGenerator:
    """Generates MIDI files from parsed track data."""

    def __init__(self, format_handler, patch_based_tracks: bool):
        """Initialize MIDI generator.

        Args:
            format_handler: Format handler instance (for Pass 2 parsing)
            patch_based_tracks: If True, organize tracks by patch; if False, by voice
        """
        self.format_handler = format_handler
        self.patch_based_tracks = patch_based_tracks

    def generate(self, song, track_data: Dict, loop_analysis: Dict, output_path: Path):
        """Generate MIDI file from sequence with patch mapping support.

        Args:
            song: Song metadata (must have .id and .title attributes)
            track_data: Output from parse_all_tracks()
            loop_analysis: Output from analyze_song_structure()
            output_path: Path to write MIDI file
        """
        try:
            # Calculate target playthrough time: intro + 2 * loop (in native ticks)
            # Loop analyzer has already found the longest track
            intro_time = loop_analysis.get('longest_intro_time', 0)
            loop_time = loop_analysis.get('longest_loop_time', 0)
            target_loop_time = intro_time + 2 * loop_time
            print(f"DEBUG generate_midi {song.id:02X} {song.title}: intro_time={intro_time}, loop_time={loop_time}, target_loop_time={target_loop_time}", file=sys.stderr)

            # Parse all tracks (Pass 2)
            parsed_tracks = []
            for voice_num in sorted(track_data['tracks'].keys()):
                try:
                    # Pass 2 - expand IR events into MIDI events
                    midi_events = self.format_handler._parse_track_pass2(
                        track_data, voice_num, target_loop_time
                    )
                    has_notes = any(e['type'] == 'note' for e in midi_events)
                    parsed_tracks.append({
                        'voice_num': voice_num,
                        'events': midi_events,
                        'has_notes': has_notes
                    })
                except Exception as e:
                    raise Exception(f"Failed parsing track {voice_num}: {e}") from e

            merge_tempos([track['events'] for track in parsed_tracks], self.format_handler.default_tempo)

            if self.patch_based_tracks:
                # Organize by patch
                tracks_to_write, conductor_events = organize_by_patch(parsed_tracks)
            else:
                # Organize by sequence voice
                tracks_to_write = [t for t in parsed_tracks if t['has_notes']]
                # Extract conductor events from voice-based tracks
                conductor_events = []
                for track in parsed_tracks:
                    conductor_events.extend([e for e in track['events'] if e['type'] == 'tempo'])

            self._assign_channels(tracks_to_write)

            # Create MIDI file
            # Use 96 ticks per quarter note to match Perl MIDI module default
            # SNES duration_table values are already in this resolution
            num_tracks = len(tracks_to_write)
            midi = MIDIFile(num_tracks, file_format=1, ticks_per_quarternote=96)

            # Add tempo events to first track (tempo events apply globally in MIDI format 1)
            for event in conductor_events:
                time_beats = event['time'] / 96.0
                # Use BPM directly from IR event (already calculated in Pass 1)
                bpm = event['tempo']
                midi.addTempo(0, time_beats, bpm)

            # Voices repeat the song's time signatures; write each once
            signatures = sorted(set(time_signatures(song, parsed_tracks)))
            current = None
            for time, beats, beat_type in signatures:
                if (beats, beat_type) != current:
                    current = (beats, beat_type)
                    # 24 MIDI clocks per quarter note; one metronome click per beat
                    midi.addTimeSignature(0, time / 96.0, beats, beat_type.bit_length() - 1, 96 // beat_type)

            # Add tracks (now starting from 0 instead of 1)
            for track_idx, track_info in enumerate(tracks_to_write):
                self._write_midi_track(midi, track_idx, track_info, conductor_events if track_idx == 0 else [])

            if any(track['port'] for track in tracks_to_write):
                for track, track_info in zip(midi.tracks[1:], tracks_to_write):  # tracks[0] holds the tempo map
                    track.eventList.append(MidiPort(track_info['port']))

            # Disable deinterleaving to avoid "pop from empty list" errors in MIDIUtil
            # See: https://github.com/DataGreed/polyendtracker-midi-export/pull/5
            for track in midi.tracks:
                track.deinterleave = False

            # Debug: Write raw events structure before writing MIDI file
            debug_path = output_path.with_suffix('.events')
            self._write_debug_events(debug_path, tracks_to_write, conductor_events)

            # Write file
            with open(output_path, 'wb') as f:
                midi.writeFile(f)
        except Exception as e:
            import traceback
            raise Exception(f"MIDI generation failed: {e}\n{traceback.format_exc()}") from e

    def _assign_channels(self, tracks: List[Dict]) -> None:
        """Give each track a MIDI port and channel.

        Tracks that only play drums share the drum channel of port 0. The others get a channel
        of their own, 15 to a port; their drum notes, if any, go to that port's drum channel.
        """
        melodic = 0
        for track in tracks:
            track['drums_only'] = all(e['percussion'] for e in track['events'] if e['type'] == 'note')
            if track['drums_only']:
                track['port'], track['channel'] = 0, DRUM_CHANNEL
            else:
                track['port'] = melodic // len(MELODIC_CHANNELS)
                track['channel'] = MELODIC_CHANNELS[melodic % len(MELODIC_CHANNELS)]
                melodic += 1

    def _write_debug_events(self, output_path: Path, tracks_to_write: List[Dict], conductor_events: List[Dict]):
        """Write debug output of raw MIDI events structure to help diagnose issues."""
        debug_data = {
            'tempo_events': conductor_events,  # Tempo events now on track 0
            'tracks': []
        }

        for track_idx, track_info in enumerate(tracks_to_write):
            track_data = {
                'track_num': track_idx,  # Now 0-based
                'is_patch_based': track_info.get('is_patch_based', False),
            }

            if track_info.get('is_patch_based'):
                track_data['name'] = track_info['name']
            else:
                track_data['voice_num'] = track_info['voice_num']
            track_data['port'] = track_info['port']
            track_data['channel'] = track_info['channel']

            # Add events with converted time values
            track_data['events'] = []
            for event in track_info['events']:
                event_copy = dict(event)
                # Add time in beats for reference
                event_copy['time_beats'] = event['time'] / 96.0
                if event['type'] == 'note':
                    event_copy['duration_beats'] = event['duration'] / 96.0
                track_data['events'].append(event_copy)

            debug_data['tracks'].append(track_data)

        # Write to file
        with open(output_path, 'w') as f:
            json.dump(debug_data, f, indent=2)

    def _write_midi_track(self, midi: MIDIFile, track_num: int, track_info: Dict, tempo_events: Optional[List[Dict]] = None):
        """Write a single track to MIDI file.

        Args:
            midi: MIDIFile object
            track_num: Track number (0-based)
            track_info: Track information dict
            tempo_events: Optional list of tempo events (only for track 0)
        """
        if tempo_events is None:
            tempo_events = []

        is_patch_based = track_info.get('is_patch_based', False)
        channel = track_info['channel']

        if is_patch_based:
            midi.addTrackName(track_num, 0, track_info['name'])
            if not track_info['drums_only']:
                midi.addProgramChange(track_num, channel, 0, track_info['program'])
            for event in track_info['events']:
                if event['duration'] > 0:
                    midi.addNote(track_num, channel, max(0, min(127, event['note'])),
                                 event['time'] / 96.0, event['duration'] / 96.0, event['velocity'])
        else:
            # Voice-based track
            voice_num = track_info['voice_num']
            midi.addTrackName(track_num, 0, f"Voice {voice_num:02X}")

            for event in track_info['events']:
                time_beats = event['time'] / 96.0

                if track_info['drums_only'] and event['type'] != 'note':
                    # Several voices share the drum channel, so one voice's settings can't apply there
                    continue

                if event['type'] == 'program_change':
                    # All format handlers store GM patch in IR events (Pass 2 puts this in event['patch'])
                    gm_patch = event['patch']
                    midi.addProgramChange(track_num, channel, time_beats, gm_patch)

                elif event['type'] == 'note':
                    duration_beats = event['duration'] / 96.0
                    if duration_beats > 0:
                        # Transposition already applied in Pass 2 for all formats
                        note = event['note']
                        note = max(0, min(127, note))

                        midi.addNote(track_num, DRUM_CHANNEL if event['percussion'] else channel, note,
                                   time_beats, duration_beats, event['velocity'])

                elif event['type'] == 'controller':
                    # Controller change (CC) events
                    # Used for: CC7 (volume fade), CC10 (pan fade), CC11 (expression), CC68 (legato)
                    midi.addControllerEvent(track_num, channel, time_beats,
                                          event['controller'], event['value'])

                # Tempo events are now handled on track 0, not per-track
