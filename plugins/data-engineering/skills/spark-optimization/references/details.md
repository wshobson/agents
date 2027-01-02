# spark-optimization — detailed patterns and worked examples

## Patterns

### Pattern 1: Optimal Partitioning

```python
# Calculate optimal in-memory (task) partition count. Not the same as
# directory partitions from partitionBy(), output file size or Parquet row-group size.
def calculate_partitions(data_size_gb: float, partition_size_mb: int = 128) -> int:
    """
    Optimal in-memory partition size: 128MB - 256MB of data per task
    Too few: Under-utilization, memory pressure
    Too many: Task scheduling overhead
    """
    return max(int(data_size_gb * 1024 / partition_size_mb), 1)

# Repartition for even distribution
df_repartitioned = df.repartition(200, "partition_key")

# Coalesce to reduce partitions (no shuffle)
df_coalesced = df.coalesce(100)

# Partition pruning with predicate pushdown
df = (spark.read.parquet("s3://bucket/data/")
    .filter(F.col("date") == "2024-01-01"))  # Spark pushes this down

# Write with directory (Hive-style) partitioning for future queries; keep it
# low-cardinality, or each directory gets many small files.
# partitionOverwriteMode defaults to "static": mode("overwrite") on a partitioned
# path then deletes every partition, not only the ones in df. Use "dynamic" to
# replace only the partitions present in df (or Delta replaceWhere /
# Iceberg overwritePartitions() on table formats).
spark.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
(df.write
    .partitionBy("year", "month", "day")
    .mode("overwrite")
    .parquet("s3://bucket/partitioned_output/"))
```

### Pattern 2: Join Optimization

```python
from pyspark.sql import functions as F
from pyspark.sql.types import *

# 1. Broadcast Join - Small table joins
# Best when: One side < 10MB (configurable)
small_df = spark.read.parquet("s3://bucket/small_table/")  # < 10MB
large_df = spark.read.parquet("s3://bucket/large_table/")  # TBs

# Explicit broadcast hint
result = large_df.join(
    F.broadcast(small_df),
    on="key",
    how="left"
)

# 2. Sort-Merge Join - Default for large tables
# Requires shuffle, but handles any size
result = large_df1.join(large_df2, on="key", how="inner")

# 3. Bucket Join - legacy Hive/Spark bucketing, no shuffle at join time
# Modern default: Iceberg bucket() partitioning + storage-partitioned join
# (spark.sql.sources.v2.bucketing.enabled) or Delta liquid clustering.
# Use bucketBy only for plain Spark/Hive tables; both sides need the same bucket count.
# Write bucketed tables
(df.write
    .bucketBy(200, "customer_id")
    .sortBy("customer_id")
    .mode("overwrite")
    .saveAsTable("bucketed_orders"))

# Join bucketed tables (no shuffle!)
orders = spark.table("bucketed_orders")
customers = spark.table("bucketed_customers")  # Same bucket count
result = orders.join(customers, on="customer_id")

# 4. Skew Join Handling
# AQE skew join is on by default (Spark 3.2+); the values below are the defaults,
# lower them to split skewed partitions more aggressively
spark.conf.set("spark.sql.adaptive.skewJoin.skewedPartitionFactor", "5")
spark.conf.set("spark.sql.adaptive.skewJoin.skewedPartitionThresholdInBytes", "256MB")

# Manual salting for severe skew
def salt_join(df_skewed, df_other, key_col, num_salts=10):
    """Add salt to distribute skewed keys"""
    # Add salt to skewed side
    df_salted = df_skewed.withColumn(
        "salt",
        (F.rand() * num_salts).cast("int")
    ).withColumn(
        "salted_key",
        F.concat(F.col(key_col), F.lit("_"), F.col("salt"))
    )

    # Explode other side with all salts
    df_exploded = df_other.crossJoin(
        spark.range(num_salts).withColumnRenamed("id", "salt")
    ).withColumn(
        "salted_key",
        F.concat(F.col(key_col), F.lit("_"), F.col("salt"))
    )

    # Join on salted key; drop the other side's copies of key_col and salt,
    # or later references to them are ambiguous
    return (df_salted
        .join(df_exploded.drop(key_col, "salt"), on="salted_key", how="inner")
        .drop("salted_key", "salt"))
# Try AQE skew join first; manual salting is rarely needed with it on.
```

### Pattern 3: Caching and Persistence

```python
from pyspark import StorageLevel

# Cache when reusing DataFrame multiple times
df = spark.read.parquet("s3://bucket/data/")
df_filtered = df.filter(F.col("status") == "active")

# Cache with the default level (MEMORY_AND_DISK); use one of cache()/persist(), not both
df_filtered.cache()
# Or with a specific storage level instead:
# df_filtered.persist(StorageLevel.DISK_ONLY)

# Use in multiple actions: the first action fills the cache, later ones reuse it.
# Transformations alone are lazy and never touch the cache.
df_filtered.groupBy("category").count().write.mode("overwrite").parquet("s3://bucket/by_category/")
df_filtered.groupBy("region").sum("amount").write.mode("overwrite").parquet("s3://bucket/by_region/")

# Unpersist only after the last action that reads it
df_filtered.unpersist()

# Storage levels explained:
# MEMORY_ONLY - Fast, but may not fit
# MEMORY_AND_DISK - Spills to disk if needed (recommended)
# (PySpark always stores data serialized, so there are no *_SER levels)
# DISK_ONLY - When memory is tight
# OFF_HEAP - Tungsten off-heap memory

# Checkpoint for complex lineage
# sparkContext is classic mode only, it does not exist under Spark Connect
spark.sparkContext.setCheckpointDir("s3://bucket/checkpoints/")
df_complex = (df
    .join(other_df, "key")
    .groupBy("category")
    .agg(F.sum("amount")))
df_complex = df_complex.checkpoint()  # Returns a new DataFrame; breaks lineage, materializes
```

### Pattern 4: Memory Tuning

```python
# Executor memory configuration
# spark-submit --executor-memory 8g --executor-cores 4

# Memory breakdown (8GB executor heap; 300MB is reserved first, so 7.7GB usable):
# - spark.memory.fraction = 0.6 (60% of 7.7GB = ~4.6GB for execution + storage)
#   - spark.memory.storageFraction = 0.5 (50% of 4.6GB = ~2.3GB protected for cache)
#   - Remaining ~2.3GB for execution (shuffles, joins, sorts)
# - 40% = ~3.1GB for user data structures and internal metadata

spark = (SparkSession.builder
    .config("spark.executor.memory", "8g")
    .config("spark.executor.memoryOverhead", "2g")  # For non-JVM memory
    .config("spark.memory.fraction", "0.6")
    .config("spark.memory.storageFraction", "0.5")
    .config("spark.sql.shuffle.partitions", "200")
    # Broadcast size limit (default 10MB). Raise with care: the size estimate is
    # often the compressed on-disk size, so an underestimate can OOM the driver
    # or executors. Prefer explicit F.broadcast() hints on tables you know are small.
    .config("spark.sql.autoBroadcastJoinThreshold", "50MB")
    # Max bytes per input split when reading files (read-side task partition size;
    # does not affect shuffles or output file size)
    .config("spark.sql.files.maxPartitionBytes", "128MB")
    .getOrCreate())

# Monitor memory usage (classic mode only: _jsc/sparkContext are unavailable under
# Spark Connect; use the Spark UI or REST API /api/v1/applications/<app>/executors there)
def print_memory_usage(spark):
    """Print current memory usage"""
    sc = spark.sparkContext
    for executor in sc._jsc.sc().getExecutorMemoryStatus().keySet().toArray():
        mem_status = sc._jsc.sc().getExecutorMemoryStatus().get(executor)
        total = mem_status._1() / (1024**3)
        free = mem_status._2() / (1024**3)
        print(f"{executor}: {total:.2f}GB total, {free:.2f}GB free")
```

### Pattern 5: Shuffle Optimization

```python
# Reduce shuffle data size
# With AQE, spark.sql.adaptive.coalescePartitions.enabled sizes shuffle partitions;
# shuffle.partitions="auto" is Databricks-only and fails on Apache Spark.
# Shuffle compression (spark.shuffle.compress, spark.shuffle.spill.compress) is on
# by default. These are Spark core configs: set them at submit time or in the
# session builder. spark.conf.set() on a core config raises AnalysisException
# ("Cannot modify the value of a Spark config") since Spark 3.0.

# groupBy().agg() already aggregates map-side (partial HashAggregate) before the
# shuffle; a manual two-step groupBy only adds a second shuffle.

# Exact vs approximate distinct count: both shuffle. approx_count_distinct ships
# small HyperLogLog++ sketches instead of distinct values: faster, at the cost of
# accuracy (rsd = max relative standard deviation, default 0.05)
distinct_count = df.select("category").distinct().count()
approx_count = df.select(F.approx_count_distinct("category", rsd=0.05)).collect()[0][0]

# Use coalesce instead of repartition when reducing partitions
df_reduced = df.coalesce(10)  # No shuffle, but it also lowers upstream parallelism

# Shuffle/IO codec: lz4 is already the default (spark.io.compression.codec).
# Core config, so set it at submit time, e.g. --conf spark.io.compression.codec=zstd
```

### Pattern 6: Data Format Optimization

```python
# Parquet optimizations
(df.write
    .option("compression", "snappy")  # Fast compression
    .option("parquet.block.size", 128 * 1024 * 1024)  # row-group size inside each file
    .parquet("s3://bucket/output/"))
# Output file size is set by the data per write task (repartition before write,
# spark.sql.files.maxRecordsPerFile), not by parquet.block.size

# Column pruning - only read needed columns
df = (spark.read.parquet("s3://bucket/data/")
    .select("id", "amount", "date"))  # Spark only reads these columns

# Predicate pushdown - filter at storage level
df = (spark.read.parquet("s3://bucket/partitioned/year=2024/")
    .filter(F.col("status") == "active"))  # Pushed to Parquet reader

# Delta Lake optimizations (Delta 3.1+). optimizeWrite is a writer option;
# auto compaction is a table property or session config, not a writer option
(df.write
    .format("delta")
    .option("optimizeWrite", "true")  # Bin-packing
    .mode("overwrite")
    .save("s3://bucket/delta_table/"))
spark.sql("""
    ALTER TABLE delta.`s3://bucket/delta_table/`
    SET TBLPROPERTIES ('delta.autoOptimize.autoCompact' = 'true')
""")

# Data clustering for multi-column filters. Modern default: Delta liquid
# clustering, clustered on write and by OPTIMIZE. It cannot be combined with
# Hive-style partitioning. ALTER TABLE ... CLUSTER BY on an existing table needs
# Delta 3.3+ and an unpartitioned table (before 3.3: CREATE TABLE ... CLUSTER BY)
spark.sql("ALTER TABLE orders CLUSTER BY (customer_id, date)")
spark.sql("OPTIMIZE orders FULL")  # once after enabling: reclusters existing data (Delta 3.3+); plain OPTIMIZE afterwards
# Iceberg equivalent: ALTER TABLE ... WRITE ORDERED BY customer_id, date
# (plus rewrite_data_files with a sort/zorder strategy for existing files)

# Legacy: Z-ordering, for Delta tables without liquid clustering
spark.sql("""
    OPTIMIZE delta.`s3://bucket/delta_table/`
    ZORDER BY (customer_id, date)
""")
```

### Pattern 7: Monitoring and Debugging

```python
# Whole-stage code generation (a performance feature, not metrics; on by default).
# Its effect shows as "*(n)" / WholeStageCodegen nodes in explain(mode="codegen").
spark.conf.set("spark.sql.codegen.wholeStage", "true")
# Arrow for toPandas()/pandas UDF transfer (also not a metrics setting)
spark.conf.set("spark.sql.execution.arrow.pyspark.enabled", "true")

# Explain query plan
df.explain(mode="extended")
# Modes: simple, extended, codegen, cost, formatted

# Optimized logical plan with size/row-count statistics
df.explain(mode="cost")

# Monitor task metrics
def analyze_stage_metrics(spark):
    """Analyze recent stage metrics (classic mode only, not under Spark Connect)"""
    status_tracker = spark.sparkContext.statusTracker()

    for stage_id in status_tracker.getActiveStageIds():
        stage_info = status_tracker.getStageInfo(stage_id)
        print(f"Stage {stage_id}:")
        print(f"  Tasks: {stage_info.numTasks}")
        print(f"  Completed: {stage_info.numCompletedTasks}")
        print(f"  Failed: {stage_info.numFailedTasks}")

# Identify data skew
def check_partition_skew(df):
    """Check for partition skew"""
    partition_counts = (df
        .withColumn("partition_id", F.spark_partition_id())
        .groupBy("partition_id")
        .count()
        .orderBy(F.desc("count")))

    partition_counts.show(20)

    stats = partition_counts.select(
        F.min("count").alias("min"),
        F.max("count").alias("max"),
        F.avg("count").alias("avg"),
        F.stddev("count").alias("stddev")
    ).collect()[0]

    skew_ratio = stats["max"] / stats["avg"]
    print(f"Skew ratio: {skew_ratio:.2f}x (>2x indicates skew)")
```

## Configuration Cheat Sheet

```python
# Production configuration template
spark_configs = {
    # Adaptive Query Execution (AQE): enabled, coalescePartitions and skewJoin are
    # all default "true" since Spark 3.2; set them only to undo an override

    # Memory
    "spark.executor.memory": "8g",
    "spark.executor.memoryOverhead": "2g",
    "spark.memory.fraction": "0.6",
    "spark.memory.storageFraction": "0.5",

    # Parallelism
    "spark.sql.shuffle.partitions": "200",
    # spark.default.parallelism and spark.serializer=KryoSerializer only affect
    # RDD code; DataFrame/SQL jobs ignore them

    # Arrow for toPandas()/pandas UDFs
    "spark.sql.execution.arrow.pyspark.enabled": "true",

    # Compression
    "spark.io.compression.codec": "lz4",
    "spark.shuffle.compress": "true",

    # Broadcast
    "spark.sql.autoBroadcastJoinThreshold": "50MB",

    # File reading: max bytes per input split (read-side task partition)
    "spark.sql.files.maxPartitionBytes": "128MB",
    "spark.sql.files.openCostInBytes": "4MB",
}
```
