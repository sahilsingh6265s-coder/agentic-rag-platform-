<!-- Fictional enterprise evaluation document. -->
# Service Account Lifecycle

## Policy and scope

Service account credentials rotate every 60 days.

Assign a business owner and an on-call technical owner when issuing a service identity. Include dependency inventories and a rollback plan before starting a rotation. Decommissioning requires disabling the old credential after the dependent application's health check succeeds.

## Operating procedure

The support analyst records the requestor, business purpose, affected service, and the evidence used to apply service account lifecycle. The accountable owner resolves exceptions through the service desk and records the resulting decision in the associated ticket. Requests involving restricted data or elevated access include the approval reference and the date on which the restriction ends. Review unresolved handoffs at the next service meeting.

## Related controls

When the same request also concerns quarterly access review, apply the [Quarterly Access Review](access_reviews.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
