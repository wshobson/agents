"""Exercise the saga examples directly from their Markdown code blocks."""

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

SKILLS = Path(__file__).resolve().parents[2] / "plugins/backend-development/skills"


def load_example(path, class_name, namespace=None):
    """Load only the fenced Python snippet defining the requested class."""
    source = SKILLS / path
    blocks = re.findall(r"```python\n(.*?)\n```", source.read_text(), re.DOTALL)
    block = next(
        code for code in blocks if f"class {class_name}(" in code or f"class {class_name}:" in code
    )
    scope = {} if namespace is None else namespace
    exec(compile(block, str(source), "exec"), scope)
    return scope


class Store:
    async def save(self, saga):
        self.saga = saga

    async def get(self, saga_id):
        assert self.saga.saga_id == saga_id
        return self.saga


class Publisher:
    def __init__(self):
        self.events = []

    async def publish(self, name, data):
        self.events.append((name, data))

    @property
    def names(self):
        return [name for name, _ in self.events]


@pytest.mark.parametrize("failed_index", [0, 1, 2])
def test_timeout_compensates_attempted_step_and_ignores_late_replies(failed_index):
    scope = load_example("saga-orchestration/references/advanced-patterns.md", "SagaOrchestrator")
    scope = load_example(
        "saga-orchestration/references/advanced-patterns.md", "TimeoutSagaOrchestrator", scope
    )

    class Example(scope["TimeoutSagaOrchestrator"]):
        saga_type = "Example"

        def define_steps(self, data):
            return [scope["SagaStep"](name, f"do_{name}", f"undo_{name}") for name in "abc"]

    async def scenario():
        publisher = Publisher()
        orchestrator = Example(Store(), publisher, AsyncMock())
        saga = await orchestrator.start({})
        for index in range(failed_index):
            await orchestrator.handle_step_completed(saga.saga_id, "abc"[index], {"ok": True})
        failed = "abc"[failed_index]
        await orchestrator._check_timeout({"saga_id": saga.saga_id, "step_name": failed})
        assert saga.state == scope["SagaState"].COMPENSATING
        expected_actions = [f"do_{name}" for name in "abc"[: failed_index + 1]]
        assert publisher.names == expected_actions + [f"undo_{failed}"]
        # The failing operation might have taken effect without returning a result.
        command = publisher.events[-1][1]
        assert command["original_result"] is None
        assert command["operation_id"] == publisher.events[failed_index][1]["operation_id"]

        await orchestrator.handle_step_completed(saga.saga_id, failed, {"late": True})
        await orchestrator.handle_step_failed(saga.saga_id, failed, "duplicate")
        await orchestrator._check_timeout({"saga_id": saga.saga_id, "step_name": failed})
        await orchestrator.handle_compensation_completed(saga.saga_id, "unknown")
        assert publisher.names == expected_actions + [f"undo_{failed}"]

        # Each rollback waits for the preceding rollback's acknowledgement.
        undone = []
        for name in reversed("abc"[: failed_index + 1]):
            undone.append(f"undo_{name}")
            assert publisher.names == expected_actions + undone
            await orchestrator.handle_compensation_completed(saga.saga_id, name)
            await orchestrator.handle_compensation_completed(saga.saga_id, name)
        assert saga.state == scope["SagaState"].FAILED
        assert publisher.names == expected_actions + undone + ["ExampleFailed"]
        await orchestrator.handle_step_completed(saga.saga_id, failed, {"late": True})
        assert publisher.names == expected_actions + undone + ["ExampleFailed"]

    asyncio.run(scenario())


def test_duplicate_forward_reply_does_not_skip_a_step():
    scope = load_example("saga-orchestration/references/advanced-patterns.md", "SagaOrchestrator")

    class Example(scope["SagaOrchestrator"]):
        saga_type = "Example"

        def define_steps(self, data):
            return [scope["SagaStep"](name, f"do_{name}", f"undo_{name}") for name in "ab"]

    async def scenario():
        publisher = Publisher()
        orchestrator = Example(Store(), publisher)
        saga = await orchestrator.start({})
        await orchestrator.handle_step_completed(saga.saga_id, "a", {})
        await orchestrator.handle_step_completed(saga.saga_id, "a", {})
        await orchestrator.handle_step_failed(saga.saga_id, "a", "stale")
        assert publisher.names == ["do_a", "do_b"]
        await orchestrator.handle_step_completed(saga.saga_id, "b", {})
        await orchestrator.handle_step_completed(saga.saga_id, "b", {})
        assert saga.state == scope["SagaState"].COMPLETED
        assert publisher.names == ["do_a", "do_b", "ExampleCompleted"]

    asyncio.run(scenario())


@pytest.mark.parametrize("failure_mode", ["exception", "failure_reply"])
def test_payment_compensation_does_not_require_payment_reply(failure_mode):
    scope = load_example("microservices-patterns/references/details.md", "OrderFulfillmentSaga")
    events = []
    effects = set()

    async def create(data, *, operation_id):
        effects.add(operation_id)
        return SimpleNamespace(id="order-1")

    async def reserve(order_id, items, *, operation_id):
        effects.add(operation_id)
        return SimpleNamespace(success=True, reservation_id="reservation-1")

    async def charge(order_id, total, *, operation_id):
        effects.add(operation_id)
        if failure_mode == "exception":
            raise TimeoutError("reply lost")
        return SimpleNamespace(success=False, transaction_id=None, error="reply lost")

    def undo(name):
        async def compensate(*, operation_id):
            events.append(name)
            effects.discard(operation_id)

        return compensate

    scope.update(
        order_service=SimpleNamespace(create=create, cancel_by_operation=undo("order")),
        inventory_service=SimpleNamespace(reserve=reserve, release_by_operation=undo("inventory")),
        payment_service=SimpleNamespace(charge=charge, refund_by_operation=undo("payment")),
    )
    result = asyncio.run(scope["OrderFulfillmentSaga"]().execute({"items": [], "total": 10}))
    assert result.status == scope["SagaStatus"].FAILED
    assert events == ["payment", "inventory", "order"]
    assert not effects


@pytest.mark.parametrize("step_name", ["debit_source", "credit_destination"])
def test_bank_compensation_reconciles_original_operation(step_name):
    scope = load_example("saga-orchestration/references/advanced-patterns.md", "SagaOrchestrator")
    scope = load_example(
        "saga-orchestration/references/advanced-patterns.md", "BankTransferSaga", scope
    )

    async def scenario():
        publisher = Publisher()
        account = scope["AccountService"]()
        account.event_publisher = publisher
        account.ledger = AsyncMock()
        operation_id = f"saga-1:{step_name}"
        command = {
            "saga_id": "saga-1",
            "step_name": step_name,
            "operation_id": operation_id,
            "original_result": None,
        }
        await account.handle_reverse_operation(command)
        account.ledger.reverse_or_cancel.assert_awaited_once_with(operation_id=operation_id)
        assert publisher.events == [
            ("SagaCompensationCompleted", {"saga_id": "saga-1", "step_name": step_name})
        ]

    asyncio.run(scenario())
