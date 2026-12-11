# Voice and SMS routing reference

These are sanitized reference fragments, not complete
production configurations.

## Incoming voice: independent gateway

    [sim7600-incoming]
    exten => s,1,Goto(sim7600-forward-to-nas,100,1)
    exten => _X.,1,Goto(sim7600-forward-to-nas,100,1)
    exten => _+X.,1,Goto(sim7600-forward-to-nas,100,1)

    [sim7600-forward-to-nas]
    exten => 100,1,NoOp(SIM7600CE_INCOMING_TO_NAS_100)
     same => n,Dial(PJSIP/100@production-asterisk,65)
     same => n,Hangup()

## Incoming voice: NAS

    [sim7600-trunk-inbound]
    exten => 100,1,NoOp(SIM7600CE_INCOMING_TO_100)
     same => n,Dial(PJSIP/100,60)
     same => n,Hangup()

## SMS reception

Decode the SMS JSON variable.
Archive the complete JSON before forwarding.
Use a dedicated SIP message_context.
NAS invokes:

    Gosub(sms-in-to-100,s,1(SIM7600CE,${SMSFROM}))

SIM7600CE conversation prefix: 6.

## SMS transmission

NAS removes the gateway prefix and forwards the message
to the independent SIM7600CE endpoint.

The independent container uses:

    same => n,Set(SMSTXT=${MESSAGE(body)})
    same => n,QUECTEL_SEND_SMS(sim7600ce,${DEST},${QUOTE(${SMSTXT})})

The mobile MessageSend interface is not used.

## Gateway settings

    slin16=yes
    uac=no
    autodeletesms=yes
    resetmodem=no

## Isolation

Dedicated IP-identified SIP trunks.
Independent voice and message contexts.
Existing QDC507 and cloud gateway routes preserved.

Do not expose the unauthenticated internal trunks externally.
