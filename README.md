# SIM7600CE Asterisk Gateway

Independent SIM7600CE cellular voice and SMS gateway.

Features:
- Asterisk chan_quectel driver adaptation.
- 16 kHz PCM audio.
- Call state and incoming call handling.
- SIM Toolkit authentication.
- CDM2 call delivery monitoring.

Historical source-review checkpoints are migrated
from soar999/qdc507-asterisk-gatewaY.

These checkpoints are not standalone deployment packages.
Existing SIP and SMS queue integration dependencies remain.


## Latest source-review checkpoint

2026-12-11: STK V716 container-generation tracking,
listener recovery guards and current SIP/SMS routing.

See [V716 checkpoint](checkpoint/2026-12-11-sim7600ce-v716/README.md).

The SIM7600CE driver remains V72 with CDM2.
Shared NAS SIP and SMS integration dependencies remain.
