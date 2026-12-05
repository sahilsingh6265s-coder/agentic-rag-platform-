<!-- Fictional enterprise evaluation document. -->
# Quarterly Access Review

## Policy and scope

Application owners have 10 business days to certify access.

Generate the access review from the authoritative roster, then compare each entitlement to the access request or personnel record that justified it. Escalate missing role owners to Identity Operations. Remove entitlements through a normal change record to preserve evidence of approval and rollback.

## Operating procedure

The access administrator reviews the request ticket against the system roster, paying particular attention to accounts inherited from project templates. One typical exception involves a staff member who sponsors several temporary users in unrelated cost centers. In that case the administrator retains the separate project approvals rather than merging the identities into a single shared account. Before opening a review, confirm that the identity source completed its most recent sync and that the listed business owner can receive an approval request. During a dispute, the service desk records the exact resource, role name, and business owner, then keeps the current policy scope in force until the approval is resolved. If the sponsor is on leave, the sponsor's management chain nominates a temporary accountable owner through the same review queue. Audit records contain the approved scope and end date but exclude authentication secrets and recovery codes. The access reviewer checks removal with the destination service because a successful change in the identity directory alone does not prove the target application's cache has refreshed.

## Related controls

When the same request also concerns multifactor recovery, apply the [Multifactor Recovery](mfa_recovery.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
