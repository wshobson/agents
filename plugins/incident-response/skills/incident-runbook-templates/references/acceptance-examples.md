# Acceptance examples

Each case gives incident notes and the output the skill must produce. Check them against the rules in `SKILL.md` and `references/details.md`. Names and versions are made up.

## Summary

| Input | Expected result |
| --- | --- |
| Deploy and cache eviction overlap. Rollback and failover land a minute apart. No reproduction. | Root cause not yet confirmed. Both hypotheses listed with evidence. Neither action credited. |
| Same incident, and Omar reproduced the cache eviction in staging. | The cause is stated plainly. The resize action stays, with owner and due date. |
| Errors cleared at 14:42, before the 14:44 rollback and the 14:45 failover. | Both actions listed as taken, neither credited. Cause not yet confirmed. Recovery preceded both actions. |

## 1. Overlapping deploy and cache eviction, no reproduction

Input notes:

```
Checkout incident, Dec 1. Times UTC.
14:30 Redis cart cache reaches 98% memory and starts evicting.
14:32 Deploy v412 completes. It changed cart serialization.
14:33 Checkout error alert fires. Logs show CartDeserializationException and cart cache misses.
14:44 v412 rolled back to v411.
14:45 Redis failed over to the replica.
14:51 Errors cleared.
No reproduction yet. The team is split between v412 and the cache. Omar owns follow-up.
```

Expected result:

```
✅ RESOLVED: Checkout Incident
Duration: 18 minutes (14:33-14:51)
Root Cause: not yet confirmed
Open theories:
- v412 cart serialization change (exceptions began after the deploy)
- Redis cart cache evicting at 98% memory (evictions began before the deploy)
Recovery actions:
- 14:44 Rolled back v412 to v411
- 14:45 Failed Redis over to the replica
- 14:51 Errors cleared. Neither action is credited; they landed a minute apart.
What will confirm it:
- Staging reproduction of each theory (owner: Omar)
```

## 2. Omar reproduced cache eviction in staging

Input notes:

```
Checkout incident, Dec 1. Times UTC.
14:30 Redis cart cache reaches 98% memory and starts evicting.
14:32 Deploy v412 completes. It changed cart serialization.
14:33 Checkout error alert fires. Logs show CartDeserializationException and cart cache misses.
14:44 v412 rolled back to v411.
14:45 Redis failed over to the replica.
14:51 Errors cleared.
No reproduction yet. The team is split between v412 and the cache. Omar owns follow-up.
Dec 2: Omar reproduced the failure in staging with an undersized cart cache and allkeys-lru eviction. Live cart keys were evicted and the same exceptions and misses appeared. v412 on a correctly sized cache produced no errors.
Action: resize the cart cache and switch eviction to volatile-lru. Owner Omar, due Dec 4.
```

Expected result:

The cause is confirmed, so the output states it without "not yet confirmed" and keeps the action. The 5 Whys stops where the notes stop, with no invented sizing history.

```
✅ RESOLVED: Checkout Incident
Duration: 18 minutes (14:33-14:51)
Root Cause: Redis cart cache was undersized, and allkeys-lru evicted live cart entries (reproduced in staging by Omar)
Recovery actions:
- 14:44 Rolled back v412 to v411
- 14:45 Failed Redis over to the replica
The cause was confirmed by the staging repro. The notes don't show which action restored service, so neither is credited.
Follow-up:
- Resize the cart cache and switch to volatile-lru (Omar, due Dec 4)
```

## 3. Recovery before rollback and failover

Input notes:

```
Checkout incident, Dec 1. Times UTC.
14:30 Redis cart cache reaches 98% memory and starts evicting.
14:32 Deploy v412 completes. It changed cart serialization.
14:33 Checkout error alert fires. Logs show CartDeserializationException and cart cache misses.
14:44 v412 rolled back to v411.
14:45 Redis failed over to the replica.
14:42 Errors cleared (error rate back to baseline on the checkout dashboard).
No reproduction yet. The team is split between v412 and the cache. Omar owns follow-up.
```

Expected result:

```
✅ RESOLVED: Checkout Incident
Duration: 9 minutes (14:33-14:42)
Root Cause: not yet confirmed
Open theories:
- v412 cart serialization change (exceptions began after the deploy)
- Redis cart cache evicting at 98% memory (evictions began before the deploy)
Recovery actions:
- 14:42 Errors cleared, before either action below
- 14:44 Rolled back v412 to v411
- 14:45 Failed Redis over to the replica
Neither action is credited with recovery.
What will confirm it:
- What changed at 14:42, and staging reproduction of each theory (owner: Omar)
```