# SIM7600CE V6.2 RX Alignment

Checkpoint: 2026-12-05

## Changes

- Reproduced V6 binary exactly from the historical patch chain.
- Converted the V6.1 enum bounds fix into a source-level fix.
- Dedicated 641-byte PCM RX accumulation buffer.
- Conservative PCM16 byte-phase detection.
- Three consecutive evidence frames before correction.
- Preserve the lookahead byte during normal operation.
- Log corrections with V62_PCM_RX_REALIGNED.
- Preserve the existing nonblocking PCM transport.

## Validation

- V6 binary reproduction: PASS
- V6.1 source rebuild: PASS
- V6.2 compilation: PASS
- Original noisy recording: one correction at 1.18s
- Normal speech control: zero corrections
- Corrected recording: zero corrections
- Injected byte misalignment: one correction at 1.06s
- Deployment and modem registration: PASS
- Live PCM realignment: observed
- User confirmed normal audio without severe noise.
- Subsequent user feedback: no problems reported.
- QDC507 production driver unchanged.

## Limitations

The underlying cause of byte misalignment has not been
fully established. The detector is a heuristic recovery
mechanism, not a proof of transport integrity.

The offline replay uses recorded audio, not raw USB
transactions. False positives remain possible.

## Build

Use the original sim7600ce-upstream-builder:debug
environment and the historical V1-V6 patch chain
from the V6.1 checkpoint.

Apply the V6.1 enum source fix, then the V6.2 patch.
The build-v62.sh script expects the locally archived
V6.1 source baseline.

Full upstream source archives and compiled modules
are retained locally. This public checkpoint contains
incremental patches and documentation only.

## Privacy

No call recordings, SIM identifiers, phone numbers,
credentials, live configurations or runtime logs
are included.
