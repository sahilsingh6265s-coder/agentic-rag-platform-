<!-- Fictional enterprise evaluation document. -->
# Production Data Clean Room

## Policy and scope

Clean-room workspaces expire after 72 hours by default.

Only approved analysts can enter through the controlled desktop. Keep outbound file transfers disabled unless the steward approves an aggregate result. At closure, destroy the workspace data and retain its access log in the security archive.

## Operating procedure

The data steward tracks each copy of regulated records in the register, distinguishing delivery to an approved recipient from intermediate staging and temporary processing. Before creating a secondary copy, verify the active classification, permitted purposes, and restrictions associated with the original consent or contract. When multiple teams use a dataset, name the owner of the authoritative copy and record the obligations that carry over to derived fields. The register records disposal confirmations, checksums for formal archives, and exceptions approved by the relevant governance group. The steward investigates missing confirmations without circulating the records themselves. Once the retention owner establishes that the copy is eligible for deletion, confirm that any legal hold has been released and that no remediation or contractual preservation requirement applies. For a flagged hold, suspend scheduled disposal only within the documented scope and distinguish records under preservation from routine working copies. Report discrepancies to the privacy office using only references and the minimum necessary metadata.

## Related controls

When the same request also concerns records retention exception, apply the [Records Retention Exception](retention_exceptions.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
