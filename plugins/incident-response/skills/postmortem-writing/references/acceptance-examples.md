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
## Root Cause Analysis
Root cause: not yet confirmed.
| Hypothesis | Evidence for | Evidence against |
| --- | --- | --- |
| v412 cart serialization change | Deserialization exceptions began after the 14:32 deploy | Evictions began at 14:30, before the deploy |
| Cart cache eviction at 98% memory | Evictions from 14:30; cache misses in logs | Misses alone don't explain deserialization exceptions |
Recovery actions are in the timeline: rollback 14:44, failover 14:45, errors cleared 14:51. They landed a minute apart, so neither is credited.
5 Whys (stopped at the evidence):
- Why did checkout fail? → Cart reads failed with deserialization exceptions and cache misses.
- Why did cart reads fail? → Not yet confirmed. See hypotheses.
Action: reproduce each hypothesis in staging (v412 on a healthy cache; v411 on a cache evicting at 98%). Owner: Omar.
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
## Root Cause Analysis
Root cause: the Redis cart cache was undersized, and allkeys-lru evicted live cart entries. Omar reproduced this in staging on Dec 2. v412 on a correctly sized cache produced no errors.
5 Whys:
- Why did checkout fail? → Cart reads failed with deserialization exceptions and cache misses.
- Why did cart reads fail? → Live cart entries were evicted (reproduced in staging).
- Why were live entries evicted? → The cache hit 98% memory, and allkeys-lru evicts any key.
Action: resize the cart cache and switch eviction to volatile-lru. Owner: Omar. Due: Dec 4.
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
## Root Cause Analysis
Root cause: not yet confirmed.
| Hypothesis | Evidence for | Evidence against |
| --- | --- | --- |
| v412 cart serialization change | Deserialization exceptions began after the 14:32 deploy | Evictions began at 14:30, before the deploy |
| Cart cache eviction at 98% memory | Evictions from 14:30; cache misses in logs | Misses alone don't explain deserialization exceptions |
Errors cleared at 14:42, before the 14:44 rollback and the 14:45 failover. Neither action caused recovery, and the timing supports neither hypothesis.
5 Whys (stopped at the evidence):
- Why did checkout fail? → Cart reads failed with deserialization exceptions and cache misses.
- Why did cart reads fail? → Not yet confirmed. See hypotheses.
Action: find what changed at 14:42, and reproduce each hypothesis in staging. Owner: Omar.
```