import struct
import sys
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import bot

wav = Path(__file__).with_name("beat.wav")
rate = 48000
seconds = 20
beat = 60 / 128
times = np.arange(rate * seconds) / rate
out = np.zeros_like(times)

kicks = [start for start in np.arange(0, seconds, beat) if not 8 <= start < 12]
for start in kicks:
    hit = (times >= start) & (times < start + 0.3)
    since = times[hit] - start
    out[hit] += 0.9 * np.sin(2 * np.pi * (45 * since + 75 / 30 * (1 - np.exp(-30 * since)))) * np.exp(-since * 12)

rng = np.random.default_rng(1)
for start in np.arange(beat / 2, seconds, beat):
    hit = (times >= start) & (times < start + 0.05)
    since = times[hit] - start
    out[hit] += 0.15 * np.diff(rng.standard_normal(len(since)), prepend=0) * np.exp(-since * 80)

out += 0.12 * np.sign(np.sin(2 * np.pi * 55 * times)) * (np.sin(2 * np.pi * times / beat) > 0)
out += 0.05 * (np.sin(2 * np.pi * 220 * times) + np.sin(2 * np.pi * 277 * times) + np.sin(2 * np.pi * 330 * times))
pcm = (np.clip(out, -1, 1) * 30000).astype(np.int16)

with wave.open(str(wav), "wb") as file:
    file.setnchannels(2)
    file.setsampwidth(2)
    file.setframerate(rate)
    file.writeframes(np.repeat(pcm, 2).tobytes())

bot.frames = deque()
track = bot.Track(str(wav))
begin = time.time()
played = 0
while track.read():
    played += 1
    time.sleep(max(0, begin + played * 0.02 - time.time()))

rows = [struct.unpack("<d40sB", frame) for _, frame in bot.frames]
found = [row[0] - rows[0][0] for row in rows if row[2]]
missed = [round(kick, 2) for kick in kicks if not any(abs(hit - kick) < 0.06 for hit in found)]
extra = [round(hit, 2) for hit in found if not any(abs(hit - kick) < 0.06 for kick in kicks)]
steps = np.diff([row[0] for row in rows])

print(f"{len(rows)} frames in {time.time() - begin:.1f} s, stamps {steps.min():.3f} to {steps.max():.3f} s apart")
print(f"kicks {len(found)} of {len(kicks)}, missed {missed}, extra {extra}")
print(f"bar height mean {np.mean([list(row[1]) for row in rows]) / 255:.2f}")
