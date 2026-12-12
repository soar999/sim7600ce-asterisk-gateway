# SIM7600CE V7.4 Live Candidate — 2026-12-12

Production trial checkpoint, **not a stable release or a standalone deployment package**.
The cellular driver is unchanged in this checkpoint; V72-family driver and STK V716 remain separate historical dependencies.

## Architecture

- V7.3 reconciles SIM7600CE AT/PCM character-device nodes by physical USB port and interface, with identity/stability checks and QDC507 collision guards. V7.4 adds udev add/remove markers, a systemd path unit, and a bounded oneshot worker, including boot reconciliation.
- The shared QDC507-hosted Asterisk hangup handler calls an AGI only when both missedcall mode checks are `live`, the gateway is SIM7600CE, and NO_CONTACT is explicitly recorded without ringing or answer. Ordinary missed calls, answered calls, and QDC507 events are excluded by the policy. Other failure modes are not claimed to be covered.
- AGI publishes a durable JSON event. The host path starts the pinned Live worker, which validates the event, computes the same `cdm2-sim-` ID as CDM2 (`SHA256(uid + "|" + channel)[:32]`), commits the four original SMS queue files under the shared lock (body last), then archives and consumes the event. Historical Shadow events are not replayed.
- Existing QDC507 SMS MultiContact V2 delivery and timer remain dependencies. A notification is a SIP MESSAGE to registered contacts, not a carrier SMS sent to the caller. With no contact, the SMS queue retains the notification. A delivered marker means protocol-handler handoff, not handset receipt or an end-to-end exactly-once guarantee.
- On processing failure the worker retains the inbox and requests a 30-second retry timer, up to five retries. After exhaustion the watch is stopped and explicit operator recovery is required. The counter lives under `/run`; real systemd failure/retry and reboot behavior have not been accepted.
- CDM2 service/timer were stopped and the timer disabled at export. Its code and manual recovery option were retained. The existing SMS delivery timer remains active; there is no claim that every periodic task has been eliminated.

## Contents

`usb/`: V73 node sync and V74 USB event installer/worker source. `shadow/`: R3 activation and AGI plus the R4 backed-up unit; decoded worker provided for review. `live/`: Live installer, generated worker and manifest. `routing/`: read-only Asterisk CLI extracts, not installable extensions.conf. `systemd/` and `udev/`: unit/rule snapshots and readable loader source. `PRODUCTION-PINS.json` records production hashes; `ORIGINAL-SOURCE-SHA256.json` maps original export members. `SHA256SUMS` verifies published files; `REDACTIONS.json` documents modifications.

## Review and deployment boundaries

This is an archival source-review kit. Actual USB topology and random staging directory suffixes are replaced with examples. Historical production hashes are intentionally retained; they will not match modified public files. Do not run installers from this checkpoint against a live system. The original R3 ZIP (the exact ZIP hash is part of the runtime trust chain), tested private dialplan candidate, shared production config, recovery chain, actual installed USB worker copy, and private SIP/queue configuration are not all included. Rebuilding an original production ZIP from public members is not supported. Shared integration is documented in the independent [QDC507 repository](https://github.com/soar999/qdc507-asterisk-gatewaY/tree/659d28517ab250fe769baad2a82cf977baceef92), especially SMS MultiContact V2 and the pinned tick; the shared recovery PINs changed on the NAS during Shadow activation and are reference values here, not a claim that the QDC507 repository contains their exact new production sources.

No credentials, subscriber/device-unique identifiers, caller records, SIP registrar records, message contents from users, or event/queue databases were exported. Model-wide VID/PID and synthetic test numbers are retained. Generic project paths and integrity hashes are intentional references. Readable loader copies are for audit only. Shared parent-directory trust remains a limitation even where verified bytes and directory FDs are used.

## Acceptance and rollback

See [TEST-RESULTS.txt](TEST-RESULTS.txt). NAS installation, simulated event-path integration, deduplication and isolated queue/retry tests passed. Real no-contact call/phone receipt, physical USB unplug/replug, real retry scheduling, reboot and long-term stability remain pending. Normal-call no-event observation is preliminary; earlier audit-mode calls cannot validate the Live gate.

Use the original verified private Live installer `--rollback` on the NAS, not the public archive. It verifies the backed-up Shadow unit and refuses pending Live inbox events; previously queued messages are not recalled. Rollback does not automatically change the shared missedcall mode or restore CDM2. To return to legacy operation, separately verify mode, queues, and fallback behavior before manually starting CDM2. Do not run both producers as a normal configuration. If retry exhaustion occurs, inspect the journal and retained inbox before resuming the verified worker; do not delete events or blindly restart services. Retain original NAS backups and artifacts privately.
