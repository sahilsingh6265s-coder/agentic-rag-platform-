<!-- Fictional enterprise evaluation document. -->
# Release Rollback

## Policy and scope

An automated rollback pauses after three unsuccessful verification checks.

Capture application health and dependent service status before rolling back. Preserve the active change ticket through the recovery. If the job pauses, a release coordinator must review database compatibility and choose whether to resume or initiate a manual rollback.

## Operating procedure

The support analyst records the requestor, business purpose, affected service, and the evidence used to apply release rollback. The accountable owner resolves exceptions through the service desk and records the resulting decision in the associated ticket. Requests involving restricted data or elevated access include the approval reference and the date on which the restriction ends. Review unresolved handoffs at the next service meeting.

## Related controls

When the same request also concerns internal dns failover, apply the [Internal DNS Failover](dns_failover.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
