"""Run the billing-automation examples and check who is charged, how much and how often."""

import re
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "plugins/payment-processing/skills/billing-automation/references/details.md"
)


class _Declined(Exception):
    pass


class _Shop:
    """The documented classes with a clock, a card and storage. No billing rule lives here."""

    def __init__(self, now: datetime, amount: float = 100, trial_days: int = 0) -> None:
        shop = self
        self.now = now
        self.declines = 0
        self.charges: list[tuple[str, int]] = []
        self.keys: list[str] = []
        self.emails: list[tuple[str, str, float]] = []

        class Clock(datetime):
            @classmethod
            def now(cls, tz: Any = None) -> Any:
                return shop.now

        def charge(**request: Any) -> SimpleNamespace:
            self.keys.append(request["idempotency_key"])
            if self.declines:
                self.declines -= 1
                raise _Declined
            self.charges.append((f"{self.now:%Y-%m-%d}", request["amount"]))
            return SimpleNamespace(id="ch_1")

        examples: dict[str, Any] = {
            "generate_id": lambda: "sub_1",
            "generate_invoice_number": lambda: "inv_1",
            "stripe": SimpleNamespace(
                Charge=SimpleNamespace(create=charge), error=SimpleNamespace(CardError=_Declined)
            ),
            "PaymentResult": lambda **fields: SimpleNamespace(**fields),
            "DunningAttempt": lambda **fields: SimpleNamespace(
                **fields, mark_resolved=lambda: None
            ),
            "send_email": lambda to, subject, body: None,
        }
        for block in re.findall(r"^```python\n(.*?)\n```", _REFERENCE.read_text(), re.M | re.S):
            exec(block, examples)
        examples["datetime"] = Clock
        self.examples = examples
        self.status = examples["SubscriptionStatus"]

        customer = SimpleNamespace(
            name="Ada", email="ada@example.com", stripe_id="cus_1", country="US", state="CA"
        )
        plan = SimpleNamespace(name="Pro", amount=amount, interval="month", trial_days=trial_days)
        self.subscription = examples["Subscription"]("cus_1", plan)
        self.subscription.customer = customer
        self.subscription.quantity = 1
        self.subscription.has_usage_billing = False

        class Engine(
            examples["BillingEngine"], examples["DunningManager"], examples["TaxCalculator"]
        ):
            def __init__(self) -> None:
                examples["DunningManager"].__init__(self)
                examples["TaxCalculator"].__init__(self)

            def get_subscription(self, _: str) -> Any:
                return shop.subscription

            def get_customer(self, _: str) -> Any:
                return customer

            def get_invoice(self, _: str) -> Any:
                return self.invoice

            def generate_invoice(self, subscription: Any) -> Any:
                self.invoice = super().generate_invoice(subscription)
                return self.invoice

            def schedule_retries(self, attempt: Any) -> None:
                self.attempt = attempt

            def send_invoice(self, _: Any) -> None:
                pass

            def render_template(self, template: str, context: dict[str, Any]) -> dict[str, str]:
                shop.emails.append((f"{shop.now:%m-%d}", template, context["amount_due"]))
                return {"subject": "", "body": ""}

        self.engine = Engine()

    def bill(self, now: datetime) -> None:
        self.now = now
        self.engine.process_billing_cycle("sub_1")

    def retry(self) -> None:
        self.now = self.engine.attempt.next_retry
        self.engine.retry_payment(self.engine.attempt)


@pytest.fixture
def shop() -> _Shop:
    """An active $100 subscription in California (7.25% tax), started on 1 February."""
    shop = _Shop(datetime(2026, 2, 1))
    shop.subscription.activate()
    return shop


@pytest.mark.parametrize(
    ("interval", "start", "expected"),
    [
        ("month", datetime(2026, 1, 31), ["2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31"]),
        ("month", datetime(2026, 11, 15), ["2026-12-15", "2027-01-15", "2027-02-15"]),
        ("year", datetime(2027, 3, 1), ["2028-03-01", "2029-03-01"]),
        ("year", datetime(2028, 2, 29), ["2029-02-28", "2030-02-28", "2031-02-28", "2032-02-29"]),
        ("week", datetime(2026, 12, 28), ["2027-01-04", "2027-01-11"]),
    ],
)
def test_billing_dates_keep_the_billing_day(
    interval: str, start: datetime, expected: list[str]
) -> None:
    subscription = _Shop(start).subscription
    subscription.plan.interval = interval
    subscription.activate()
    dates = []
    for _ in expected:
        dates.append(f"{subscription.current_period_end:%Y-%m-%d}")
        subscription.advance_billing_period()

    assert dates == expected


def test_a_recovered_payment_is_not_charged_again(shop: _Shop) -> None:
    shop.declines = 1
    shop.bill(datetime(2026, 3, 1))
    shop.bill(datetime(2026, 3, 2))
    shop.retry()
    shop.bill(datetime(2026, 3, 5))
    shop.bill(datetime(2026, 4, 1))

    assert shop.charges == [("2026-03-04", 10725), ("2026-04-01", 10725)]
    assert len(set(shop.keys)) == 3


def test_an_invoice_the_customer_paid_is_not_retried(shop: _Shop) -> None:
    shop.declines = 1
    shop.bill(datetime(2026, 3, 1))
    shop.engine.invoice.mark_paid()
    shop.retry()
    shop.bill(datetime(2026, 4, 1))

    assert shop.charges == [("2026-04-01", 10725)]


def test_an_old_paid_attempt_does_not_skip_a_newer_unpaid_period(shop: _Shop) -> None:
    shop.declines = 1
    shop.bill(datetime(2026, 3, 1))
    old_attempt, old_invoice = shop.engine.attempt, shop.engine.invoice
    shop.retry()
    shop.declines = 1
    shop.bill(datetime(2026, 4, 1))
    newer_attempt, newer_invoice = shop.engine.attempt, shop.engine.invoice
    shop.engine.invoice = old_invoice
    shop.engine.retry_payment(old_attempt)
    assert shop.subscription.status is shop.status.PAST_DUE

    shop.engine.attempt, shop.engine.invoice = newer_attempt, newer_invoice
    shop.retry()
    assert shop.charges == [("2026-03-04", 10725), ("2026-04-04", 10725)]


@pytest.mark.parametrize("status", ["PAUSED", "CANCELED"])
def test_a_retry_leaves_paused_and_canceled_customers_alone(shop: _Shop, status: str) -> None:
    shop.declines = 1
    shop.bill(datetime(2026, 3, 1))
    shop.subscription.status = shop.status[status]
    shop.retry()

    assert shop.charges == []
    assert shop.subscription.status is shop.status[status]


def test_every_scheduled_retry_runs_before_canceling(shop: _Shop) -> None:
    shop.declines = 9
    shop.bill(datetime(2026, 3, 1))
    while shop.subscription.status is not shop.status.CANCELED:
        shop.retry()

    assert shop.emails == [
        ("03-01", "payment_failed_first", 107.25),
        ("03-04", "payment_failed_reminder", 107.25),
        ("03-11", "payment_failed_final", 107.25),
        ("03-25", "subscription_canceled", 107.25),
    ]
    assert len(set(shop.keys)) == 4


@pytest.mark.parametrize("status", ["PAUSED", "CANCELED", "PAST_DUE"])
def test_only_active_subscriptions_are_billed(shop: _Shop, status: str) -> None:
    shop.subscription.status = shop.status[status]
    shop.bill(datetime(2026, 3, 5))

    assert shop.charges == []


def test_a_resumed_customer_does_not_pay_for_the_pause(shop: _Shop) -> None:
    shop.subscription.status = shop.status.PAUSED
    shop.bill(datetime(2026, 3, 1))
    shop.now = datetime(2026, 6, 10)
    shop.subscription.activate()
    for day in (datetime(2026, 6, 11), datetime(2026, 7, 1), datetime(2026, 7, 10)):
        shop.bill(day)

    assert shop.charges == [("2026-07-10", 10725)]


def test_a_plan_without_a_trial_has_no_free_month() -> None:
    shop = _Shop(datetime(2026, 1, 31))
    shop.bill(datetime(2026, 2, 28))
    shop.bill(datetime(2026, 3, 31))

    assert shop.charges == [("2026-02-28", 10725), ("2026-03-31", 10725)]


def test_cancel_at_period_end_stops_after_the_last_period(shop: _Shop) -> None:
    shop.subscription.cancel()
    shop.bill(datetime(2026, 3, 1))
    shop.bill(datetime(2026, 4, 1))

    assert shop.charges == [("2026-03-01", 10725)]
    assert shop.subscription.status is shop.status.CANCELED


@pytest.mark.parametrize("canceled", [False, True])
@pytest.mark.parametrize("billing_run", [datetime(2026, 1, 24), datetime(2026, 1, 25, 6)])
def test_a_trial_is_free(billing_run: datetime, canceled: bool) -> None:
    shop = _Shop(datetime(2026, 1, 10), trial_days=14)
    if canceled:
        shop.subscription.cancel()
    shop.bill(billing_run)
    shop.bill(datetime(2026, 2, 10))
    shop.bill(datetime(2026, 2, 24))

    assert shop.charges == ([] if canceled else [("2026-02-24", 10725)])


@pytest.mark.parametrize(
    ("price", "country", "cents"),
    [(19.99, "NZ", 1999), (19.99, "US", 2144), (1.15, "NZ", 115), (50, "GB", 6000)],
)
def test_the_charge_matches_the_invoice_to_the_cent(price: float, country: str, cents: int) -> None:
    shop = _Shop(datetime(2026, 2, 1), amount=price)
    shop.subscription.customer.country = country
    shop.subscription.activate()
    shop.bill(datetime(2026, 3, 1))

    assert shop.charges == [("2026-03-01", cents)]
    assert shop.engine.invoice.total == pytest.approx(cents / 100)


@pytest.mark.parametrize(
    "period",
    [
        (date(2026, 6, 1), date(2026, 7, 1), date(2026, 6, 16)),
        (datetime(2026, 6, 1), datetime(2026, 7, 1), datetime(2026, 6, 16)),
        (datetime(2026, 6, 1), datetime(2026, 7, 1), datetime(2026, 6, 16, 12)),
        (datetime(2026, 6, 1), datetime(2026, 7, 1), datetime(2026, 6, 16, 23)),
    ],
    ids=["dates", "midnight", "noon", "late"],
)
def test_proration_counts_every_day_once(period: tuple[date, date, date]) -> None:
    calculator = _Shop(datetime(2026, 6, 1)).examples["ProrationCalculator"]
    change = calculator.calculate_proration(
        SimpleNamespace(amount=50), SimpleNamespace(amount=100), *period
    )
    seats = calculator.calculate_seat_proration(2, 4, 30, *period)

    assert (change["days_used"], change["days_remaining"]) == (15, 15)
    assert change["net_proration"] == pytest.approx(25)
    assert seats["prorated_charge"] == pytest.approx(30)
