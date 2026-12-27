"""Tests of how voices share MIDI channels. Run: python -m unittest akao/tests/test_midi_channels.py"""
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from midi_channels import CONTROLLER_DEFAULTS, assign_channels  # noqa: E402


def note(start, end, instrument, percussion=False):
    return {'type': 'note', 'time': start, 'duration': end - start, 'instrument': instrument, 'percussion': percussion}


def voice(number, *spans):
    return {'events': [{'type': 'program_change', 'time': 0, 'patch': number},
                       {'type': 'controller', 'time': 0, 'controller': 10, 'value': number},
                       *(note(*span, f'{number:02X}') for span in spans)]}


def play(tracks, ports):
    """Settings of the channel at the start of each note, in a player that keeps ports apart or ignores them."""
    # Within a tick, settings come before notes, as in the files MIDIUtil writes
    events = sorted(((e['time'], n, e['type'] == 'note', i) for n, t in enumerate(tracks) for i, e in enumerate(t['events'])))
    channels, heard = {}, []
    for time, n, _, i in events:
        event = tracks[n]['events'][i]
        channel = channels.setdefault((ports and tracks[n]['port'], tracks[n]['channel']), {})
        if event['type'] == 'note':
            heard.append((n, time, channel.get('program'), channel.get(10, CONTROLLER_DEFAULTS[10])))
        else:
            channel[event.get('controller', 'program')] = event.get('value', event.get('patch'))
    return heard


class MidiChannelsTest(unittest.TestCase):
    def test_up_to_15_voices_are_left_alone(self):
        tracks = [voice(n, (0, 96)) for n in range(15)]
        before = [list(t['events']) for t in tracks]
        assign_channels(tracks)
        self.assertEqual([t['channel'] for t in tracks], [n for n in range(16) if n != 9])
        self.assertEqual([t['events'] for t in tracks], before)
        self.assertEqual({t['port'] for t in tracks}, {0})

    def test_drum_voices_share_the_drum_channel(self):
        tracks = [voice(n, (0, 96)) for n in range(15)] + [{'events': [note(0, 96, '19', True)]}] * 2
        assign_channels(tracks)
        self.assertEqual({(t['port'], t['channel']) for t in tracks[15:]}, {(0, 9)})

    def test_voices_that_take_turns_share_without_another_port(self):
        tracks = [voice(n, (0, 960)) for n in range(14)] + [voice(14, (0, 48), (192, 240)), voice(15, (96, 144))]
        assign_channels(tracks)
        self.assertEqual(tracks[14]['channel'], tracks[15]['channel'])
        self.assertEqual({t['port'] for t in tracks}, {0})
        self.assertEqual([h[2:] for h in play(tracks, False) if h[0] >= 14], [(14, 14), (15, 15), (14, 14)])

    def test_voices_that_sound_together_get_another_port(self):
        tracks = [voice(n, (0, 96)) for n in range(16)]
        assign_channels(tracks)
        self.assertEqual(len({(t['port'], t['channel']) for t in tracks}), 16)

    def test_silent_voice_leaves_the_channel_alone(self):
        tracks = [voice(n, (0, 960)) for n in range(14)] + [voice(14, (0, 96), (480, 576)), voice(15, (192, 384))]
        tracks[14]['events'].insert(3, {'type': 'controller', 'time': 240, 'controller': 10, 'value': 99})
        assign_channels(tracks)
        self.assertEqual([(e['time'], e['value']) for e in tracks[14]['events'] if e.get('controller') == 10],
                         [(0, 14), (480, 99)])

    def test_every_note_has_its_own_settings(self):
        rng = random.Random(1)
        for _ in range(100):
            tracks = []
            for number in range(rng.randrange(16, 33)):
                time, events = 0, [{'type': 'program_change', 'time': 0, 'patch': number}]
                while time < 2000:
                    if rng.random() < 0.3:
                        events.append({'type': 'controller', 'time': time, 'controller': 10, 'value': rng.randrange(128)})
                    if rng.random() < 0.4 or len(events) == 1:
                        events.append(note(time, time + 48, f'{number:02X}'))
                    time += rng.choice((48, 96, 192))
                tracks.append({'events': events})
            expected, notes = {}, 0
            for n, track in enumerate(tracks):
                pan = 64
                for event in track['events']:
                    pan = event.get('value', pan)
                    if event['type'] == 'note':
                        expected[n, event['time']] = (n, pan)
                        notes += 1
            assign_channels(tracks)
            for ports in (True, False):
                heard = play(tracks, ports)
                self.assertEqual(len(heard), notes)
                for n, time, *settings in heard:
                    self.assertEqual(tuple(settings), expected[n, time])


if __name__ == '__main__':
    unittest.main()
