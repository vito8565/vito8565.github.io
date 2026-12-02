"""Оригинальный ретро-вальс, сочиняется кодом (каждый день новая мелодия по seed).
make_waltz(path, seconds=15, seed=0, mood='minor')
"""
import wave
import numpy as np
from scipy.signal import lfilter, fftconvolve

SR = 44100


def midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def accordion(freq, dur, vel=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for det in (-0.0035, 0.0, 0.0035):          # «мюзет»: три язычка с расстройкой
        f = freq * (1 + det)
        vib = 1 + 0.003 * np.sin(2 * np.pi * 5.2 * t)
        ph = 2 * np.pi * f * np.cumsum(vib) / SR
        for h, a in ((1, 1), (2, .55), (3, .38), (4, .22), (5, .16), (6, .09), (7, .06)):
            out += a * np.sin(h * ph)
    att, rel = int(0.035 * SR), int(0.09 * SR)
    env = np.ones(n)
    env[:att] = np.linspace(0, 1, att)
    env[-rel:] = np.linspace(1, 0, rel)
    env *= 0.9 + 0.1 * np.sin(2 * np.pi * 0.7 * t)  # «мехи»
    return out * env * vel / 6


def pluck(freq, dur, vel=1.0, bright=0.5, rng=None):
    """Karplus–Strong: гитара/контрабас."""
    rng = rng or np.random.default_rng(0)
    n = int(dur * SR)
    period = max(2, int(SR / freq))
    buf = rng.uniform(-1, 1, period)
    buf = lfilter([bright], [1, bright - 1], buf)
    out = np.empty(n)
    for i in range(n):
        v = buf[i % period]
        out[i] = v
        buf[i % period] = 0.996 * 0.5 * (v + buf[(i + 1) % period])
    return out * vel


def add(track, sig, start):
    i = int(start * SR)
    j = min(len(track), i + len(sig))
    if i < len(track):
        track[i:j] += sig[:j - i]


def reverb(x, rt=1.1, mix=0.22, seed=5):
    rng = np.random.default_rng(seed)
    n = int(rt * SR)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / SR * 6.9 / rt)
    ir = lfilter([0.3], [1, -0.7], ir)
    ir /= np.abs(ir).sum() ** 0.5 * 8
    wet = fftconvolve(x, ir)[:len(x)]
    return x * (1 - mix) + wet * mix


def vinyl(n, rng):
    hiss = lfilter([0.05], [1, -0.95], rng.standard_normal(n)) * 0.02
    clicks = np.zeros(n)
    for _ in range(int(n / SR * 9)):
        i = rng.integers(0, n - 50)
        clicks[i:i + 30] += rng.uniform(0.05, 0.2) * np.exp(-np.arange(30) / 4) * rng.choice([-1, 1])
    return hiss + clicks


# прогрессии (ступени от тоники в полутонах, тип аккорда)
PROG_MINOR = [(0, "m"), (5, "m"), (7, "7"), (0, "m"), (8, "M"), (5, "m"), (7, "7"), (0, "m"),
              (3, "M"), (8, "M"), (5, "m"), (7, "7"), (0, "m")]
PROG_MAJOR = [(0, "M"), (5, "M"), (7, "7"), (0, "M"), (9, "m"), (2, "m"), (7, "7"), (0, "M"),
              (4, "m"), (9, "m"), (2, "m"), (7, "7"), (0, "M")]
CHORD = {"m": [0, 3, 7], "M": [0, 4, 7], "7": [0, 4, 7, 10]}


def make_waltz(path, seconds=15, seed=0, mood="minor", bpm=116, tonic=57):
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    bar = beat * 3
    n = int(seconds * SR)
    mel = np.zeros(n)
    acc = np.zeros(n)
    prog = PROG_MINOR if mood == "minor" else PROG_MAJOR
    scale = [0, 2, 3, 5, 7, 8, 11] if mood == "minor" else [0, 2, 4, 5, 7, 9, 11]
    rhythms = [[1.5, 0.5, 1], [1, 1, 1], [2, 1], [1, 0.5, 0.5, 1], [3]]
    nbars = int(seconds / bar)
    prev = tonic + 12 + 7
    for b in range(nbars):
        root, typ = prog[b % len(prog)]
        t0 = b * bar
        chord = [tonic + root + c for c in CHORD[typ]]
        # аккомпанемент: бас на 1, аккорд на 2 и 3
        bass = chord[0] - 12 if b % 2 == 0 else chord[2] - 24
        add(acc, pluck(midi(bass), bar, 0.9, 0.35, rng), t0)
        for k in (1, 2):
            for i, c in enumerate(chord[:3]):
                add(acc, pluck(midi(c), beat * 0.9, 0.28, 0.6, rng), t0 + k * beat + i * 0.012)
        # мелодия
        last = b == nbars - 1 or (b % 4 == 3)
        rh = [3] if b == nbars - 1 else rhythms[rng.integers(0, len(rhythms) - (0 if last else 1))]
        tpos = t0
        for i, r in enumerate(rh):
            pcs = [(tonic + root + c) % 12 for c in CHORD[typ]] if i == 0 else [(tonic + s) % 12 for s in scale]
            cands = [m for m in range(tonic + 7, tonic + 31) if m % 12 in pcs]
            cands.sort(key=lambda m: abs(m - prev) + rng.uniform(0, 3))
            note = cands[0] if b == nbars - 1 else cands[rng.integers(0, min(3, len(cands)))]
            if b == nbars - 1:
                note = min([m for m in range(tonic + 12, tonic + 25) if m % 12 == tonic % 12], key=lambda m: abs(m - prev))
            add(mel, accordion(midi(note), r * beat * 0.97, 0.9 if i == 0 else 0.75), tpos)
            prev = note
            tpos += r * beat
    mix = mel * 0.55 + acc * 0.45
    mix = reverb(mix)
    mix += vinyl(n, rng)
    # лёгкая «старая запись»: срез низа и верха
    mix = lfilter([1, -1], [1, -0.995], mix)
    mix = lfilter([0.35], [1, -0.65], mix)
    fade_in, fade_out = int(0.3 * SR), int(1.8 * SR)
    mix[:fade_in] *= np.linspace(0, 1, fade_in)
    mix[-fade_out:] *= np.linspace(1, 0, fade_out)
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.75
    st = np.stack([mix, np.roll(mix, int(0.008 * SR)) * 0.96], 1)
    pcm = (st * 32767).astype("<i2")
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return path


def story_video(image_path, audio_path, out_path, ffmpeg="ffmpeg", seconds=15):
    import subprocess
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-loop", "1", "-framerate", "30", "-i", image_path,
                    "-i", audio_path, "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", "-x264-params", "rc-lookahead=0:sync-lookahead=0",
                    "-tune", "stillimage", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out_path], check=True)
    return out_path
