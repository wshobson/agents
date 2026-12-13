# data-quality-frameworks — detailed patterns and worked examples

## Patterns

### Pattern 1: Great Expectations Suite

```python
# expectations/orders_suite.py
import great_expectations as gx
import great_expectations.expectations as gxe

def build_orders_suite(context) -> gx.ExpectationSuite:
    """Build comprehensive orders expectation suite (GX 1.x)"""

    # add_or_update: plain add() raises if the suite already exists (reruns)
    suite = context.suites.add_or_update(gx.ExpectationSuite(name="orders_suite"))

    # Schema expectations
    suite.add_expectation(gxe.ExpectTableColumnsToMatchSet(
        column_set=["order_id", "customer_id", "amount", "status", "created_at"],
        exact_match=False,  # Allow additional columns
    ))

    # Primary key
    suite.add_expectation(gxe.ExpectColumnValuesToNotBeNull(column="order_id"))
    suite.add_expectation(gxe.ExpectColumnValuesToBeUnique(column="order_id"))

    # Foreign key
    suite.add_expectation(gxe.ExpectColumnValuesToNotBeNull(column="customer_id"))

    # Categorical values
    suite.add_expectation(gxe.ExpectColumnValuesToBeInSet(
        column="status",
        value_set=["pending", "processing", "shipped", "delivered", "cancelled"],
    ))

    # Numeric ranges
    suite.add_expectation(gxe.ExpectColumnValuesToBeBetween(
        column="amount", min_value=0, max_value=100000,
        strict_min=True,  # amount > 0
    ))

    # Date validity. type_ is backend-specific: the SQL type name the warehouse driver
    # reports (e.g. "TIMESTAMP") for SQL assets, a dtype such as "datetime64[ns, UTC]"
    # for pandas. Keep timestamps UTC to match the UTC freshness bounds below.
    suite.add_expectation(gxe.ExpectColumnValuesToBeOfType(column="created_at", type_="TIMESTAMP"))

    # Freshness - data should be recent; suite parameters, values passed at run time
    suite.add_expectation(gxe.ExpectColumnMaxToBeBetween(
        column="created_at",
        min_value={"$PARAMETER": "freshness_min"},  # now - 1 day
        max_value={"$PARAMETER": "freshness_max"},  # now
    ))

    # Row count and statistical bounds: derive them from a baseline (e.g. trailing
    # 30-day stats) and pass them at run time instead of hard-coding them
    suite.add_expectation(gxe.ExpectTableRowCountToBeBetween(
        min_value={"$PARAMETER": "min_rows"},
        max_value={"$PARAMETER": "max_rows"},
    ))
    suite.add_expectation(gxe.ExpectColumnMeanToBeBetween(
        column="amount",
        min_value={"$PARAMETER": "amount_mean_min"},
        max_value={"$PARAMETER": "amount_mean_max"},
    ))

    return suite
```

### Pattern 2: Great Expectations Checkpoint

```python
# checkpoints/orders_checkpoint.py (GX 1.3.2+ for add_or_update; the checkpoint stores validation results itself)
from datetime import datetime, timedelta, timezone
import great_expectations as gx
from great_expectations.checkpoint import SlackNotificationAction, UpdateDataDocsAction

context = gx.get_context()
batch_definition = (
    context.data_sources.get("warehouse").get_asset("orders").get_batch_definition("latest")
)
validation_definition = context.validation_definitions.add_or_update(gx.ValidationDefinition(
    name="orders_validation", data=batch_definition, suite=context.suites.get("orders_suite"),
))

checkpoint = context.checkpoints.add_or_update(gx.Checkpoint(
    name="orders_checkpoint",
    validation_definitions=[validation_definition],
    actions=[
        UpdateDataDocsAction(name="update_data_docs"),
        # Slack notification on failure. A file-backed context saves the checkpoint
        # to disk, so pass a config-substitution placeholder, never the secret itself
        SlackNotificationAction(
            name="send_slack_notification",
            slack_webhook="${SLACK_WEBHOOK}",
            notify_on="failure",
        ),
    ],
))

# Run checkpoint; suite parameter values are supplied here
now = datetime.now(timezone.utc)
result = checkpoint.run(
    expectation_parameters={
        "freshness_min": now - timedelta(days=1),
        "freshness_max": now,
        "min_rows": 1000, "max_rows": 10_000_000,  # replace with baseline-derived values
        "amount_mean_min": 50, "amount_mean_max": 500,
    }
)

if not result.success:
    failed_expectations = [
        r for r in result.run_results.values()
        if not r.success
    ]
    raise ValueError(f"Data quality check failed: {failed_expectations}")
```

### Pattern 3: dbt Data Tests

```yaml
# models/marts/core/_core__models.yml
# Generic test arguments go under `arguments:` (dbt 1.10.5+ warns otherwise;
# dbt-autofix rewrites older files)
version: 2

models:
  - name: fct_orders
    description: Order fact table
    data_tests:
      # Table-level tests
      - dbt_utils.recency:
          arguments:
            datepart: day
            field: created_at
            interval: 1
      - dbt_utils.expression_is_true:
          arguments:
            expression: "total_amount >= 0"

    columns:
      - name: order_id
        description: Primary key
        data_tests:
          - unique
          - not_null

      - name: customer_id
        description: Foreign key to dim_customers
        data_tests:
          - not_null
          - relationships:
              arguments:
                to: ref('dim_customers')
                field: customer_id

      - name: order_status
        data_tests:
          - accepted_values:
              arguments:
                values:
                  ["pending", "processing", "shipped", "delivered", "cancelled"]

      - name: total_amount
        data_tests:
          - not_null
          - dbt_utils.expression_is_true:
              arguments:
                expression: ">= 0"

      - name: created_at
        data_tests:
          - not_null
          - dbt_utils.expression_is_true:
              arguments:
                expression: "<= current_timestamp"

  - name: dim_customers
    columns:
      - name: customer_id
        data_tests:
          - unique
          - not_null

      - name: email
        data_tests:
          - unique
          - not_null
          # Regex test, portable across adapters (a raw `~` only works on Postgres)
          - dbt_expectations.expect_column_values_to_match_regex:
              arguments:
                regex: "^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+[.][A-Za-z]{2,}$"  # [.] avoids escape rules that differ by adapter
```

```yaml
# packages.yml - Metaplane's maintained fork; calogica/dbt_expectations is unmaintained
packages:
  - package: dbt-labs/dbt_utils
    version: [">=1.0.0", "<2.0.0"]
  - package: metaplane/dbt_expectations
    version: [">=0.10.0", "<0.11.0"]  # check hub.getdbt.com for the current release
```

### Pattern 4: Custom dbt Tests

```sql
-- tests/generic/test_row_count_in_range.sql
{% test row_count_in_range(model, min_count, max_count) %}

with row_count as (
    select count(*) as cnt from {{ model }}
)

select cnt
from row_count
where cnt < {{ min_count }} or cnt > {{ max_count }}

{% endtest %}

-- Usage in schema.yml:
-- data_tests:
--   - row_count_in_range:
--       arguments:
--         min_count: 1000
--         max_count: 10000000
```

For gap checks on sequences, do not write a custom test: use
`dbt_utils.sequential_values` (supports `interval`, `datepart` and `group_by_columns`).

```yaml
      - name: order_number
        data_tests:
          - dbt_utils.sequential_values:
              arguments:
                interval: 1
```

```sql
-- tests/singular/assert_orders_customers_match.sql
-- Singular test: specific business rule

with orders_customers as (
    select distinct customer_id from {{ ref('fct_orders') }}
),

dim_customers as (
    select customer_id from {{ ref('dim_customers') }}
),

orphaned_orders as (
    select o.customer_id
    from orders_customers o
    left join dim_customers c using (customer_id)
    where c.customer_id is null
)

select * from orphaned_orders
-- Test passes if this returns 0 rows
```

### Pattern 5: Data Contracts

```yaml
# contracts/orders.odcs.yaml  (Open Data Contract Standard v3.1)
apiVersion: v3.1.0
kind: DataContract
id: orders-contract
name: orders
version: 1.0.0
status: active
domain: ecommerce
dataProduct: orders

description:
  purpose: Analytics, reporting, and ML features
  usage: Internal analytics only
  limitations: PII must not be exposed in downstream marts

team:
  name: data-platform-team

support:
  - channel: data-team
    tool: email
    url: mailto:data-team@company.com

servers:
  - server: production
    type: snowflake
    account: company.us-east-1
    database: ANALYTICS
    schema: CORE

schema:
  - name: orders
    physicalType: table
    description: Order event data from the ecommerce platform
    quality:
      - metric: rowCount
        mustBeGreaterThan: 0
    properties:
      - name: order_id
        logicalType: string
        description: Unique order identifier (UUID)
        primaryKey: true
        required: true
        unique: true
        classification: public

      - name: customer_id
        logicalType: string
        description: Customer identifier (UUID)
        required: true
        classification: restricted
        tags: [pii]

      - name: total_amount
        logicalType: number
        logicalTypeOptions:
          minimum: 0
          maximum: 100000
        description: Order total in USD

      - name: created_at
        logicalType: timestamp
        physicalType: timestamp
        description: Order creation timestamp
        required: true

      - name: status
        logicalType: string
        description: Current order status
        quality:
          - metric: invalidValues
            arguments:
              validValues: [pending, processing, shipped, delivered, cancelled]
            mustBe: 0

slaProperties:
  - property: latency
    value: 1
    unit: h
    element: orders.created_at
```

### Pattern 6: Automated Quality Pipeline

```python
# quality_pipeline.py
from dataclasses import dataclass
from typing import List, Dict, Any
import great_expectations as gx
from datetime import datetime, timedelta, timezone

@dataclass
class QualityResult:
    table: str
    passed: bool
    total_expectations: int
    failed_expectations: int
    details: List[Dict[str, Any]]
    timestamp: datetime

class DataQualityPipeline:
    """Orchestrate data quality checks across tables"""

    def __init__(self, context: gx.data_context.AbstractDataContext):
        self.context = context
        self.results: List[QualityResult] = []

    def validate_table(self, table: str, suite: str,
                       expectation_parameters: Dict[str, Any] | None = None) -> QualityResult:
        """Validate a single table against expectation suite"""

        validation_definition = self.context.validation_definitions.add_or_update(gx.ValidationDefinition(
            name=f"{table}_validation",
            data=self.context.data_sources.get("warehouse").get_asset(table).get_batch_definition("latest"),
            suite=self.context.suites.get(suite),
        ))
        checkpoint = self.context.checkpoints.add_or_update(gx.Checkpoint(
            name=f"{table}_validation", validation_definitions=[validation_definition],
        ))

        # Suites that use $PARAMETER values (e.g. orders_suite) need them here
        result = checkpoint.run(expectation_parameters=expectation_parameters or {})

        # Parse results
        validation_result = list(result.run_results.values())[0]
        results = validation_result.results

        failed = [r for r in results if not r.success]

        return QualityResult(
            table=table,
            passed=result.success,
            total_expectations=len(results),
            failed_expectations=len(failed),
            details=[{
                "expectation": r.expectation_config.type,
                "success": r.success,
                "observed_value": r.result.get("observed_value"),
            } for r in results],
            timestamp=datetime.now()
        )

    def run_all(self, tables: Dict[str, str],
                parameters: Dict[str, Dict[str, Any]] | None = None) -> Dict[str, QualityResult]:
        """Run validation for all tables; parameters holds suite parameter values per table"""
        results = {}
        parameters = parameters or {}

        for table, suite in tables.items():
            print(f"Validating {table}...")
            results[table] = self.validate_table(table, suite, parameters.get(table))

        return results

    def generate_report(self, results: Dict[str, QualityResult]) -> str:
        """Generate quality report"""
        report = ["# Data Quality Report", f"Generated: {datetime.now()}", ""]

        total_passed = sum(1 for r in results.values() if r.passed)
        total_tables = len(results)

        report.append(f"## Summary: {total_passed}/{total_tables} tables passed")
        report.append("")

        for table, result in results.items():
            status = "✅" if result.passed else "❌"
            report.append(f"### {status} {table}")
            report.append(f"- Expectations: {result.total_expectations}")
            report.append(f"- Failed: {result.failed_expectations}")

            if not result.passed:
                report.append("- Failed checks:")
                for detail in result.details:
                    if not detail["success"]:
                        report.append(f"  - {detail['expectation']}: {detail['observed_value']}")
            report.append("")

        return "\n".join(report)

# Usage
context = gx.get_context()
pipeline = DataQualityPipeline(context)

tables_to_validate = {
    "orders": "orders_suite",
    "customers": "customers_suite",
    "products": "products_suite",
}

now = datetime.now(timezone.utc)
suite_parameters = {
    "orders": {  # orders_suite uses $PARAMETER values (Pattern 1)
        "freshness_min": now - timedelta(days=1), "freshness_max": now,
        "min_rows": 1000, "max_rows": 10_000_000,
        "amount_mean_min": 50, "amount_mean_max": 500,
    },
}

results = pipeline.run_all(tables_to_validate, suite_parameters)
report = pipeline.generate_report(results)

# Fail pipeline if any table failed
if not all(r.passed for r in results.values()):
    print(report)
    raise ValueError("Data quality checks failed!")
```
