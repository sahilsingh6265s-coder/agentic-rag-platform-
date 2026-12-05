<!-- Fictional enterprise evaluation document. -->
# Checkout Degradation

## Policy and scope

The commerce team declares a checkout degradation at a five percent error rate.

Separate payment partner errors from validation errors before assigning an incident owner. Use the monitored five-minute window and confirm cross-region impact. If customer sessions are at risk, prioritize preserving order consistency over a bulk replay.

## Operating procedure

The incident lead establishes a shared timeline that records the observation window, affected regions, and which metrics were gathered by automated probes versus customer reports. A healthy global dashboard can coexist with a fault in one data center or one customer's account, so check local signals before calling the event resolved. During a rollback the release owner checks the health of storage, queues, authentication, and application endpoints in a controlled sequence. If a dependency remains degraded, write a time-stamped observation and stop automation until the recovery lead approves the next action. The primary operator and independent checker collaborate on a single shared change record to avoid overlapping rollbacks. Keep retry jobs disabled until write operations are known to be safe to repeat, and reconcile idempotency records against downstream outcomes before clearing any backlog. If a rollback restores service without removing the underlying cause, document the follow-up owner and distinguish the mitigation from the root-cause fix in the incident closure.

## Related controls

When the same request also concerns release rollback, apply the [Release Rollback](release_rollback.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
