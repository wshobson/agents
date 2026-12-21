---
name: spark-optimization
description: Optimize Apache Spark jobs with partitioning, caching, shuffle optimization, and memory tuning. Use when improving Spark performance, debugging slow jobs, or scaling data processing pipelines.
---

# Apache Spark Optimization

Production patterns for optimizing Apache Spark jobs including partitioning strategies, memory management, shuffle optimization, and performance tuning.

## When to Use This Skill

- Optimizing slow Spark jobs
- Tuning memory and executor configuration
- Implementing efficient partitioning strategies
- Debugging Spark performance issues
- Scaling Spark pipelines for large datasets
- Reducing shuffle and data skew

## Core Concepts

### 1. Spark Execution Model

```
Driver Program
    ↓
Job (triggered by action)
    ↓
Stages (separated by shuffles)
    ↓
Tasks (one per partition)
```

### 2. Key Performance Factors

| Factor            | Impact                | Solution                      |
| ----------------- | --------------------- | ----------------------------- |
| **Shuffle**       | Network I/O, disk I/O | Minimize wide transformations |
| **Data Skew**     | Uneven task duration  | Salting, broadcast joins      |
| **Serialization** | CPU overhead          | DataFrame/SQL: columnar formats, avoid Python UDFs; Kryo only helps RDD code |
| **Memory**        | GC pressure, spills   | Tune executor memory          |
| **Partitions**    | Parallelism           | Right-size partitions         |

### 3. Spark 4 Behavior to Plan For

- **ANSI mode is on by default** (`spark.sql.ansi.enabled=true` since 4.0): invalid casts, integer overflow and division by zero raise errors instead of returning NULL. Use `try_cast`, `try_divide`, `try_add` where bad input is expected, rather than disabling ANSI globally.
- **Python function cost order**: built-in functions < pandas UDFs / Arrow-optimized Python UDFs (`@udf(useArrow=True)`) < plain row-at-a-time Python UDFs. Reach for a UDF only when no built-in exists.
- **Spark Connect** clients have the DataFrame/SQL API only: no `sparkContext`, RDD API or `_jsc`. Code that must run under Connect should stay on DataFrame APIs and read metrics from the Spark UI or REST API.

## Quick Start

```python
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

# Create optimized Spark session
# AQE (adaptive.enabled, coalescePartitions, skewJoin) is on by default since Spark 3.2,
# so it needs no config. KryoSerializer only affects RDD/shuffle of JVM objects,
# not DataFrame/SQL (Tungsten binary format), so it is left out here.
spark = (SparkSession.builder
    .appName("OptimizedJob")
    .config("spark.sql.shuffle.partitions", "200")  # starting point; AQE coalesces it
    .getOrCreate())

# Read with optimized settings
df = (spark.read
    .format("parquet")
    .option("mergeSchema", "false")
    .load("s3://bucket/data/"))

# Efficient transformations
result = (df
    .filter(F.col("date") >= "2024-01-01")
    .select("id", "amount", "category")
    .groupBy("category")
    .agg(F.sum("amount").alias("total")))

result.write.mode("overwrite").parquet("s3://bucket/output/")
```

## Detailed patterns and worked examples

Detailed pattern documentation lives in `references/details.md`. Read that file when the navigation tier above is insufficient.

## Best Practices

### Do's

- **Keep AQE on** - Default since Spark 3.2; check nobody disabled it
- **Use Parquet/Delta** - Columnar formats with compression
- **Broadcast small tables** - Avoid shuffle for small joins
- **Monitor Spark UI** - Check for skew, spills, GC
- **Right-size task partitions** - ~128MB - 256MB of data per in-memory (task) partition; output file size and Parquet row-group size are separate knobs

### Don'ts

- **Don't collect large data** - Keep data distributed
- **Don't use UDFs unnecessarily** - Use built-in functions
- **Don't over-cache** - Memory is limited
- **Don't ignore data skew** - It dominates job time
- **Don't use `.count()` for existence** - Use `.take(1)` or `.isEmpty()`
