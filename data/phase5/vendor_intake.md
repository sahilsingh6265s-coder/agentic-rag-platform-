<!-- Fictional enterprise evaluation document. -->
# Vendor Security Intake

## Policy and scope

New high-risk vendors require a security review before purchase approval.

Record expected data flows, integration dependencies, risk owner, and single sign-on requirements. Give the reviewer the intended contract scope rather than the vendor's marketing materials. Keep the approval reference in the procurement record.

## Operating procedure

The vendor owner maintains a register of supplier identities, corporate contacts, contract scope, change windows, and expected information flows. Before extending any access period, compare the new statement of work with the approved network segments and records in the original purchase. Record the difference and request an updated risk review when a supplier proposes adding a subcontractor or using a different hosting location. Include the approved project endpoint and a named internal incident contact in the support handoff. If a supplier reports suspected exposure, the duty officer records the report time and preserves the original communication under restricted access. Record who confirmed receiving the notice, when a response is expected, and whether the supplier can continue performing the contracted service. On exit, verify that each standing identity, service token, scheduled job, and vendor-controlled mailbox is either removed or explicitly transferred to an accountable internal owner. The transition approver reviews any third-party attestations against the original contract before the vendor record is closed.

## Related controls

When the same request also concerns supplier remote access, apply the [Supplier Remote Access](supplier_access.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
