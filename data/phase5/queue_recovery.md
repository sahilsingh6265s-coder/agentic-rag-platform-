<!-- Fictional enterprise evaluation document. -->
# Queue Backlog Recovery

## Policy and scope

The messaging team starts backlog recovery above 50,000 pending messages.

Check producer rate, consumer health, and storage usage before changing concurrency. Pause blind replays to avoid duplicate orders. Re-enable consumers in small batches and confirm lag decreases under representative load.

## Operating procedure

The support analyst records the requestor, business purpose, affected service, and the evidence used to apply queue backlog recovery. The accountable owner resolves exceptions through the service desk and records the resulting decision in the associated ticket. Requests involving restricted data or elevated access include the approval reference and the date on which the restriction ends. Review unresolved handoffs at the next service meeting.

## Related controls

When the same request also concerns single sign-on outage, apply the [Single Sign-On Outage](sso_outage.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
