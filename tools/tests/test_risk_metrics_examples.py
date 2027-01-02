"""Run the risk-metrics examples on small series whose answers are worked out by hand."""

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

# Not dependencies of this repo. To run: add `--with numpy --with pandas --with scipy` to uv run.
np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pytest.importorskip("scipy")

_REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "plugins/quantitative-trading/skills/risk-metrics-calculation/references/details.md"
)
_YEAR = 252**0.5
_DAYS = pd.date_range("2020-02-19", periods=5)


@pytest.fixture(scope="module")
def skill() -> SimpleNamespace:
    names: dict[str, Any] = {}
    blocks = re.findall(r"^```python\n(.*?)\n```", _REFERENCE.read_text(), re.M | re.S)
    for block in blocks[:4]:  # The fifth is a usage snippet that needs the reader's returns
        exec(block, names)
    return SimpleNamespace(**names)


def _series(*returns: float) -> Any:
    return pd.Series(returns, index=_DAYS[: len(returns)], dtype=float)


def test_parametric_var_is_a_positive_loss(skill: SimpleNamespace) -> None:
    # Mean 0, sample variance 0.0020 / 4, so 1.644854 * 0.0223607
    losses = skill.RiskMetrics(_series(-0.03, -0.01, 0, 0.01, 0.03))
    assert losses.var_parametric() == pytest.approx(0.036780, abs=1e-6)
    # Mean 0.02, sample deviation 0.0070711: even the bad tail is a gain, so VaR is negative
    gains = skill.RiskMetrics(_series(0.02, 0.03, 0.01, 0.02, 0.02))
    assert gains.var_parametric() == pytest.approx(-0.008369, abs=1e-6)


def test_cornish_fisher_var_uses_the_loss_tail(skill: SimpleNamespace) -> None:
    # Mean 0, deviation 0.02, skew -0.628894, excess kurtosis -1.046875, z -1.644854:
    # -1.644854 - 0.178768 - 0.021127 + 0.007429 = -1.837320
    left_skewed = _series(-0.03, -0.01, 0.01, 0.01, 0.02)
    assert skill.RiskMetrics(left_skewed).var_cornish_fisher() == pytest.approx(0.036746, abs=2e-6)
    # Mirrored, only the skew term changes sign: -1.644854 + 0.178768 - 0.021127 + 0.007429
    assert skill.RiskMetrics(-left_skewed).var_cornish_fisher() == pytest.approx(0.029596, abs=2e-6)


def test_historical_var_and_cvar(skill: SimpleNamespace) -> None:
    # The 25th percentile of five values is the second lowest; CVaR averages the lowest two
    metrics = skill.RiskMetrics(_series(-0.03, -0.01, 0, 0.01, 0.03))
    assert metrics.var_historical(0.75) == pytest.approx(0.01)
    assert metrics.cvar(0.75) == pytest.approx(0.02)
    # Two of 11 returns are in the 10% tail, although 1 - 0.9 is just under 0.1 in floats
    tail = skill.RiskMetrics(pd.Series([-0.05, -0.01] + [0.01] * 9))
    assert tail.cvar(0.9) == pytest.approx(0.03)


@pytest.mark.parametrize(
    ("returns", "threshold", "expected"),
    [
        ((-0.01, -0.01, -0.01), 0, 0.01),
        ((0.03, -0.02, 0.01), 0, 0.0115470),  # sqrt(0.0004 / 3)
        ((0.03, 0.00, 0.01), 0.01, 0.0057735),  # sqrt(0.0001 / 3)
        ((0.01, 0.02), 0, 0),
    ],
)
def test_downside_deviation_counts_every_return(
    skill: SimpleNamespace, returns: tuple[float, ...], threshold: float, expected: float
) -> None:
    metrics = skill.RiskMetrics(_series(*returns))
    assert metrics.downside_deviation(threshold, annualized=False) == pytest.approx(expected)
    assert metrics.downside_deviation(threshold) == pytest.approx(expected * _YEAR)


def test_ratios(skill: SimpleNamespace) -> None:
    # (0.02 * 252 - 0.02) / (0.0141421 * sqrt(252))
    assert skill.RiskMetrics(_series(0.01, 0.03)).sharpe_ratio() == pytest.approx(22.3609, abs=1e-3)
    # (-0.01 * 252 - 0.02) / (0.01 * sqrt(252))
    steady_loser = skill.RiskMetrics(_series(-0.01, -0.01, -0.01))
    assert steady_loser.sortino_ratio() == pytest.approx(-16.0005, abs=1e-3)
    # A 10% loss, then 251 flat days: the year returns -10% and the drawdown is 10%
    returns = pd.Series([-0.1] + [0.0] * 251)
    assert skill.RiskMetrics(returns).calmar_ratio() == pytest.approx(-1)
    # Gains 0.04, losses 0.02
    assert skill.RiskMetrics(_series(0.03, -0.02, 0.01)).omega_ratio() == pytest.approx(2)


def test_ratios_without_risk_are_undefined(skill: SimpleNamespace) -> None:
    constant = pd.Series([0.001] * 30)  # Its computed deviation is 2e-19, not 0
    metrics = skill.RiskMetrics(constant)
    wobble = _series(0.01, -0.01, 0.02)
    assert np.isnan(metrics.sharpe_ratio())
    assert np.isnan(metrics.sortino_ratio())
    assert np.isnan(metrics.calmar_ratio())
    assert np.isnan(skill.RiskMetrics(wobble + 0.001).information_ratio(wobble))
    assert np.isnan(metrics.beta(constant))
    assert np.isnan(skill.RiskMetrics(_series(0.01)).sharpe_ratio())


def test_drawdown_counts_a_loss_on_the_first_day(skill: SimpleNamespace) -> None:
    # Value 1 -> 0.9 -> 0.99 -> 1.089
    returns = _series(-0.1, 0.1, 0.1)
    metrics = skill.RiskMetrics(returns)
    assert list(metrics.drawdowns()) == pytest.approx([-0.1, -0.01, 0])
    assert metrics.max_drawdown() == pytest.approx(-0.1)
    assert metrics.avg_drawdown() == pytest.approx(-0.055)
    assert metrics.drawdown_duration() == {
        "max_duration": 2,
        "avg_duration": 2,
        "current_duration": 0,
    }
    rolling = skill.RollingRiskMetrics(returns, window=3)
    assert rolling.rolling_max_drawdown().iloc[-1] == pytest.approx(-0.1)


def test_drawdown_ends_when_the_price_is_back_at_its_peak(skill: SimpleNamespace) -> None:
    # Compounding these returns misses the peak by float rounding
    prices = pd.Series([80.0, 99, 97, 99, 99, 99])
    metrics = skill.RiskMetrics(prices.pct_change())
    assert (metrics.drawdowns().iloc[-3:] < 0).all()
    assert metrics.drawdown_duration()["max_duration"] == 1
    assert metrics.avg_drawdown() == pytest.approx(97 / 99 - 1)


def test_leading_nan_from_pct_change_is_ignored(skill: SimpleNamespace) -> None:
    returns = _series(np.nan, 0.03, -0.02, 0.01)
    assert skill.RiskMetrics(returns).summary() == pytest.approx(
        skill.RiskMetrics(returns.iloc[1:]).summary()
    )
    assets = pd.DataFrame({"a": returns, "b": -returns})
    stressed = skill.PortfolioRisk(assets, pd.Series({"a": 0.7, "b": 0.3})).conditional_correlation(
        70
    )
    assert stressed.loc["a", "b"] == pytest.approx(-1)


def test_no_returns_is_an_error(skill: SimpleNamespace) -> None:
    with pytest.raises(ValueError, match="No returns"):
        skill.RiskMetrics(_series(np.nan))


def test_beta_uses_shared_dates(skill: SimpleNamespace) -> None:
    market = _series(0.01, -0.02, 0.03, 0.01, -0.01)
    portfolio = (2 * market + 0.001).iloc[1:]
    assert skill.RiskMetrics(portfolio).beta(market) == pytest.approx(2)
    rolling = skill.RollingRiskMetrics(portfolio, window=3).rolling_beta(market)
    assert list(rolling.index) == list(portfolio.index)
    assert rolling.isna().tolist() == [True, True, False, False]
    assert rolling.iloc[2:].tolist() == pytest.approx([2, 2])


def test_rolling_ratios_are_undefined_for_a_flat_window(skill: SimpleNamespace) -> None:
    # pandas gives the last window a deviation of 4e-9, left over from the earlier returns
    flat = pd.Series([-0.2, 0.3, -0.01] + [0.0003] * 5)
    portfolio = pd.Series([-0.01, 0.01, 0.03, 0.03, 0.02, 0.01, 0.02, 0.02])
    sharpe = skill.RollingRiskMetrics(flat, window=3).rolling_sharpe()
    beta = skill.RollingRiskMetrics(portfolio, window=3).rolling_beta(flat)
    assert sharpe.isna().tolist() == beta.isna().tolist() == [True] * 2 + [False] * 3 + [True] * 3


def test_volatility_regime_waits_for_a_full_window(skill: SimpleNamespace) -> None:
    regime = skill.RollingRiskMetrics(_series(0.01, 0.01, 0.05), window=3).volatility_regime()
    assert regime.isna().tolist() == [True, True, False]
    assert regime.iloc[-1] == "high"


@pytest.mark.parametrize("correlation", [-0.9, -0.5, 0, 0.5])
@pytest.mark.parametrize(("low", "high"), [(1e-13, 4e-13), (0.0001, 0.0004), (0.01, 0.04)])
def test_risk_parity_with_two_assets_is_inverse_volatility(
    skill: SimpleNamespace, correlation: float, low: float, high: float
) -> None:
    # Equal shares mean (w1 * s1)^2 = (w2 * s2)^2, because the covariance term is the same for both
    x, y = np.array([1, 1, -1, -1]), np.array([1, -1, 1, -1])
    mixed = correlation * x + (1 - correlation**2) ** 0.5 * y
    portfolio = skill.PortfolioRisk(pd.DataFrame({"low": low * x, "high": high * mixed}))
    assert portfolio.risk_parity_weights().tolist() == pytest.approx([0.8, 0.2], abs=1e-3)


def test_risk_parity_gives_three_assets_equal_risk(skill: SimpleNamespace) -> None:
    # Stocks, bonds that hedge them, and gold
    a, b, c = np.array([[1, 1, -1, -1], [1, -1, 1, -1], [1, -1, -1, 1]]) * 0.01
    returns = pd.DataFrame({"stocks": a, "bonds": 0.3 * (b - 0.4 * a), "gold": 0.8 * (c + 0.2 * b)})
    weights = skill.PortfolioRisk(returns).risk_parity_weights()
    share = skill.PortfolioRisk(returns, weights).component_risk()
    assert weights.sum() == pytest.approx(1)
    assert (share / share.sum()).tolist() == pytest.approx([1 / 3] * 3, abs=1e-4)


@pytest.mark.parametrize(
    ("other", "message"),
    [
        ([0] * 30, "returns that vary"),
        ([0.001] * 30, "returns that vary"),  # Its computed deviation is 2e-19, not 0
        # Steady growth: the returns from these prices differ only by float rounding
        ((100 * 1.001 ** np.arange(31))[1:] / (100 * 1.001 ** np.arange(31))[:-1] - 1, "vary"),
        ([0, 1e155] * 15, "returns that vary"),  # Its deviation overflows to infinity
        ([-0.02, 0.02] * 15, "equal risk"),  # Cancels the stock, so no risk is left
    ],
)
def test_risk_parity_refuses_assets_it_cannot_balance(
    skill: SimpleNamespace, other: list[float], message: str
) -> None:
    returns = pd.DataFrame({"stock": [0.01, -0.01] * 15, "other": other})
    with pytest.raises(ValueError, match=message):
        skill.PortfolioRisk(returns).risk_parity_weights()


def test_risk_contributions_add_up(skill: SimpleNamespace) -> None:
    # Uncorrelated, variances 4/3 of the squares: 0.6 * 0.01 and 0.4 * 0.02 are 0.006 and 0.008
    returns = pd.DataFrame({"a": [0.01, 0.01, -0.01, -0.01], "b": [0.02, -0.02, 0.02, -0.02]})
    portfolio = skill.PortfolioRisk(returns, pd.Series({"b": 0.4, "a": 0.6}))
    scale = (4 / 3) ** 0.5 * _YEAR
    assert portfolio.portfolio_volatility() == pytest.approx(0.01 * scale)
    assert portfolio.component_risk().to_dict() == pytest.approx(
        {"a": 0.0036 * scale, "b": 0.0064 * scale}
    )


def test_historical_stress_test(skill: SimpleNamespace) -> None:
    weights = pd.Series({"a": 0.5, "b": 0.5})
    tester = skill.StressTester(_series(0.01, 0.02), weights)
    # Portfolio returns -10%, then +5%
    crash = pd.DataFrame({"a": _series(-0.15, 0.05), "b": _series(-0.05, 0.05)})
    result = tester.historical_stress_test("2020_covid_crash", crash)
    assert result["total_return"] == pytest.approx(-0.055)
    assert result["max_drawdown"] == pytest.approx(-0.1)

    # Neither data that start too late nor an asset that did not trade yet may read as a 0% loss
    with pytest.raises(ValueError, match="2008_financial_crisis"):
        tester.historical_stress_test("2008_financial_crisis", crash)
    with pytest.raises(ValueError, match="2020_covid_crash"):
        tester.historical_stress_test("2020_covid_crash", crash.assign(b=np.nan))
