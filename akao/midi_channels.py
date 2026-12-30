"""
MIDI channels and ports for songs with more voices than there are channels.

Many programs ignore the port event (Cakewalk Sonar, FluidSynth), so voices share channels in the way
that disturbs least, and only voices that sound at the same time as another one on their channel get
another port.
"""

from typing import Dict, List, Tuple

DRUM_CHANNEL = 9
MELODIC_CHANNELS = [c for c in range(16) if c != DRUM_CHANNEL]
BENT = 4  # Notes lose their pitch bends where they sound together with others of the channel, so sharing costs more
CONTROLLER_DEFAULTS = {7: 100, 10: 64, 11: 127}  # The others start at 0

Span = Tuple[int, int]  # start, end


def assign_channels(tracks: List[Dict]) -> None:
    """Set 'drums_only', 'port' and 'channel' of each track.

    Tracks that only play drums share the drum channel of port 0. The others get a channel of their own,
    or share one if there are more than 15. Drum notes among theirs go to their port's drum channel.
    """
    melodic = []
    for track in tracks:
        track['drums_only'] = all(e['percussion'] for e in track['events'] if e['type'] == 'note')
        if track['drums_only']:
            track['port'], track['channel'] = 0, DRUM_CHANNEL
        else:
            melodic.append(track)

    spans = [_melodic_spans(track['events']) for track in melodic]
    for channel, group in zip(MELODIC_CHANNELS, _share(melodic, spans)):
        ports: List[List[int]] = []
        for member in group:
            port = next((p for p, others in enumerate(ports)
                         if not any(_overlap(spans[member], spans[o]) for o in others)), len(ports))
            if port == len(ports):
                ports.append([])
            ports[port].append(member)
            melodic[member]['port'], melodic[member]['channel'] = port, channel
        if len(group) > 1:
            _restate_settings([melodic[member] for member in group])


def _melodic_spans(events: List[Dict]) -> List[Span]:
    """When a track sounds, drums aside."""
    spans: List[Span] = []
    for event in events:
        if event['type'] != 'note' or event['percussion'] or event['duration'] <= 0:
            continue
        start, end = event['time'], event['time'] + event['duration']
        if spans and start < spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    return spans


def _overlap(a: List[Span], b: List[Span]) -> int:
    """Ticks in which both sound."""
    i = j = ticks = 0
    while i < len(a) and j < len(b):
        ticks += max(0, min(a[i][1], b[j][1]) - max(a[i][0], b[j][0]))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return ticks


def _share(tracks: List[Dict], spans: List[List[Span]]) -> List[List[int]]:
    """Join tracks into groups, one per channel: always the two groups that sound together least, and
    preferably with the same instruments. A new instrument leaves sounding notes alone, but volume and pan don't."""
    groups = [[track] for track in range(len(spans))]
    if len(groups) <= len(MELODIC_CHANNELS):
        return groups
    instruments = [{e['instrument'] for e in track['events'] if e['type'] == 'note' and not e['percussion']} for track in tracks]
    bent = [any(e.get('bends') for e in track['events']) for track in tracks]
    costs = {(a, b): (_overlap(spans[a], spans[b]) * (BENT if bent[a] or bent[b] else 1), int(instruments[a] != instruments[b]))
             for b in range(len(spans)) for a in range(b)}

    def cost(pair: Tuple[int, int]) -> Tuple[int, ...]:
        single = [costs[min(a, b), max(a, b)] for a in groups[pair[0]] for b in groups[pair[1]]]
        return tuple(map(sum, zip(*single)))

    while len(groups) > len(MELODIC_CHANNELS):
        first, second = min(((a, b) for b in range(len(groups)) for a in range(b)), key=cost)
        groups[first] = sorted(groups[first] + groups.pop(second))
    return groups


def _restate_settings(tracks: List[Dict]) -> None:
    """Give each note on a shared channel its own instrument, volume and pan.

    A track sets them again when another one has changed them. While another track plays, changes
    of a silent one wait for its next note.
    """
    timeline = sorted(((event['time'], number, index) for number, track in enumerate(tracks)
                       for index, event in enumerate(track['events'])))
    written: List[List[Dict]] = [[] for _ in tracks]
    wanted: List[Dict] = [{} for _ in tracks]  # Settings of each track: controller, or 'program' -> value
    on_port: Dict[int, Dict] = {track['port']: {} for track in tracks}
    on_channel: Dict = {}  # For programs that ignore ports
    ends = [0] * len(tracks)
    latest = min(range(len(tracks)), key=lambda n: _melodic_spans(tracks[n]['events'])[0][0])

    def write(number: int, time: int, setting) -> None:
        value = wanted[number].get(setting, CONTROLLER_DEFAULTS.get(setting, 0))
        on_port[tracks[number]['port']][setting] = on_channel[setting] = value
        written[number].append({'type': 'program_change', 'time': time, 'patch': value} if setting == 'program' else
                               {'type': 'controller', 'time': time, 'controller': setting, 'value': value})

    for time, number, index in timeline:
        event = tracks[number]['events'][index]
        if event['type'] in ('program_change', 'controller'):
            setting = event.get('controller', 'program')
            wanted[number][setting] = event.get('value', event.get('patch'))
            if number == latest or time < ends[number]:
                write(number, time, setting)
            continue
        if event['type'] == 'note' and not event['percussion'] and event['duration'] > 0:
            port = on_port[tracks[number]['port']]
            for setting in sorted({*wanted[number], *on_channel}, key=str):
                value = wanted[number].get(setting, CONTROLLER_DEFAULTS.get(setting, 0))
                if not port.get(setting) == on_channel.get(setting) == value:
                    write(number, time, setting)
            latest = number
            ends[number] = max(ends[number], time + event['duration'])
        written[number].append(event)
    for track, events in zip(tracks, written):
        track['events'] = events
