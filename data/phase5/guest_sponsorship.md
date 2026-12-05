<!-- Fictional enterprise evaluation document. -->
# Guest Access Sponsorship

## Policy and scope

A guest account expires after 14 calendar days.

A permanent employee sponsor owns the quarterly review of each guest account. Sponsors must tie the request to a named project and provide the visitor's employer and business purpose. Renewals require a new approval before the original expiry. A guest is never granted procurement or payroll access by sponsorship alone.

## Operating procedure

The access administrator reviews the request ticket against the system roster, paying particular attention to accounts inherited from project templates. One typical exception involves a staff member who sponsors several temporary users in unrelated cost centers. In that case the administrator retains the separate project approvals rather than merging the identities into a single shared account. Before opening a review, confirm that the identity source completed its most recent sync and that the listed business owner can receive an approval request. During a dispute, the service desk records the exact resource, role name, and business owner, then keeps the current policy scope in force until the approval is resolved. If the sponsor is on leave, the sponsor's management chain nominates a temporary accountable owner through the same review queue. Audit records contain the approved scope and end date but exclude authentication secrets and recovery codes. The access reviewer checks removal with the destination service because a successful change in the identity directory alone does not prove the target application's cache has refreshed.

## Related controls

When the same request also concerns privileged access checkout, apply the [Privileged Access Checkout](privileged_access.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
