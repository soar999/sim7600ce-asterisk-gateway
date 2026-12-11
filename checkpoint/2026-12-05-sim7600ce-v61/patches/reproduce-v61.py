#!/usr/bin/env python3
"""Reproduce the exact V6.1 temporary binary correction."""

import sys
import hashlib
from pathlib import Path

if len(sys.argv) != 3:
    raise SystemExit("Usage: reproduce-v61.py V6.so V61.so")

src = Path(sys.argv[1])
dst = Path(sys.argv[2])

data = bytearray(src.read_bytes())

h6 = "b801426d36e96173f4286d47a5309f7ba623ae901db1f7d49c59b24f98ca7577"
h61 = "254ef3c23849affd82db39c057f05ea618058e06978fc2ed80ffdd8cfe6f20f8"

def sha(b):
    return hashlib.sha256(b).hexdigest()

if sha(data) != h6:
    raise SystemExit("Unexpected V6 input hash")

offset = 0x42acf

old = bytes.fromhex(
    "8b45ec488d14c500000000488b45e04801d0"
    "488b00488945f88b45ec3b45e87316"
)

new = bytes.fromhex(
    "8b45ec3b45e8732f8b45ec488d14c500000000"
    "488b45e04801d0488b00488945f8"
)

if len(old) != len(new):
    raise SystemExit("Patch length mismatch")

if data[offset:offset+len(old)] != old:
    raise SystemExit("Unexpected original instructions")

data[offset:offset+len(old)] = new

if sha(data) != h61:
    raise SystemExit("Unexpected output hash")

with dst.open("xb") as f:
    f.write(data)

print("V61_REPRODUCE=PASS")
print(sha(data))
