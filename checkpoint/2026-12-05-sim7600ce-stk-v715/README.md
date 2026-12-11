# SIM7600CE CMSTK V7.1.5

Checkpoint date: 2026-12-05

## Baseline

- V6.2: 16 kHz voice and PCM alignment.
- V7.1.1: STK driver and known credential log redaction.
- V7.1.3: corrected temporary SIP MESSAGE reply route.
- V7.1.4: automatic STK notification and confirmation.
- V7.1.5: conditional single retry.

## Authentication

STK=1, STKFMT=0.

The existing Asterisk driver owns the AT port.
The host service observes unsolicited STK events.

The existing SMS queue delivers notifications.
The user must reply 1 within the session deadline.
The locally configured credential is never exported.

V7.1.5 observes subsequent STIN events.
STIN=25 ends processing without another submission.
STIN=23 may trigger one retry after validation.
The original 45-second authorization deadline remains.

## Verified

V7.1.4: successful end-to-end CMSTK web login.

V7.1.5 normal-path runtime trace:
22:21:11 STK_GET_INPUT=PASS
22:21:12 STK_INPUT_FORMAT=PASS
22:21:12 STK_REPLY_ROUTE=PASS
22:21:12 STK_QUEUE_ENQUEUED=PASS
22:21:24 STK_USER_CONFIRMED=PASS
22:21:24 STK_RESPONSE_QUEUED=PASS
22:21:24 STK_MODEM_RESPONSE=OK
22:21:26 STK_FOLLOWUP=25
22:21:27 STK_TEST_CLEANUP_END
22:21:29 READY=1

## Pending validation

- Real hardware retry branch.
- NAS reboot and automatic recovery.
- Listener restart gap.
- Legacy DSM systemd restart-rate configuration.

Matching input metadata does not prove prompt identity.
Modem OK alone does not prove successful web login.

## Scope

Existing SMS queue consumer unchanged.
QDC507 production driver unchanged.
Cloud 105 routing unchanged.

This is an incremental source checkpoint, not a full
standalone build or complete binary backup.
