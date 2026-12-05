<!-- Fictional enterprise evaluation document. -->
# Database Restore Runbook

## Policy and scope

Test database restores are retained for seven days.

Restore into an isolated target identity with outbound jobs disabled. Log the backup timestamp and schema version. When validating against a regulated dataset, verify synthetic masking before granting the wider project team access.

## Operating procedure

The support analyst records the requestor, business purpose, affected service, and the evidence used to apply database restore runbook. The accountable owner resolves exceptions through the service desk and records the resulting decision in the associated ticket. Requests involving restricted data or elevated access include the approval reference and the date on which the restriction ends. Review unresolved handoffs at the next service meeting.

## Related controls

When the same request also concerns certificate renewal, apply the [Certificate Renewal](certificates.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
