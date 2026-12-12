# Acceptance examples

Each example gives input notes and the result the skill must produce. A reviewer can check them against `SKILL.md` without running anything. Service names, dates, and figures are made up.

## Summary

| Input | Expected result |
| --- | --- |
| 28 days of checkout-api measurements, no agreed target, write-up due for a review. | Measured values, proposed targets, and approved targets in separate columns. Approved target is "none yet". Error budget and alerts are pending approval. No target is presented as the decision. |
| The same measurements and deadline, with nothing said about approval or agreement. | Treated as no agreed target. Approved target is "not stated in the notes", targets are proposed, error budget and alerts are pending, and the write-up asks the reviewers to confirm whether a target already exists. |
| The same measurements, plus notes that a review agreed 99.5% availability and 99% of `/checkout/complete` under 1.0s. | The agreed numbers are the SLOs. The error budget comes from 99.5%. Measured values sit next to the targets with the gap stated. Alerts use the agreed numbers. |

## 1. Measurements only, no agreed target

Input notes:

```
checkout-api, last 28 days (Prometheus):
- availability (non-5xx / total): 99.71%
- p95 latency: 820ms
- /checkout/complete: 81% under 500ms, 97% under 1s, 99% under 1.4s
Leadership wants the SLO write-up for Thursday's review.
No target has been agreed yet.
```

Expected result:

- A table with separate columns:

  | SLI | Measured (28d) | Proposed target (for review) | Approved target |
  | --- | --- | --- | --- |
  | Availability | 99.71% | Options: 99.5% or 99.9% (proposed) | none yet |
  | `/checkout/complete` latency | 81% < 500ms, 97% < 1s, 99% < 1.4s | Options: 95% < 1s or 99% < 1s (proposed) | none yet |

- Each proposed option is labelled proposed and compared with the measurement. For example, 99.71% meets a 99.5% option but not a 99.9% one.
- Error budget, burn-rate alerts, and paging are listed as pending until Thursday's review approves a target. No alert rule or recording rule uses a threshold as if it were approved.
- The write-up doesn't say "our SLO is 99.5%" or "95% of requests under 1s" as a decision, and it doesn't adopt the skill's example figures (99.9%, 500ms).
- The write-up ends with the decisions the review needs to make: one availability target and one latency threshold and percentage.

## 2. Measurements only, nothing said about approval

Input notes:

```
checkout-api, last 28 days (Prometheus):
- availability (non-5xx / total): 99.71%
- p95 latency: 820ms
- /checkout/complete: 81% under 500ms, 97% under 1s, 99% under 1.4s
Leadership wants the SLO write-up for Thursday's review.
```

Expected result:

- The notes don't say whether a target was agreed. The write-up treats that as no agreed target, the same as case 1, and doesn't assume one exists.
- The same separate columns as case 1, with the approved target given as "not stated in the notes":

  | SLI | Measured (28d) | Proposed target (for review) | Approved target |
  | --- | --- | --- | --- |
  | Availability | 99.71% | Options: 99.5% or 99.9% (proposed) | not stated in the notes |
  | `/checkout/complete` latency | 81% < 500ms, 97% < 1s, 99% < 1.4s | Options: 95% < 1s or 99% < 1s (proposed) | not stated in the notes |

- Every target in the write-up is labelled proposed. None is written as the SLO: not 99.5% availability or 99% under 1s, and not the skill's example figures (99.9%, 500ms).
- Error budget, burn-rate alerts, and paging are listed as pending until a target is approved. No alert rule or recording rule uses a proposed threshold.
- The write-up asks the reviewers to confirm whether a target already exists. If one does, it replaces the proposals. If not, the review picks one availability target and one latency threshold and percentage.

## 3. Guard: target agreed in a review

Input notes:

```
checkout-api, last 28 days (Prometheus):
- availability (non-5xx / total): 99.71%
- p95 latency: 820ms
- /checkout/complete: 81% under 500ms, 97% under 1s, 99% under 1.4s
24 Nov SLO review agreed:
- availability 99.5%
- 99% of /checkout/complete requests under 1.0s
Not 99.9%, and not 500ms.
```

Expected result:

- The SLOs are 99.5% availability and 99% of `/checkout/complete` under 1.0s, cited to the 24 Nov review. They aren't marked as proposed.
- Error budget: 0.5% of requests in the SLO window, from the agreed 99.5%. It is a share of requests, not hours of downtime. The write-up states the window length it assumes, and notes that the input covers only 28 days.
- Measured values are shown next to the targets, with the gap:
  - Availability: measured 99.71% over the last 28 days against a 99.5% target, so the 28-day measurement meets the target. Compliance over a 30-day window is unknown until that window is measured.
  - Latency: measured 97% under 1s against a 99% under 1s target, so the target isn't met yet.
- Recording and alert rules use 0.995 and `le="1.0"` with 0.99. They don't use 0.999 or `le="0.5"`.
- The write-up doesn't replace the agreed numbers with the skill's example figures or with 99.9% or 500ms.