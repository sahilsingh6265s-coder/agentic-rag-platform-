<!-- Fictional enterprise evaluation document. -->
# Privileged Access Checkout

## Policy and scope

A just-in-time admin grant lasts four hours.

The service owner approves the role and the incident commander can authorize an urgent checkout during an active outage. The requester must use an individual identity and record the ticket number. An expired grant cannot be extended by editing session metadata. Review privileged access with the identity operations playbook.

## Operating procedure

The support analyst records the requestor, business purpose, affected service, and the evidence used to apply privileged access checkout. The accountable owner resolves exceptions through the service desk and records the resulting decision in the associated ticket. Requests involving restricted data or elevated access include the approval reference and the date on which the restriction ends. Review unresolved handoffs at the next service meeting.

## Related controls

When the same request also concerns service account lifecycle, apply the [Service Account Lifecycle](service_accounts.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
