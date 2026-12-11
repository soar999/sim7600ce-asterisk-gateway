# SIM7600CE production source review — 2026-12-11

## Changes since 2026-12-06

- Loaded-module file SHA-256 reported by NAS: `05b6e4bba571f1b716503dad40ae3019ec442099d1db49ddd0ddb119d2c0adb1`, matching the historical CDM2 driver manifest. This checks the file in the container, not the in-memory module.
- STK service manager reports active with ExecStart pointing to V716. V716 tracks container ID, start time and PID; checks generation during log follow and before sensitive AT submission; rejects stale sessions; bounds subprocess waits; attempts all cleanup operations. The PIN is read from a separate local `stk-pin` file (not included).
- The on-disk service fragment still names V715. The actual effective unit may be cached or have an override; no drop-in listing or process command line was exported. The disk snapshot is included as evidence, not as an installation instruction. Do not reload or restart based on this archive alone.
- CDM2 audit, notification service, timer and service unit match the December 6 local checkpoint byte for byte; the timer is active and the oneshot was inactive after its last successful exit. Driver build source snapshots also match. No duplicate files imported for these components.
- Routing extracts show SIM7600CE inbound/outbound SIP and SMS, fixed 80 ms jitterbuffer, clearing CallerID name on the NAS trunk (not proof that CallerID number is fixed), and the existing CDM2/legacy missed-call contexts. SIP IP addresses replaced with documentation addresses. The files are examples of the production snapshot, not installable dialplans.

## Validation and limitations

19/19 manifest file entries matched size and SHA-256. The V715 baseline matches the original public Git blob. Offline generation tests were run against the actual exported V716 functions; CDM2 synthetic audit and queue tests were rerun. No real call, STK authentication, container restart or USB recovery was performed. The earlier combined candidate ZIP contains QDC507 changes and is not published. The STK listener may still miss silent-log faults within the same container generation. Dynamic USB mapping and cross-device ownership remain open unless separately verified.

## Integration boundary

This is a source-review checkpoint, not an independent deployable package. Existing STK and CDM2 use the NAS/QDC507 SIP and shared SMS queue, including the queue lock, and the routing contexts rely on shared `sms-in-to-100` and `messages-from-100`. Shared SMS V2.1 consumer and QDC507 USB/audio recovery are excluded. See historical checkpoints for unchanged driver and CDM2 source. No PIN, credentials, logs, databases, binaries or nested raw archives are included.

Original historical repository: https://github.com/soar999/qdc507-asterisk-gatewaY/tree/14293ea2bcff950f53fd31a0dfafefc0902783ea/checkpoint/2026-12-06-dual-modem
