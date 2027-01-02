# slo-implementation — additional patterns and templates

## Multi-Window Burn Rate Alerts

```yaml
# Combination of short and long windows reduces false positives
rules:
  - alert: SLOBurnRateHigh
    expr: |
      (
        slo:http_availability:burn_rate_1h > 14.4
        and
        slo:http_availability:burn_rate_5m > 14.4
      )
      or
      (
        slo:http_availability:burn_rate_6h > 6
        and
        slo:http_availability:burn_rate_30m > 6
      )
    labels:
      severity: critical
```

## SLO Review Process

### Weekly Review

- Current SLO compliance
- Error budget status
- Trend analysis
- Incident impact

### Monthly Review

- SLO achievement
- Error budget usage
- Incident postmortems
- SLO adjustments

### Quarterly Review

- SLO relevance
- Target adjustments
- Process improvements
- Tooling enhancements

## Example SLO definitions (illustration only, not a recommended target)

```yaml
slos:
  - name: api_availability
    target: 99.9
    window: 28d
    sli: |
      sum(rate(http_requests_total{status!~"5.."}[28d]))
      /
      sum(rate(http_requests_total[28d]))

  - name: api_latency_p95
    target: 99
    window: 28d
    sli: |
      sum(rate(http_request_duration_seconds_bucket{le="0.5"}[28d]))
      /
      sum(rate(http_request_duration_seconds_count[28d]))
```

## Best Practices

1. **Start with user-facing services**
2. **Use multiple SLIs** (availability, latency, etc.)
3. **Set achievable SLOs** (don't aim for 100%)
4. **Implement multi-window alerts** to reduce noise
5. **Track error budget** consistently
6. **Review SLOs regularly**
7. **Document SLO decisions**: record a proposed target as proposed until a review approves it
8. **Align with business goals**
9. **Automate SLO reporting**
10. **Use SLOs for prioritization**


## Related Skills

- `prometheus-configuration` - For metric collection
- `grafana-dashboards` - For SLO visualization
