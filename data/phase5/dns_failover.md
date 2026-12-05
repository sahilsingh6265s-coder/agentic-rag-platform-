<!-- Fictional enterprise evaluation document. -->
# Internal DNS Failover

## Policy and scope

Authoritative DNS failover requires two independent failed health checks.

Check the status of the upstream zone and confirm that the secondary has the expected serial. Keep the previous routing target for rollback. Record change approval and use the incident communications timetable when departments are affected.

## Operating procedure

The incident lead establishes a shared timeline that records the observation window, affected regions, and which metrics were gathered by automated probes versus customer reports. A healthy global dashboard can coexist with a fault in one data center or one customer's account, so check local signals before calling the event resolved. During a rollback the release owner checks the health of storage, queues, authentication, and application endpoints in a controlled sequence. If a dependency remains degraded, write a time-stamped observation and stop automation until the recovery lead approves the next action. The primary operator and independent checker collaborate on a single shared change record to avoid overlapping rollbacks. Keep retry jobs disabled until write operations are known to be safe to repeat, and reconcile idempotency records against downstream outcomes before clearing any backlog. If a rollback restores service without removing the underlying cause, document the follow-up owner and distinguish the mitigation from the root-cause fix in the incident closure.

## Related controls

When the same request also concerns queue backlog recovery, apply the [Queue Backlog Recovery](queue_recovery.md) requirements too. The service desk cross-links the two records so the receiving owner can see the source decision. The [incident management procedure](../incident_management.md) applies if a service is disrupted.
