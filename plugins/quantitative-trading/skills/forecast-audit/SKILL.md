---
name: forecast-audit
description: Audit matched forecast backtests when changing the history window may change which origins get scored. Use when comparing forecast runs, backtest revisions, or forecast error reports after a data or history change.
---

# Audit Forecast Backtests on Matched Cases

When a forecasting model's history window changes, the set of origins with enough history can change too. Comparing each run's own-sample error then mixes a change in skill with a change in which forecasts were scored. Freeze the eligible schedule first, then compare the two runs on the cases they share.

Unlike `backtesting-frameworks`, which designs strategy backtests and covers look-ahead, survivorship, and transaction-cost biases, this skill audits two existing forecast runs on the same eligible origins when the scored set can change with history length.

## When to Use This Skill

- Comparing a model before and after changing its history window or training cutoff.
- Reviewing two forecast reports whose row counts or coverage differ.
- Checking whether a reported MAE improvement comes from better forecasts or fewer/easier scored cases.
- Auditing forecast evaluations for missing, non-finite, or off-schedule rows.

## Input Contract

Collect two runs with distinct non-empty `id` values and a `rows` array for each:

- A row is `{ "key": key, "error": number | null, "weight": number }`. `error` is the absolute error; use `null` or omit it for a missing forecast. `weight` is optional, defaults to `1`, and must be a finite nonnegative number. A shared pair must use the same weight in both runs.
- A key has exactly `series`, `variable`, `origin`, `horizon`, and `target`. All are non-empty strings except `horizon`, which is a positive safe integer or a non-empty string. Use UTC timestamps.
- `eligible` is the optional array of exact keys in the planned schedule. Omit it to use the union of keys present in both runs. Duplicate keys are invalid.
- Reject duplicate keys, invalid weights, negative or non-numeric errors, and malformed keys instead of silently dropping them. Keep off-schedule rows counted, but exclude them from scoring.

## Procedure

1. **Freeze the schedule before reading errors.** Write down the eligible keys and verify that each run used only information available at its origin and did not move an origin to fill missing history. Resolve unit, revision, or target-definition conflicts before scoring; never pair rows whose definitions differ.
2. **Validate and index both runs by exact key.** Do not align by row order. Normalize omitted weights to `1`. Count each run's `eligible`, `valid` (finite error), `missing` (null/omitted), `nonfinite` (NaN/Infinity), and `offSchedule` rows. Compute `ownMae` as the weighted mean of finite errors over valid rows: `sum(weight * error) / sum(weight)`, or `null` when total valid weight is zero.
3. **Report coverage over the eligible schedule.** A run covers a key only when it has a finite error for that key, so a missing or non-finite error counts as not covered. `shared` counts eligible keys covered by both runs; `leftOnly` and `rightOnly` count eligible keys covered by one run only; `neither` counts eligible keys covered by neither run. These four counts add up to `eligible`.
4. **Compute the paired result on shared keys.** Use only shared eligible keys with finite errors in both runs (the paired set), each with its shared weight: `paired.mae` is `[leftMae, rightMae]`, `paired.count` is the number of shared keys, `paired.weight` is their total weight, and `paired.difference` is `rightMae - leftMae` (negative means the right run has lower error). If there are no shared keys or total weight is zero, report `null` for the MAEs and difference.
5. **Split the paired result by horizon** using the same count, weight, MAE pair, and difference for each horizon.
6. **Report the paired difference and coverage together.** Do not present an own-sample MAE improvement as evidence that more history helped unless coverage is identical. Set `ok` to `true` when `issues` is empty and `false` otherwise. `issues` lists missing, non-finite, and off-schedule rows and any unresolved definition conflicts.

## Worked Example

Input:

```json
{
  "eligible": [
    {"series":"A","variable":"y","origin":"2025-01-01T00:00:00Z","horizon":1,"target":"2025-01-02T00:00:00Z"},
    {"series":"A","variable":"y","origin":"2025-01-02T00:00:00Z","horizon":1,"target":"2025-01-03T00:00:00Z"},
    {"series":"B","variable":"y","origin":"2025-01-01T00:00:00Z","horizon":7,"target":"2025-01-08T00:00:00Z"}
  ],
  "runs": [
    {"id":"left","rows":[
      {"key":{"series":"A","variable":"y","origin":"2025-01-01T00:00:00Z","horizon":1,"target":"2025-01-02T00:00:00Z"},"error":2},
      {"key":{"series":"A","variable":"y","origin":"2025-01-02T00:00:00Z","horizon":1,"target":"2025-01-03T00:00:00Z"},"error":4},
      {"key":{"series":"B","variable":"y","origin":"2025-01-01T00:00:00Z","horizon":7,"target":"2025-01-08T00:00:00Z"},"error":null}
    ]},
    {"id":"right","rows":[
      {"key":{"series":"A","variable":"y","origin":"2025-01-01T00:00:00Z","horizon":1,"target":"2025-01-02T00:00:00Z"},"error":1},
      {"key":{"series":"A","variable":"y","origin":"2025-01-02T00:00:00Z","horizon":1,"target":"2025-01-03T00:00:00Z"},"error":2},
      {"key":{"series":"B","variable":"y","origin":"2025-01-01T00:00:00Z","horizon":7,"target":"2025-01-08T00:00:00Z"},"error":3}
    ]}
  ]
}
```

Expected output:

```json
{
  "ok": false,
  "issues": ["left: missing error for series B, variable y, origin 2025-01-01T00:00:00Z, horizon 7"],
  "runs": [
    {"id":"left","eligible":3,"valid":2,"missing":1,"nonfinite":0,"offSchedule":0,"ownMae":3},
    {"id":"right","eligible":3,"valid":3,"missing":0,"nonfinite":0,"offSchedule":0,"ownMae":2}
  ],
  "coverage": {"eligible":3,"shared":2,"leftOnly":0,"rightOnly":1,"neither":0},
  "paired": {"count":2,"weight":2,"mae":[3,1.5],"difference":-1.5},
  "byHorizon": {
    "1": {"count":2,"weight":2,"mae":[3,1.5],"difference":-1.5},
    "7": {"count":0,"weight":0,"mae":[null,null],"difference":null}
  }
}
```

The own-sample MAE drops from `3` to `2`, but only 2 of 3 eligible origins are shared. On those shared origins the paired MAE falls from `3` to `1.5`, a difference of `-1.5`. The horizon-7 key has a finite error only in the right run, so it is `rightOnly` and cannot contribute to the paired result.

Source: adapted from the AION forecast-audit checklist (MIT), https://github.com/ztxtech/aion.
