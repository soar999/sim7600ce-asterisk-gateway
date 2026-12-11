#!/bin/sh
# Run inside the original offline builder.
# Mount the private V61 source archive and patch under /lab.
set -eu
cd /usr/src/asterisk-chan-quectel
tar -xzf /lab/v61-complete-source.tar.gz
python3 /lab/v62-rx-alignment-patch.py
find src -type f \\
    \\( -name '*.c' -o -name '*.h' \\) \\
    -exec touch {} +
cmake --build build -j2
cp build/src/chan_quectel.so /lab/rebuilt-v62.so
sha256sum /lab/rebuilt-v62.so
