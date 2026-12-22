# projection-patterns — templates and worked examples

## Templates

### Template 1: Basic Projector

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, Any, Callable, List
import asyncio
import asyncpg

@dataclass
class Event:
    stream_id: str
    event_type: str
    data: dict
    version: int
    global_position: int


class Projection(ABC):
    """Base class for projections."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique projection name for checkpointing."""
        pass

    @abstractmethod
    def handles(self) -> List[str]:
        """List of event types this projection handles."""
        pass

    @abstractmethod
    async def apply(self, event: Event) -> None:
        """Apply event to the read model."""
        pass

    @abstractmethod
    async def reset(self) -> None:
        """Clear read model state before a full rebuild."""
        pass


class Projector:
    """Runs projections from event store."""

    def __init__(self, event_store, checkpoint_store):
        self.event_store = event_store
        self.checkpoint_store = checkpoint_store
        self.projections: List[Projection] = []
        self._locks: Dict[str, asyncio.Lock] = {}

    def _lock_for(self, projection: Projection) -> asyncio.Lock:
        # Single-process lock only; use an external or database lock across processes.
        return self._locks.setdefault(projection.name, asyncio.Lock())

    def register(self, projection: Projection):
        self.projections.append(projection)

    async def run(self, batch_size: int = 100):
        """Run all projections continuously."""
        while True:
            for projection in self.projections:
                lock = self._lock_for(projection)
                if lock.locked():
                    continue
                async with lock:
                    await self._run_projection(projection, batch_size)
            await asyncio.sleep(0.1)

    async def _run_projection(self, projection: Projection, batch_size: int) -> int:
        checkpoint = await self.checkpoint_store.get(projection.name)
        position = checkpoint if checkpoint is not None else 0

        events = await self.event_store.read_all(position, batch_size)

        for event in events:
            if event.event_type in projection.handles():
                await projection.apply(event)

            await self.checkpoint_store.save(
                projection.name,
                event.global_position
            )

        return len(events)

    async def rebuild(self, projection: Projection, batch_size: int = 1000):
        """Rebuild a projection from scratch."""
        if batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")

        # Reset before deleting the checkpoint so a failed reset cannot trigger a replay
        # from position 0 on top of stale data. If checkpoint deletion fails after reset,
        # retry rebuild(), or run both atomically in a single transaction where supported.
        async with self._lock_for(projection):
            await projection.reset()
            await self.checkpoint_store.delete(projection.name)
            while await self._run_projection(projection, batch_size=batch_size) > 0:
                pass
```

> **Idempotency note:** Because `_run_projection` runs `projection.apply(event)` and `checkpoint_store.save(...)` as separate writes, Templates 2, 4, and 5 guard each row write with a per-row `last_position` column when consuming events in `global_position` order. For multi-event or out-of-order scenarios, persist the read-model update and checkpoint in the same database transaction. Required schema constraints:
> - Read-model tables using the guard must define `last_position BIGINT NOT NULL DEFAULT 0` (if `NULL` is allowed, `last_position < $n` evaluates to unknown and skips all updates).
> - Required primary/unique keys for `ON CONFLICT` targets: `order_summaries(order_id)`, `daily_sales(date)`, `customers(customer_id)`, `customer_activity_summary(customer_id)`, and `customer_order_history(order_id)`.
>
> For crash-safe rebuilds in production, execute `reset` and checkpoint deletion in the same database transaction when possible, or persist a rebuild marker before resetting across separate stores so recovery completes the full rebuild before normal processing resumes.

### Template 2: Order Summary Projection

```python
class OrderSummaryProjection(Projection):
    """Projects order events to a summary read model."""

    def __init__(self, db_pool: asyncpg.Pool):
        self.pool = db_pool

    @property
    def name(self) -> str:
        return "order_summary"

    def handles(self) -> List[str]:
        return [
            "OrderCreated",
            "OrderItemAdded",
            "OrderItemRemoved",
            "OrderShipped",
            "OrderCompleted",
            "OrderCancelled"
        ]

    async def reset(self) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute("TRUNCATE TABLE order_summaries")

    async def apply(self, event: Event) -> None:
        handlers = {
            "OrderCreated": self._handle_created,
            "OrderItemAdded": self._handle_item_added,
            "OrderItemRemoved": self._handle_item_removed,
            "OrderShipped": self._handle_shipped,
            "OrderCompleted": self._handle_completed,
            "OrderCancelled": self._handle_cancelled,
        }

        handler = handlers.get(event.event_type)
        if handler:
            await handler(event)

    async def _handle_created(self, event: Event):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO order_summaries
                (order_id, customer_id, status, total_amount, item_count, created_at, last_position)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                ON CONFLICT (order_id) DO NOTHING
                """,
                event.data['order_id'],
                event.data['customer_id'],
                'pending',
                0,
                0,
                event.data['created_at'],
                event.global_position
            )

    async def _handle_item_added(self, event: Event):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE order_summaries
                SET total_amount = total_amount + $2,
                    item_count = item_count + 1,
                    last_position = $3,
                    updated_at = NOW()
                WHERE order_id = $1 AND last_position < $3
                """,
                event.data['order_id'],
                event.data['price'] * event.data['quantity'],
                event.global_position
            )

    async def _handle_item_removed(self, event: Event):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE order_summaries
                SET total_amount = total_amount - $2,
                    item_count = item_count - 1,
                    last_position = $3,
                    updated_at = NOW()
                WHERE order_id = $1 AND last_position < $3
                """,
                event.data['order_id'],
                event.data['price'] * event.data['quantity'],
                event.global_position
            )

    async def _handle_shipped(self, event: Event):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE order_summaries
                SET status = 'shipped',
                    shipped_at = $2,
                    last_position = $3,
                    updated_at = NOW()
                WHERE order_id = $1 AND last_position < $3
                """,
                event.data['order_id'],
                event.data['shipped_at'],
                event.global_position
            )

    async def _handle_completed(self, event: Event):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE order_summaries
                SET status = 'completed',
                    completed_at = $2,
                    last_position = $3,
                    updated_at = NOW()
                WHERE order_id = $1 AND last_position < $3
                """,
                event.data['order_id'],
                event.data['completed_at'],
                event.global_position
            )

    async def _handle_cancelled(self, event: Event):
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE order_summaries
                SET status = 'cancelled',
                    cancelled_at = $2,
                    cancellation_reason = $3,
                    last_position = $4,
                    updated_at = NOW()
                WHERE order_id = $1 AND last_position < $4
                """,
                event.data['order_id'],
                event.data['cancelled_at'],
                event.data.get('reason'),
                event.global_position
            )
```

### Template 3: Elasticsearch Search Projection

```python
from elasticsearch import AsyncElasticsearch

class ProductSearchProjection(Projection):
    """Projects product events to Elasticsearch for full-text search."""

    def __init__(self, es_client: AsyncElasticsearch):
        self.es = es_client
        self.index = "products"

    @property
    def name(self) -> str:
        return "product_search"

    def handles(self) -> List[str]:
        return [
            "ProductCreated",
            "ProductUpdated",
            "ProductPriceChanged",
            "ProductDeleted"
        ]

    async def reset(self) -> None:
        if await self.es.indices.exists(index=self.index):
            await self.es.indices.refresh(index=self.index)
            result = await self.es.delete_by_query(
                index=self.index,
                query={"match_all": {}},
                refresh=True,
            )
            if result.get("timed_out") or result.get("failures"):
                raise RuntimeError(f"Failed to clear index {self.index}: {result}")
        else:
            await self.es.indices.create(index=self.index)

    async def apply(self, event: Event) -> None:
        if event.event_type == "ProductCreated":
            await self.es.index(
                index=self.index,
                id=event.data['product_id'],
                document={
                    'name': event.data['name'],
                    'description': event.data['description'],
                    'category': event.data['category'],
                    'price': event.data['price'],
                    'tags': event.data.get('tags', []),
                    'created_at': event.data['created_at']
                }
            )

        elif event.event_type == "ProductUpdated":
            await self.es.update(
                index=self.index,
                id=event.data['product_id'],
                doc={
                    'name': event.data['name'],
                    'description': event.data['description'],
                    'category': event.data['category'],
                    'tags': event.data.get('tags', []),
                    'updated_at': event.data['updated_at']
                }
            )

        elif event.event_type == "ProductPriceChanged":
            await self.es.update(
                index=self.index,
                id=event.data['product_id'],
                doc={
                    'price': event.data['new_price'],
                    'price_updated_at': event.data['changed_at']
                }
            )

        elif event.event_type == "ProductDeleted":
            await self.es.options(ignore_status=[404]).delete(
                index=self.index,
                id=event.data['product_id']
            )
```

### Template 4: Aggregating Projection

```python
class DailySalesProjection(Projection):
    """Aggregates sales data by day for reporting.

    When consuming events in `global_position` order, each row's `last_position`
    guard prevents duplicate aggregation on replay. For multi-event or
    out-of-order cases, run `apply()` and the checkpoint update in the same
    database transaction instead.
    """

    def __init__(self, db_pool: asyncpg.Pool):
        self.pool = db_pool

    @property
    def name(self) -> str:
        return "daily_sales"

    def handles(self) -> List[str]:
        return ["OrderCompleted", "OrderRefunded"]

    async def reset(self) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute("TRUNCATE TABLE daily_sales")

    async def apply(self, event: Event) -> None:
        if event.event_type == "OrderCompleted":
            await self._increment_sales(event)
        elif event.event_type == "OrderRefunded":
            await self._decrement_sales(event)

    async def _increment_sales(self, event: Event):
        date = event.data['completed_at'][:10]  # YYYY-MM-DD
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO daily_sales (date, total_orders, total_revenue, total_items, last_position)
                VALUES ($1, 1, $2, $3, $4)
                ON CONFLICT (date) DO UPDATE SET
                    total_orders = daily_sales.total_orders + 1,
                    total_revenue = daily_sales.total_revenue + $2,
                    total_items = daily_sales.total_items + $3,
                    last_position = EXCLUDED.last_position,
                    updated_at = NOW()
                WHERE daily_sales.last_position < EXCLUDED.last_position
                """,
                date,
                event.data['total_amount'],
                event.data['item_count'],
                event.global_position
            )

    async def _decrement_sales(self, event: Event):
        date = event.data['original_completed_at'][:10]
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE daily_sales SET
                    total_orders = total_orders - 1,
                    total_revenue = total_revenue - $2,
                    total_refunds = total_refunds + $2,
                    last_position = $3,
                    updated_at = NOW()
                WHERE date = $1 AND last_position < $3
                """,
                date,
                event.data['refund_amount'],
                event.global_position
            )
```

### Template 5: Multi-Table Projection

```python
class CustomerActivityProjection(Projection):
    """Projects customer activity across multiple tables."""

    def __init__(self, db_pool: asyncpg.Pool):
        self.pool = db_pool

    @property
    def name(self) -> str:
        return "customer_activity"

    def handles(self) -> List[str]:
        return [
            "CustomerCreated",
            "OrderCompleted",
            "ReviewSubmitted",
            "CustomerTierChanged"
        ]

    async def reset(self) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "TRUNCATE TABLE customer_order_history, customer_activity_summary, customers"
            )

    async def apply(self, event: Event) -> None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if event.event_type == "CustomerCreated":
                    # Insert into customers table
                    await conn.execute(
                        """
                        INSERT INTO customers (customer_id, email, name, tier, created_at, last_position)
                        VALUES ($1, $2, $3, 'bronze', $4, $5)
                        ON CONFLICT (customer_id) DO NOTHING
                        """,
                        event.data['customer_id'],
                        event.data['email'],
                        event.data['name'],
                        event.data['created_at'],
                        event.global_position
                    )
                    # Initialize activity summary
                    await conn.execute(
                        """
                        INSERT INTO customer_activity_summary
                        (customer_id, total_orders, total_spent, total_reviews, last_position)
                        VALUES ($1, 0, 0, 0, $2)
                        ON CONFLICT (customer_id) DO NOTHING
                        """,
                        event.data['customer_id'],
                        event.global_position
                    )

                elif event.event_type == "OrderCompleted":
                    # Update activity summary
                    await conn.execute(
                        """
                        UPDATE customer_activity_summary SET
                            total_orders = total_orders + 1,
                            total_spent = total_spent + $2,
                            last_order_at = $3,
                            last_position = $4
                        WHERE customer_id = $1 AND last_position < $4
                        """,
                        event.data['customer_id'],
                        event.data['total_amount'],
                        event.data['completed_at'],
                        event.global_position
                    )
                    # Insert into order history
                    await conn.execute(
                        """
                        INSERT INTO customer_order_history
                        (customer_id, order_id, amount, completed_at)
                        VALUES ($1, $2, $3, $4)
                        ON CONFLICT (order_id) DO NOTHING
                        """,
                        event.data['customer_id'],
                        event.data['order_id'],
                        event.data['total_amount'],
                        event.data['completed_at']
                    )

                elif event.event_type == "ReviewSubmitted":
                    await conn.execute(
                        """
                        UPDATE customer_activity_summary SET
                            total_reviews = total_reviews + 1,
                            last_review_at = $2,
                            last_position = $3
                        WHERE customer_id = $1 AND last_position < $3
                        """,
                        event.data['customer_id'],
                        event.data['submitted_at'],
                        event.global_position
                    )

                elif event.event_type == "CustomerTierChanged":
                    await conn.execute(
                        """
                        UPDATE customers SET tier = $2, last_position = $3, updated_at = NOW()
                        WHERE customer_id = $1 AND last_position < $3
                        """,
                        event.data['customer_id'],
                        event.data['new_tier'],
                        event.global_position
                    )
```
