# dbt-transformation-patterns — detailed patterns and worked examples

## Patterns

### Pattern 1: Source Definitions

```yaml
# models/staging/stripe/_stripe__sources.yml
version: 2

sources:
  - name: stripe
    description: Raw Stripe data loaded via Fivetran
    database: raw
    schema: stripe
    loader: fivetran
    loaded_at_field: _fivetran_synced
    freshness:
      warn_after: { count: 12, period: hour }
      error_after: { count: 24, period: hour }
    tables:
      - name: customers
        description: Stripe customer records
        columns:
          - name: id
            description: Primary key
            data_tests:
              - unique
              - not_null
          - name: email
            description: Customer email
          - name: created
            description: Account creation timestamp

      - name: payments
        description: Stripe payment transactions
        columns:
          - name: id
            data_tests:
              - unique
              - not_null
          - name: customer_id
            data_tests:
              - not_null
              - relationships:
                  arguments:
                    to: source('stripe', 'customers')
                    field: id
```

### Pattern 2: Staging Models

```sql
-- models/staging/stripe/stg_stripe__customers.sql
with source as (
    select * from {{ source('stripe', 'customers') }}
),

renamed as (
    select
        -- ids
        id as customer_id,

        -- strings
        lower(email) as email,
        name as customer_name,

        -- timestamps
        created as created_at,

        -- metadata
        _fivetran_synced as _loaded_at

    from source
)

select * from renamed
```

```sql
-- models/staging/stripe/stg_stripe__payments.sql
-- Staging stays a view (dbt_project.yml): no joins, no incremental logic.
-- Incremental loads belong in intermediate/mart models (see fct_orders).
with source as (
    select * from {{ source('stripe', 'payments') }}
),

renamed as (
    select
        -- ids
        id as payment_id,
        customer_id,
        invoice_id,

        -- amounts (convert cents to dollars)
        amount / 100.0 as amount,
        amount_refunded / 100.0 as amount_refunded,

        -- status
        status as payment_status,

        -- timestamps
        created as created_at,

        -- metadata
        _fivetran_synced as _loaded_at

    from source
)

select * from renamed
```

### Pattern 3: Intermediate Models

```sql
-- models/intermediate/finance/int_payments_pivoted_to_customer.sql
with payments as (
    select * from {{ ref('stg_stripe__payments') }}
),

customers as (
    select * from {{ ref('stg_stripe__customers') }}
),

payment_summary as (
    select
        customer_id,
        count(*) as total_payments,
        count(case when payment_status = 'succeeded' then 1 end) as successful_payments,
        sum(case when payment_status = 'succeeded' then amount else 0 end) as total_amount_paid,
        min(created_at) as first_payment_at,
        max(created_at) as last_payment_at
    from payments
    group by customer_id
)

select
    customers.customer_id,
    customers.email,
    customers.created_at as customer_created_at,
    coalesce(payment_summary.total_payments, 0) as total_payments,
    coalesce(payment_summary.successful_payments, 0) as successful_payments,
    coalesce(payment_summary.total_amount_paid, 0) as lifetime_value,
    payment_summary.first_payment_at,
    payment_summary.last_payment_at

from customers
left join payment_summary using (customer_id)
```

### Pattern 4: Mart Models (Dimensions and Facts)

```sql
-- models/marts/core/dim_customers.sql
{{
    config(
        materialized='table'
    )
}}

with customers as (
    select * from {{ ref('int_payments_pivoted_to_customer') }}
),

orders as (
    select * from {{ ref('stg_shopify__orders') }}
),

-- Stripe and Shopify use different customer id spaces: never join them on
-- customer_id directly. int_customer_xref maps one to the other (for example
-- on normalized email) with columns stripe_customer_id, shopify_customer_id.
customer_xref as (
    select * from {{ ref('int_customer_xref') }}
),

order_summary as (
    select
        customer_xref.stripe_customer_id as customer_id,
        count(*) as total_orders,
        sum(orders.total_price) as total_order_value,
        min(orders.created_at) as first_order_at,
        max(orders.created_at) as last_order_at
    from orders
    inner join customer_xref
        on orders.customer_id = customer_xref.shopify_customer_id
    group by customer_xref.stripe_customer_id
),

final as (
    select
        -- surrogate key
        {{ dbt_utils.generate_surrogate_key(['customers.customer_id']) }} as customer_key,

        -- natural key
        customers.customer_id,

        -- attributes
        customers.email,
        customers.customer_created_at,

        -- payment metrics
        customers.total_payments,
        customers.successful_payments,
        customers.lifetime_value,
        customers.first_payment_at,
        customers.last_payment_at,

        -- order metrics
        coalesce(order_summary.total_orders, 0) as total_orders,
        coalesce(order_summary.total_order_value, 0) as total_order_value,
        order_summary.first_order_at,
        order_summary.last_order_at,

        -- calculated fields
        case
            when customers.lifetime_value >= 1000 then 'high'
            when customers.lifetime_value >= 100 then 'medium'
            else 'low'
        end as customer_tier,

        -- timestamps
        current_timestamp as _loaded_at

    from customers
    left join order_summary using (customer_id)
)

select * from final
```

```sql
-- models/marts/core/fct_orders.sql
{{
    config(
        materialized='incremental',
        unique_key='order_id',
        incremental_strategy='merge'
    )
}}

with orders as (
    select * from {{ ref('stg_shopify__orders') }}

    {% if is_incremental() %}
    -- >= re-reads rows that share the watermark; the merge on unique_key dedups them
    where updated_at >= (select max(updated_at) from {{ this }})
    {% endif %}
),

customer_xref as (
    select * from {{ ref('int_customer_xref') }}
),

customers as (
    select * from {{ ref('dim_customers') }}
),

final as (
    select
        -- keys
        orders.order_id,
        customers.customer_key,
        orders.customer_id as shopify_customer_id,

        -- dimensions
        orders.order_status,
        orders.fulfillment_status,
        orders.payment_status,

        -- measures
        orders.subtotal,
        orders.tax,
        orders.shipping,
        orders.total_price,
        orders.total_discount,
        orders.item_count,

        -- timestamps
        orders.created_at,
        orders.updated_at,
        orders.fulfilled_at,

        -- metadata
        current_timestamp as _loaded_at

    from orders
    left join customer_xref
        on orders.customer_id = customer_xref.shopify_customer_id
    left join customers
        on customer_xref.stripe_customer_id = customers.customer_id
)

select * from final
```

### Pattern 5: Testing and Documentation

```yaml
# models/marts/core/_core__models.yml
# Generic test arguments go under `arguments:` (dbt 1.10.5+ warns otherwise;
# dbt-autofix rewrites older files)
version: 2

models:
  - name: dim_customers
    description: Customer dimension with payment and order metrics
    columns:
      - name: customer_key
        description: Surrogate key for the customer dimension
        data_tests:
          - unique
          - not_null

      - name: customer_id
        description: Natural key from source system
        data_tests:
          - unique
          - not_null

      - name: email
        description: Customer email address
        data_tests:
          - not_null

      - name: customer_tier
        description: Customer value tier based on lifetime value
        data_tests:
          - accepted_values:
              arguments:
                values: ["high", "medium", "low"]

      - name: lifetime_value
        description: Total amount paid by customer
        data_tests:
          - dbt_utils.expression_is_true:
              arguments:
                expression: ">= 0"

  - name: fct_orders
    description: Order fact table with all order transactions
    data_tests:
      - dbt_utils.recency:
          arguments:
            datepart: day
            field: created_at
            interval: 1
    columns:
      - name: order_id
        data_tests:
          - unique
          - not_null
      - name: customer_key
        data_tests:
          - not_null
          - relationships:
              arguments:
                to: ref('dim_customers')
                field: customer_key
```

### Pattern 6: Macros and DRY Code

```sql
-- macros/cents_to_dollars.sql
{% macro cents_to_dollars(column_name, precision=2) %}
    round({{ column_name }} / 100.0, {{ precision }})
{% endmacro %}

-- macros/generate_schema_name.sql
-- The built-in default already builds <target_schema>_<custom_schema>; override it
-- only to change that. Common case: plain custom schema in prod, prefixed elsewhere
-- (generate_schema_name_for_env checks target.name == 'prod').
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ generate_schema_name_for_env(custom_schema_name, node) }}
{%- endmacro %}

-- macros/limit_data_in_dev.sql
-- Returns a predicate (not a WHERE clause) using cross-database macros
{% macro limit_data_in_dev(column_name, days=3) %}
    {% if target.name == 'dev' %}
        {{ column_name }} >= {{ dbt.dateadd('day', -days, dbt.current_timestamp()) }}
    {% else %}
        true
    {% endif %}
{% endmacro %}

-- Usage in model
select * from {{ ref('stg_stripe__payments') }}
where {{ limit_data_in_dev('created_at') }}
-- Built-in alternatives: `dbt run --empty` (schema-only, 1.8+) and
-- `dbt run --sample="3 days"` (1.10+, filters refs that set event_time)
```

### Pattern 7: Incremental Strategies

```sql
-- Delete+Insert
{{
    config(
        materialized='incremental',
        unique_key='id',
        incremental_strategy='delete+insert'
    )
}}

-- Merge (best for late-arriving data)
{{
    config(
        materialized='incremental',
        unique_key='id',
        incremental_strategy='merge',
        merge_update_columns=['status', 'amount', 'updated_at']
    )
}}

-- Microbatch (dbt 1.9+): one query per event_time batch; failed batches retry alone.
-- No is_incremental() filter: dbt filters this model and any upstream ref that
-- also sets event_time. Backfill: dbt run --event-time-start 2024-06-01 --event-time-end 2024-06-08
{{
    config(
        materialized='incremental',
        incremental_strategy='microbatch',
        event_time='created_at',
        begin='2024-01-01',
        batch_size='day',
        lookback=3
    )
}}

-- Insert Overwrite (partition-based) -- BigQuery adapter
{{
    config(
        materialized='incremental',
        incremental_strategy='insert_overwrite',
        partition_by={
            "field": "created_date",
            "data_type": "date",
            "granularity": "day"
        }
    )
}}

select
    *,
    date(created_at) as created_date
from {{ ref('stg_events') }}

{% if is_incremental() %}
where date(created_at) >= date_sub(current_date(), interval 3 day)
{% endif %}
```

### Pattern 8: Unit Tests, Contracts and Versions

Data tests check the data a model produced; unit tests (dbt 1.8+) check the
model's logic on fixed input rows, so they run in CI before any real data is built.

```yaml
# models/marts/core/_core__unit_tests.yml
unit_tests:
  - name: test_customer_tier_thresholds
    model: dim_customers
    given:
      - input: ref('int_payments_pivoted_to_customer')
        rows:
          - {customer_id: "c1", lifetime_value: 1000}
          - {customer_id: "c2", lifetime_value: 99}
      - input: ref('stg_shopify__orders')
        rows: []
      - input: ref('int_customer_xref')
        rows: []
    expect:
      rows:
        - {customer_id: "c1", customer_tier: "high"}
        - {customer_id: "c2", customer_tier: "low"}
```

A model contract makes the build fail when a public model's columns or types
drift. An enforced contract must list every column with its `data_type`.
Model versions let a breaking change ship next to the old shape until consumers move.

```yaml
# dim_customers entry in models/marts/core/_core__models.yml
models:
  - name: dim_customers
    config:
      contract:
        enforced: true
    columns:
      - name: customer_key
        data_type: varchar
        constraints:
          - type: not_null
      - name: customer_id
        data_type: varchar
      # ...every other column, each with data_type
    latest_version: 2
    versions:
      - v: 2
      - v: 1
        deprecation_date: 2027-06-30
        columns:
          - include: all
            exclude: [customer_tier]
```

Slim CI builds only what changed, reading unchanged parents from production:

```bash
dbt build --select state:modified+ --defer --state prod-artifacts/
dbt clone --select state:modified+ --state prod-artifacts/  # zero-copy clones where supported
```

## dbt Commands

```bash
# Development
dbt run                          # Run all models
dbt run --select staging         # Run staging models only
dbt run --select +fct_orders     # Run fct_orders and its upstream
dbt run --select fct_orders+     # Run fct_orders and its downstream
dbt run --full-refresh           # Rebuild incremental models

# Testing
dbt test                         # Run all tests
dbt test --select "stg_stripe__*"  # Test models matching a name pattern
dbt build                        # Run + test in DAG order

# Documentation
dbt docs generate                # Generate docs
dbt docs serve                   # Serve docs locally

# Debugging
dbt compile                      # Compile SQL without running
dbt debug                        # Test connection
dbt ls --select tag:critical     # List models by tag
```
