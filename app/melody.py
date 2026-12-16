"""Test melody: 'Ode to Joy' (Beethoven, composed 1824, public domain).

Synthesised here from scratch (no recording, so no recording rights are involved)
and encoded to MP3 with lame.
"""
import math
import struct
import subprocess

RATE = 44100
# (semitones from C4, beats) – Ode to Joy, first phrase, in C major
NOTES = [(4,1),(4,1),(5,1),(7,1),(7,1),(5,1),(4,1),(2,1),(0,1),(0,1),(2,1),(4,1),(4,1.5),(2,.5),(2,2),
         (4,1),(4,1),(5,1),(7,1),(7,1),(5,1),(4,1),(2,1),(0,1),(0,1),(2,1),(4,1),(2,1.5),(0,.5),(0,2)]
BPM = 112
SECONDS = int(sum(b for _, b in NOTES) * 60 / BPM + .5) + 1


def _pcm() -> bytes:
    beat = 60 / BPM
    out = bytearray()
    for semi, beats in NOTES:
        f = 261.6256 * 2 ** (semi / 12)
        n = int(RATE * beat * beats)
        att, rel = int(RATE * .01), int(RATE * .12)
        for i in range(n):
            t = i / RATE
            env = min(1, i / att, (n - i) / rel) * math.exp(-1.2 * t)
            v = (math.sin(2 * math.pi * f * t) + .3 * math.sin(4 * math.pi * f * t)
                 + .1 * math.sin(6 * math.pi * f * t)) * env * .45
            out += struct.pack("<h", int(v * 32767))
    out += b"\0\0" * (RATE // 2)
    return bytes(out)


def make_mp3(bitrate: int = 192) -> bytes:
    p = subprocess.run(["lame", "--silent", "-r", "-s", "44.1", "--signed", "--little-endian", "-m", "m",
                        "-b", str(bitrate), "-", "-"], input=_pcm(), capture_output=True, check=True)
    return p.stdout
