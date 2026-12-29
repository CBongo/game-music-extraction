#!/usr/bin/env python3
"""Test whether audio models can name a game's samples (gme-0r4.8).

Every sample is played as the sound chip does (its waveform, loop and envelope) at up to three pitches the songs use.
A model turns each note into a vector, and the nearest notes with a known instrument give the names. They are the named
samples of the other games, so each game is new to the model, notes of a General MIDI SoundFont, or both.

Usage, with a Python that has numpy, scipy, torch, transformers, soundfile and what akao/ needs:
  python tools/instrument_models.py snes GAME ROM TRACES SPCS DIR     # see snes_octaves.py; GAME: ct, ff2, ff3, ff5, sd3, som
  python tools/instrument_models.py psx CONFIG IMAGE LABELS DIR       # LABELS: from psx_instrument_page.py
  python tools/instrument_models.py gm DIR                            # GME_FLUIDSYNTH, GME_SOUNDFONT
  python tools/instrument_models.py embed MODEL DIR                   # a Hugging Face name, or "features" or "spectrum"
  python tools/instrument_models.py score DIR [--list MODEL]
  python tools/instrument_models.py page PAGE DIR                     # add suggestions to a page of *_instrument_page.py
  python tools/instrument_models.py page PAGE DIR --labels LABELS --without GAME   # how good would they have been?
  DIR holds game audio, so keep it out of the repository.
"""
import argparse
import base64
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import contextlib
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

import numpy as np
from scipy.signal import resample_poly
import soundfile
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tools"), str(REPO / "akao")]

MODEL = "laion/clap-htsat-unfused"  # The best of those tested
SHOWN = 5  # Suggestions for each sample
RATE = 44100
HOLD, TAIL = 1.5, 0.5  # Seconds
GM_KEYS = range(28, 101, 8)
NEAR = 8  # Semitones between a sample's note and the SoundFont's notes it is compared with
DRUM_KINDS = {key: kind for kind, keys in enumerate((
    (35, 36), (37, 38, 39, 40), (42, 44, 46), (41, 43, 45, 47, 48, 50), (49, 51, 52, 53, 55, 57, 59),
    (60, 61, 62, 63, 64, 65, 66), (54, 69, 70, 82), (75, 76, 77), (56, 67, 68, 80, 81)), 1) for key in keys}
# Steps of the SNES envelope clock (32 kHz) between two changes, for each of its 32 rates
SNES_PERIODS = [0, 2048, 1536, 1280, 1024, 768, 640, 512, 384, 320, 256, 192, 160, 128, 96, 80, 64, 48, 40, 32, 24, 20, 16,
                12, 10, 8, 6, 5, 4, 3, 2, 1]


def snes_envelope(registers: tuple, size: int, hold: int) -> np.ndarray:
    """The envelope at 32 kHz, from the ADSR registers. With GAIN instead, the driver sets the level, so it is flat."""
    first, second, _ = registers
    out = np.empty(size)
    level, phase = 0, "attack" if first & 0x80 else "flat"
    count = 0
    for i in range(size):
        if i >= hold:
            level = max(0, level - 8)
        elif phase == "flat":
            level = 0x7FF
        else:
            rate = {"attack": (first & 15) * 2 + 1, "decay": (first >> 4 & 7) * 2 + 16, "sustain": second & 31}[phase]
            count += 1
            if SNES_PERIODS[rate] and count >= SNES_PERIODS[rate]:
                count = 0
                level += (1024 if rate == 31 else 32) if phase == "attack" else -(((level - 1) >> 8) + 1)
                level = max(0, min(0x7FF, level))
                if phase == "attack" and level >= 0x7E0:
                    phase = "decay"
                if phase == "decay" and level >> 8 <= second >> 5:
                    phase = "sustain"
        out[i] = level / 0x7FF
    return out


def psx_envelope(low: int, high: int, size: int, hold: int) -> np.ndarray:
    """The envelope at 44.1 kHz, from the two ADSR registers."""
    out = np.empty(size)
    level, phase, wait = 0, "attack", 0
    sustain = ((low & 15) + 1) * 0x800
    for i in range(size):
        if i == hold:
            phase, wait = "release", 0
        if wait <= 0:
            if phase == "attack":
                exponential, down, shift, step = low >> 15, False, low >> 10 & 31, 7 - (low >> 8 & 3)
            elif phase == "decay":
                exponential, down, shift, step = 1, True, low >> 4 & 15, -8
            elif phase == "sustain":
                exponential, down, shift = high >> 15, bool(high >> 14 & 1), high >> 8 & 31
                step = -8 + (high >> 6 & 3) if down else 7 - (high >> 6 & 3)
            else:
                exponential, down, shift, step = high >> 5 & 1, True, high & 31, -8
            wait = 1 << max(0, shift - 11)
            change = step << max(0, 11 - shift)
            if exponential and not down and level > 0x6000:
                wait *= 4
            if exponential and down:
                change = change * level >> 15
            level = max(0, min(0x7FFF, level + change))
            if phase == "attack" and level >= 0x7FFF:
                phase = "decay"
            if phase == "decay" and level <= sustain:
                phase = "sustain"
        wait -= 1
        out[i] = level / 0x7FFF
    return out


def play(pcm: np.ndarray, loop: int | None, step: float, envelope: np.ndarray, rate: int) -> np.ndarray:
    """One note, step samples of pcm per output sample, at RATE and with the same loudness for all."""
    at = np.arange(len(envelope)) * step
    if loop is None:
        inside = at < len(pcm) - 1
        at = np.where(inside, at, 0)
    else:
        inside = np.ones(len(at), bool)
        at = np.where(at < len(pcm), at, loop + (at - loop) % (len(pcm) - loop))
    index = at.astype(int)
    after = np.append(pcm, pcm[loop or 0])[index + 1]
    sound = (pcm[index] + (after - pcm[index]) * (at - index)) * envelope * inside
    if rate != RATE:
        divide = math.gcd(rate, RATE)
        sound = resample_poly(sound, RATE // divide, rate // divide)
    return sound * 0.5 / (np.abs(sound).max() or 1)


def three(notes: Counter) -> list:
    """A low, a middle and a high one of the notes played."""
    ordered = sorted(notes.elements())
    return sorted({ordered[len(ordered) * i // 10] for i in (1, 5, 9)}) if ordered else []


def save(folder: Path, source: str, instruments: list) -> None:
    """Write the notes of all instruments: (name, gm or None, notes played, [(key, sound), ...])."""
    (folder / source).mkdir(parents=True, exist_ok=True)
    rows = []
    for name, gm, count, sounds in instruments:
        files = []
        for key, sound in sounds:
            files.append([round(key, 2), f"{source}/{name}_{round(key)}.wav"])
            soundfile.write(folder / files[-1][1], sound, RATE)
        rows.append({"source": source, "name": name, "gm": gm, "count": count, "notes": files})
    (folder / f"{source}.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    named = sum(row["gm"] is not None for row in rows)
    print(f"{source}: {len(rows)} instruments, {named} with a name, {sum(row['gm'] is not None and row['gm'] < 0 for row in rows)} of them drums")


def scan_snes(game: str, config: str, rom: Path, traces: Path, spcs: Path, song: int) -> tuple[dict, dict]:
    """For one song: (program or -drum key, sample) -> notes as (written note, pitch register, envelope), and the samples."""
    from ff6_driver_check import compare, extracted
    from instrument_analysis.snes_sequence import read_trace
    from snes_driver_check import GAMES
    from snes_octaves import decode_brr
    trace, spc = traces / f"{song:02x}" / "trace.txt", spcs / f"{game}_{song:03x}.spc"
    if not trace.is_file() or not spc.is_file():
        return {}, {}
    with contextlib.redirect_stdout(io.StringIO()):
        ours = extracted(rom, song, config)
    if ours is None:
        return {}, {}
    text = trace.read_text(encoding="ascii")
    notes = (read_trace(text) if game == "ff3" else
             read_trace(text, GAMES[game]["note"]["pc"], ours["load_address"], GAMES[game].get("fade_gain")))["notes"]
    played = defaultdict(list)
    for note in notes:
        played[note["voice"]].append((note["on"], note["command_offset"], note))
    _, pairs = compare(played, {v: [(n["time"], n["offset"], n) for n in items] for v, items in ours["notes"].items()})
    memory = spc.read_bytes()
    memory, directory = memory[0x100:0x10100], memory[0x10100 + 0x5D] * 256
    used, samples = defaultdict(Counter), {}
    for _, (_, _, note), (_, _, event) in pairs:
        if not note["pitch"]:
            continue
        entry = directory + note["srcn"] * 4
        start, loop = (int.from_bytes(memory[entry + i:entry + i + 2], "little") for i in (0, 2))
        pcm, repeat = decode_brr(memory, start, loop) if start not in samples else samples[start]
        samples[start] = pcm, repeat
        pitch = note["pitch"][0 if note["key_on"] or len(note["pitch"]) < 2 else 1][1]
        name = hashlib.md5(np.array(pcm, "f").tobytes()).hexdigest()
        used[-event["note"] if event["percussion"] else event["program"], name][event["note"], pitch, note["envelope"]] += 1
    return used, {hashlib.md5(np.array(p, "f").tobytes()).hexdigest(): (p, r) for p, r in samples.values()}


def build_snes(args: argparse.Namespace) -> None:
    config = yaml.safe_load((REPO / "akao" / f"{args.game}.yaml").read_text(encoding="utf-8"))
    names = {i: patch.get("gm_patch") for i, patch in config["patch_map"].items()}
    low = {64 + i: patch.get("gm_patch") for i, patch in (config.get("patch_map_low") or {}).items()}
    for i in range(64):
        config["patch_map"].setdefault(i, {"gm_patch": i})
    # Give every instrument its ID as its program, so that the notes say which one plays them
    for base, table in ((0, config["patch_map"]), (64, config.get("patch_map_low") or {})):
        for i, patch in table.items():
            if (patch.get("gm_patch") or 0) >= 0:
                patch["gm_patch"] = base + i
    total, samples = defaultdict(Counter), {}
    with tempfile.TemporaryDirectory() as folder, ProcessPoolExecutor(args.jobs) as pool:
        (Path(folder) / f"{args.game}.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
        jobs = [pool.submit(scan_snes, args.game, str(Path(folder) / args.game), args.rom.resolve(), args.traces, args.spcs, song["id"])
                for song in config["songs"]]
        for job in jobs:
            used, found = job.result()
            samples.update(found)
            for key, notes in used.items():
                total[key].update(notes)
    # One entry for each sample, under the name that plays it most
    best = {}
    for (program, sample), notes in total.items():
        if sample not in best or notes.total() > best[sample][1].total():
            best[sample] = program, notes
    instruments = []
    size, hold = round(32000 * (HOLD + TAIL)), round(32000 * HOLD)
    for sample, (program, notes) in best.items():
        pcm, loop = samples[sample]
        pcm, sounds, pitches = np.array(pcm), [], defaultdict(Counter)
        for (written, pitch, envelope), count in notes.items():
            pitches[pitch][written, envelope] += count
        for pitch in three(Counter({p: c.total() for p, c in pitches.items() if p})):
            (written, envelope), _ = pitches[pitch].most_common(1)[0]
            sounds.append((written, play(pcm, loop, pitch / 4096, snes_envelope(envelope, size, hold), 32000)))
        if sounds and len(pcm) > 32:
            gm = program if program < 0 else {**names, **low}.get(program)
            instruments.append((f"{'d' if program < 0 else 'i'}{abs(program):02x}_{sample[:6]}", gm, notes.total(), sounds))
    save(args.dir, args.game, instruments)


def build_psx(args: argparse.Namespace) -> None:
    from extractor import SequenceExtractor
    from label_instruments import decode_adpcm, find_sample, play_songs, read_sample_blocks, read_sample_sets
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    labels = {key: value if isinstance(value, int) else value["gm"] for key, value in labels.items()}
    with contextlib.redirect_stdout(io.StringIO()):
        extractor = SequenceExtractor(args.config, str(args.image))
        songs = play_songs([extractor])
    sets, registers = read_sample_sets(args.image), {}
    for number, (first, count, data) in read_sample_blocks(args.image).items():
        for i in range(count):
            if first + i in sets[number]:
                registers.setdefault(sets[number][first + i]["hash"], struct.unpack_from("<HH", data, 0x40 + 16 * i + 12))
    # An instrument is the group of samples that one patch plays; its most used sample stands for it
    groups = defaultdict(Counter)
    for _, header, used in songs:
        for (drum, _), notes in used.items():
            found = {number: find_sample(sets, header["sample_set"], number) for number, _ in notes}
            key = drum, tuple(sorted({s["hash"] for s in found.values() if s}))
            for (number, note), count in notes.items():
                if found[number]:
                    if drum:
                        note = header["drum_pitches"].get(note, note)
                    groups[key][found[number]["hash"], note] += count
    by_hash = {sample["hash"]: sample for samples in sets.values() for sample in samples.values()}
    best = {}
    for (drum, _), notes in groups.items():
        top = Counter()
        for (name, _), count in notes.items():
            top[name] += count
        if top:
            name = top.most_common(1)[0][0]
            if name not in best or top[name] > best[name][1].total():
                best[name] = drum, Counter({note: count for (n, note), count in notes.items() if n == name})
    instruments = []
    size, hold = round(RATE * (HOLD + TAIL)), round(RATE * HOLD)
    for name, (drum, notes) in best.items():
        sample = by_hash[name]
        if name not in labels and not args.all:
            continue
        pcm = np.array(decode_adpcm(sample["data"]))
        loop = sample["loop"] // 16 * 28 if sample["data"][-15] & 2 and 0 <= sample["loop"] < len(sample["data"]) else None
        if len(pcm) < 100 or not np.abs(pcm).max():
            continue
        envelope = psx_envelope(*registers[name], size, hold)
        sounds = [(key, play(pcm, loop, sample["tune"] * 2 ** ((key - sample["unity"]) / 12), envelope, RATE)) for key in three(notes)]
        instruments.append((f"{'d' if drum else 'i'}_{name[:8]}", labels.get(name), notes.total(), sounds))
    save(args.dir, Path(args.config).stem, instruments)


def build_gm(args: argparse.Namespace) -> None:
    """Play all programs and drums of the SoundFont, in one file."""
    notes = [(0, program, key) for program in range(128) for key in GM_KEYS] + [(9, 0, key) for key in range(35, 82)]
    gap = HOLD + TAIL + 1.0
    ticks = 480  # Per beat of half a second
    track = bytearray()

    def delta(value: int) -> bytes:
        out = [value & 127]
        while value := value >> 7:
            out.insert(0, value & 127 | 128)
        return bytes(out)

    for channel, program, key in notes:
        track += b"\0" + bytes([0xC0 | channel, program]) + b"\0" + bytes([0x90 | channel, key, 100])
        track += delta(round(HOLD * 2 * ticks)) + bytes([0x80 | channel, key, 0]) + delta(round((gap - HOLD) * 2 * ticks)) + b"\xff\1\0"
    track += b"\0\xff\x2f\0"
    with tempfile.TemporaryDirectory() as folder:
        midi, wav = Path(folder) / "all.mid", Path(folder) / "all.wav"
        midi.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 0, 1, ticks) + b"MTrk" + struct.pack(">I", len(track)) + track)
        subprocess.run([os.environ["GME_FLUIDSYNTH"], "-ni", "-q", "-R", "0", "-C", "0", "-r", str(RATE), "-F", str(wav),
                        os.environ["GME_SOUNDFONT"], str(midi)], check=True, capture_output=True)
        sound = soundfile.read(wav)[0].mean(axis=1)
    found = defaultdict(list)
    for i, (channel, program, key) in enumerate(notes):
        start = round(i * gap * RATE)
        part = sound[start:start + round((HOLD + TAIL) * RATE)]
        if np.abs(part).max() > 1e-4:
            found[-key if channel else program].append((key, part * 0.5 / np.abs(part).max()))
    save(args.dir, "gm", [(f"{'d' if gm < 0 else 'i'}{abs(gm):03}", gm, 1, sounds) for gm, sounds in found.items()])


def load(folder: Path) -> list:
    """All instruments, the named and the unnamed ones."""
    return [row for path in sorted(folder.glob("*.json")) for row in json.loads(path.read_text(encoding="utf-8"))]


def features(path: Path) -> np.ndarray:
    """The numbers that the ranker of instrument_analysis compares, weighted so that cosine distance is close to its own."""
    from instrument_analysis.features import extract_features
    from instrument_analysis.ranking import PHASE_WEIGHTS
    out = []
    for name, phase in extract_features(path, note_on_seconds=0, note_off_seconds=HOLD, end_seconds=HOLD + TAIL)["phases"].items():
        for key, weight in (("log_spectral_bands_l2", .55), ("envelope_shape", .20)):
            values = np.array(phase[key])
            out.append(values / (np.linalg.norm(values) or 1) * math.sqrt(weight * PHASE_WEIGHTS[name]))
        out.append(np.array([phase["spectral_centroid_normalized"], phase["spectral_rolloff_normalized"], phase["spectral_flatness"],
                             phase["zero_crossing_rate"]]) * math.sqrt(.25 * PHASE_WEIGHTS[name]))
    return np.concatenate(out)


def spectrum(path: Path) -> np.ndarray:
    """A simple description of the timbre: 40 mel bands in dB, relative to the loudest, in 12 slices of time."""
    sound = soundfile.read(path)[0]
    size = 2048
    window, hop = np.hanning(size), size // 2
    power = np.abs(np.fft.rfft(np.stack([sound[i:i + size] * window for i in range(0, len(sound) - size, hop)]))) ** 2
    mel = np.linspace(0, 2595 * math.log10(1 + 16000 / 700), 42)
    edges = 700 * (10 ** (mel / 2595) - 1) / RATE * size
    bins = np.arange(power.shape[1])
    bands = np.stack([np.clip(np.minimum((bins - a) / (b - a), (c - bins) / (c - b)), 0, None) for a, b, c in zip(edges, edges[1:], edges[2:])])
    level = 10 * np.log10(power @ bands.T + 1e-9)
    level = np.maximum(level - level.max(), -60) + 60
    slices = [0, 1, 2, 3, 5, 8, 13, 20, 30, 45, 64, 72, len(level)]
    return np.concatenate([level[a:b].mean(axis=0) for a, b in zip(slices, slices[1:])])


def run_model(name: str, sounds: list) -> np.ndarray:
    """The vectors of a pretrained model for sounds at RATE."""
    import torch
    import transformers
    kind = transformers.AutoConfig.from_pretrained(name).model_type if "MERT" not in name else "mert"
    # MERT is a HuBERT; loading it as one avoids running the code that comes with the model
    cls = {"clap": transformers.ClapModel, "mert": transformers.HubertModel}.get(kind, transformers.AutoModel)
    model = cls.from_pretrained(name).eval()
    extract = transformers.AutoFeatureExtractor.from_pretrained(name)
    rate, vectors = extract.sampling_rate, []
    divide = math.gcd(rate, RATE)
    with torch.inference_mode():
        for i in range(0, len(sounds), 16):
            batch = [resample_poly(sound, rate // divide, RATE // divide).astype("f") for sound in sounds[i:i + 16]]
            inputs = extract(batch, sampling_rate=rate, return_tensors="pt", padding=True)
            if kind == "clap":
                out = model.get_audio_features(**inputs)
                vectors += list(getattr(out, "pooler_output", out).numpy())
            elif kind == "mert":  # One vector for each layer, side by side
                vectors += list(torch.stack(model(**inputs, output_hidden_states=True).hidden_states[1:], 1).mean(2).flatten(1).numpy())
            else:
                vectors += list(model(**inputs).pooler_output.numpy())
    return np.array(vectors, "f")


def embed(args: argparse.Namespace) -> None:
    paths = [args.dir / file for row in load(args.dir) for _, file in row["notes"]]
    if args.model in ("features", "spectrum"):
        with ProcessPoolExecutor(args.jobs) as pool:
            vectors = np.array(list(pool.map({"features": features, "spectrum": spectrum}[args.model], paths, chunksize=16)), "f")
    else:
        vectors = run_model(args.model, [soundfile.read(path)[0] for path in paths])
    np.save(args.dir / f"{args.model.replace('/', '_')}.npy", vectors)
    print(f"{args.model}: {len(vectors)} notes, {len(vectors[0])} numbers each")


def add_to_page(args: argparse.Namespace) -> None:
    """Add the most alike instruments to each sample of a listening page, folded away so that they don't sway the listener."""
    page = re.sub(r"<details>.*?</details>", "", args.page.read_text(encoding="utf-8"), flags=re.S)
    sections = re.split(r"(?=<section )", page)
    wanted = [i for i, section in enumerate(sections) if section.startswith("<section ") and "base64," in section]
    sounds = []
    for i in wanted:
        sound, rate = soundfile.read(io.BytesIO(base64.b64decode(re.search(r"base64,([^\"]*)", sections[i])[1])))
        divide = math.gcd(rate, RATE)
        sounds.append(resample_poly(sound[:round(rate * (HOLD + TAIL))], RATE // divide, rate // divide))
    rows = load(args.dir)
    known = np.load(args.dir / f"{MODEL.replace('/', '_')}.npy")
    # The page's notes come first; no key means that they are compared with all notes
    asked = [{"source": "page", "name": "", "gm": None, "notes": [[None, ""]]} for _ in wanted]
    alike = compare_all(asked + rows, np.concatenate([run_model(MODEL, sounds), known]))
    usable = np.array([row["gm"] is not None and row["source"] not in args.without for row in asked + rows])
    labels = json.loads(args.labels.read_text(encoding="utf-8")) if args.labels else {}
    options = dict(re.findall(r'<option value="(-?\d+)">([^<]*)', page))
    hits = defaultdict(list)
    for n, i in enumerate(wanted):
        order = [(gm, score) for score, gm, _ in ranking(alike[n], asked + rows, usable) if str(gm) in options][:SHOWN]
        label = next((labels[name] for name in re.search(r'data-sample="([^"]*)', sections[i])[1].split() if name in labels), None)
        gm = label["gm"] if isinstance(label, dict) else label
        if isinstance(gm, int):
            hits["drums" if gm < 0 else "melodic"].append((
                family(order[0][0]) == family(gm), order[0][0] == gm, gm in [g for g, _ in order]))
        buttons = " ".join(f'<button type="button" style="position:static" value="{gm}" title="{score:.2f}" onclick="this.closest'
                           f"('section').querySelector('select').value=this.value\">{options[str(gm)]}</button>" for gm, score in order)
        sections[i] = sections[i].replace("</section>", f"<details><summary>Suggestions</summary><p>{buttons}</p></details></section>", 1)
    for kind, found in hits.items():
        print(f"{kind}: {len(found)} named. Right family first, right name first, right name among {SHOWN}: " + "  ".join(f"{x:.0%}" for x in np.mean(found, 0)))
    if not args.labels:
        args.page.write_text("".join(sections), encoding="utf-8")
        print(f"{args.page}: suggestions for {len(wanted)} samples")


def family(gm: int) -> int:
    """The General MIDI group of 8 programs, or for drums a kind of our own."""
    return gm // 8 if gm >= 0 else -DRUM_KINDS.get(-gm, 99)


def compare_all(rows: list, vectors: np.ndarray) -> np.ndarray:
    """How alike each two instruments are: the mean over the notes of one, of the most alike near note of the other.

    Of the SoundFont, only notes near in pitch count. Vectors are taken relative to the mean of their kind of source,
    because everything that all samples of one console share says nothing about the instrument.
    """
    owner = np.array([i for i, row in enumerate(rows) for _ in row["notes"]])
    key = np.array([k for row in rows for k, _ in row["notes"]], "f")  # None becomes NaN, which is never too far away
    gm = np.array([rows[i]["source"] == "gm" for i in owner])
    vectors = vectors.astype("d")
    for group in (gm, ~gm):
        vectors[group] = (vectors[group] - vectors[group].mean(0)) / (vectors[group].std(0) + 1e-6)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    alike = vectors @ vectors.T
    drum = np.array([(rows[i]["gm"] or 0) < 0 for i in owner])
    alike[(np.abs(key[:, None] - key[None]) > NEAR) & (gm[:, None] | gm[None]) & ~drum[:, None]] = -1
    starts = np.flatnonzero(np.r_[True, np.diff(owner) > 0])
    best = np.maximum.reduceat(alike, starts, axis=1)  # Note by instrument
    return np.add.reduceat(best, starts, axis=0) / np.diff(np.r_[starts, len(owner)])[:, None]


def ranking(scores: np.ndarray, rows: list, allowed: np.ndarray) -> list:
    """Names in order of their most alike instrument: [(score, gm, index), ...]."""
    seen, out = set(), []
    for i in np.argsort(-scores):
        if allowed[i] and rows[i]["gm"] not in seen:
            seen.add(rows[i]["gm"])
            out.append((float(scores[i]), rows[i]["gm"], int(i)))
    return out


def score(args: argparse.Namespace) -> None:
    rows = load(args.dir)
    source = np.array([row["source"] for row in rows])
    named = np.array([row["gm"] is not None for row in rows])
    drum = np.array([(row["gm"] or 0) < 0 for row in rows])
    models = {path.stem: np.load(path) for path in sorted(args.dir.glob("*.npy"))}
    alike = {}
    for name, vectors in models.items():
        if "MERT" in name:  # Its layers, one by one
            for layer in (2, 5, 8, 11):
                size = vectors.shape[1] // 12
                alike[f"{name} layer {layer + 1}"] = compare_all(rows, vectors[:, layer * size:(layer + 1) * size])
        else:
            alike[name] = compare_all(rows, vectors)
    if args.list:
        return suggest(args, rows, alike[args.list], source, named, drum)
    alike["all, averaged"] = np.mean([(a - a[a > -1].mean()) / a[a > -1].std() for n, a in alike.items() if "MERT" not in n or "layer 6" in n], 0)
    for what, wanted in (("melodic", ~drum), ("drums", drum)):
        tested = np.flatnonzero(named & wanted & (source != "gm"))
        print(f"\n{what}: {len(tested)} named samples. Share with the right family first / among 3, the right name first / among 5")
        for refs, allowed in (("SoundFont", source == "gm"), ("other games", source != "gm"), ("both", source != "")):
            usable = allowed & named & wanted
            common = Counter(family(rows[i]["gm"]) for i in tested).most_common(1)[0][1] / len(tested)
            print(f"  against {refs} (always the most common family: {common:.0%})")
            for name, scores in alike.items():
                hits = []
                for i in tested:
                    order = ranking(scores[i], rows, usable & (source != source[i]))
                    gms = [gm for _, gm, _ in order]
                    families = list(dict.fromkeys(map(family, gms)))
                    truth = rows[i]["gm"]
                    hits.append((families[0] == family(truth), family(truth) in families[:3], gms[0] == truth, truth in gms[:5]))
                print("    " + "  ".join(f"{x:4.0%}" for x in np.mean(hits, 0)) + f"  {name}")


def suggest(args: argparse.Namespace, rows: list, scores: np.ndarray, source: np.ndarray, named: np.ndarray, drum: np.ndarray) -> None:
    for i in np.flatnonzero(source != "gm"):
        order = ranking(scores[i], rows, named & (drum == drum[i]) & (source != source[i]))[:5]
        print(rows[i]["source"], rows[i]["name"], rows[i]["gm"], "|", " ".join(f"{gm}:{s:.2f}" for s, gm, _ in order))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jobs", type=int, default=6)
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("snes")
    command.add_argument("game")
    for name in ("rom", "traces", "spcs", "dir"):
        command.add_argument(name, type=Path)
    command.set_defaults(run=build_snes)
    command = commands.add_parser("psx")
    command.add_argument("config")
    for name in ("image", "labels", "dir"):
        command.add_argument(name, type=Path)
    command.add_argument("--all", action="store_true", help="also the instruments without a name")
    command.set_defaults(run=build_psx)
    command = commands.add_parser("gm")
    command.add_argument("dir", type=Path)
    command.set_defaults(run=build_gm)
    command = commands.add_parser("embed")
    command.add_argument("model")
    command.add_argument("dir", type=Path)
    command.set_defaults(run=embed)
    command = commands.add_parser("page")
    command.add_argument("page", type=Path)
    command.add_argument("dir", type=Path)
    command.add_argument("--labels", type=Path, help="compare with the names a listener chose, and leave the page as it is")
    command.add_argument("--without", nargs="*", default=[], metavar="GAME", help="ignore the names of these games")
    command.set_defaults(run=add_to_page)
    command = commands.add_parser("score")
    command.add_argument("dir", type=Path)
    command.add_argument("--list", metavar="MODEL", help="show what a model suggests for each sample")
    command.set_defaults(run=score)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
