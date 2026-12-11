# SIM7600CE V6.1 Voice and SMS

Checkpoint: 2026-12-05

## Scope

Independent SIM7600CE Asterisk gateway.
Existing QDC507 production gateway remains operational.

## Development history

- V1: safe call-list traversal.
- V2: AT-response lifetime and audio descriptor fixes.
- V3: single-pass CLCC and PCM processing.
- V3a: CLCC handling.
- V4: outgoing call binding and ACTIVE state handling.
- V5: dialing-state CLCC polling and ringback.
- V6: nonblocking PCM descriptor on initial open and reopen.
- V6.1: bounds check before enum table dereference.

## Validated runtime

Driver SHA256:

254ef3c23849affd82db39c057f05ea618058e06978fc2ed80ffdd8cfe6f20f8

- Firmware: LE20B04SIM7600M22
- PCM: 16 kHz
- Independent Asterisk container
- Nonblocking PCM write
- Bidirectional outgoing voice verified
- Bidirectional incoming voice verified
- Incoming calls forwarded to extension 100
- Incoming SMS forwarded to NAS
- Outgoing SMS through prefix 6
- Chinese SMS received by destination handset

## V6.1 crash repair

The enum2str_def function accessed the enum table before
checking the unsigned index against its bounds.

The temporary binary correction moves the bounds check before
the table dereference while retaining the original fallback.

See patches/reproduce-v61.py.

A corresponding source-level correction and reproducible
source build remain to be completed.

## SMS reception

The driver creates Local/sms with the SMS JSON variable.
The independent gateway archives the JSON and forwards it
to the NAS using SIP MESSAGE.

The NAS reuses its existing persistent SMS queue and
multi-contact delivery mechanism.

Observed historical-message test:

- Valid local JSON archives: 17
- Distinct archived messages: 17
- Multipart messages: 13
- SIP forwarding success: 17
- NAS receive-handler invocations: 17
- Duplicate local archives: 0
- Pending queue after processing: 0

Handset reception was confirmed. Individual delivery receipts
for all historical messages were not independently checked.

## SMS transmission

Groundwire -> NAS -> internal SIP MESSAGE ->
SIM7600CE -> QUECTEL_SEND_SMS.

Direct CLI SMS transmission succeeded.

The mobile MessageSend interface returned FAILURE.
The QUECTEL_SEND_SMS application was used instead.

The Chinese SMS end-to-end test succeeded at 15:47 local time.

## Storage

PDU mode.
Automatic modem SMS deletion enabled.

Modem storage was initially full at 23/23.
Subsequent observed usage was 14/23.

Automatic deletion is not transactionally coupled to NAS
queue confirmation.

## Remaining work

- Source-level V6.1 correction and reproducible build
- Automatic device startup
- USB hot recovery
- NAS cold boot recovery
- Persistent SMS retry and deduplication
- Remaining historical modem storage entries
- Long-duration stability and SMS concurrency testing

## Public review package

Source and development scripts only.
Runtime binaries are represented by SHA256 hashes.
No live configuration, private SMS, subscriber identifiers,
credentials, or runtime databases are intentionally included.

Review excluded files and upstream redistribution terms
before publishing. This is not a one-click deployment bundle.
