# SIM7600CE V72 and CDM2

Selective migration from the dual-modem checkpoint
dated 2026-12-06.

Includes SIM7600CE driver, STK and CDM2 components.

The shared SMS consumer and QDC507 recovery code
are not part of this independent project.

Known issues at this historical checkpoint:
- Dynamic USB device mapping.
- Cross-device serial ownership.
- STK listener reconnect after container restart.
- No-contact notification requires real-call verification.

USB and STK incidents were recovered manually,
not fixed by this checkpoint.
