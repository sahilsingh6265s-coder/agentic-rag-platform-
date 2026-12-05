<!-- Fictional enterprise evaluation document. -->
# Certificate Renewal

## Policy and scope

Public TLS certificate renewal starts 30 days before expiration.

Inventory each termination point and associate it with a service owner. Issue a separate change record for every application on a shared gateway. Check the complete chain and the hostname before removing the prior certificate from the fallback slot.

## Operating procedure

The support analyst records the requestor, business purpose, affected service, and the evidence used to apply certificate renewal. The accountable owner resolves exceptions through the service desk and records the resulting decision in the associated ticket. Requests involving restricted data or elevated access include the approval reference and the date on which the restriction ends. Review unresolved handoffs at the next service meeting.

## Related controls

When the same request also concerns incident communications, apply the [Incident Communications](status_comms.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
