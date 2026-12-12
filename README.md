# SIM7600CE Asterisk Gateway

Independent SIM7600CE cellular voice and SMS gateway.

Features:
- Asterisk chan_quectel driver adaptation.
- 16 kHz PCM audio.
- Call state and incoming call handling.
- SIM Toolkit authentication.
- Event-driven USB reconciliation and confirmed NO_CONTACT alerts (V7.4 candidate).
- Historical CDM2 call delivery monitoring retained as a fallback reference.

Historical source-review checkpoints are migrated from soar999/qdc507-asterisk-gatewaY.
These checkpoints are not standalone deployment packages. Existing SIP and SMS queue integration dependencies remain.

## Latest source-review checkpoint

2026-12-12: [V7.4 Live Candidate](checkpoint/2026-12-12-sim7600ce-v74-live/README.md).
V7.3 USB reconciliation, V7.4 udev/systemd path and AGI event processing, pinned Shadow R4 and Live SMS queue integration. CDM2 timer disabled on the observed NAS; existing SMS delivery timer retained. Production trial only: real NO_CONTACT handset delivery, physical USB recovery, actual retry scheduling and long-term stability pending.

## Previous checkpoint

2026-12-11: [STK V716](checkpoint/2026-12-11-sim7600ce-v716/README.md) container-generation tracking, listener recovery guards and SIP/SMS routing.
The V72-family driver remains a separate dependency; V7.4 refers to the host integration, not a newly rebuilt driver.
