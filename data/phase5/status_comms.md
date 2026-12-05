<!-- Fictional enterprise evaluation document. -->
# Incident Communications

## Policy and scope

The first major-incident status notice is due within 15 minutes.

The incident lead drafts the technical facts and assigns one communications owner. Customer-facing notices should identify impact and workarounds without attaching internal logs. The regular update interval is set in the incident management policy.

## Operating procedure

To restore a shared service during a scheduled exercise, the operator creates a validation checklist that names the target, service dependencies, migration state, and owner of every post-restore check. The operator takes an inventory of consumers that can emit outbound notifications or write to other environments, and shuts those jobs off at the validation target. The application owner compares structural checks and a targeted sampling of transactions to known inputs. If a reconciliation fails, stop the exercise and update the incident or change record with the failed check, latest validated backup, and the rollback owner. Before restoring connectivity, the service owner verifies that staging credentials cannot be used in production and that the resumed workers point only to their approved endpoints. Collect the evidence before deleting the validation target, then document the decision in the change record so the following exercise can use the same acceptance criteria. Teams that share managed certificate endpoints coordinate any switch to a fallback gateway through the network service owner.

## Related controls

When the same request also concerns capacity review, apply the [Capacity Review](capacity_reviews.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
