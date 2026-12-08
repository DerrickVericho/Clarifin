from decimal import Decimal
from pathlib import Path

from report.stash.framework import load_framework, load_inputs
from report.stash.metrics import evaluate, resolve_inputs

# A half-year filing whose tax expense is filed negative, as the taxonomy does.
HALF_YEAR = {
    "Assets": Decimal(1000),
    "Liabilities": Decimal(600),
    "Equity": Decimal(400),
    "EquityAttributableToEquityOwnersOfParentEntity": Decimal(380),
    "NonControllingInterests": Decimal(20),
    "CashAndCashEquivalentsCashFlows": Decimal(50),
    "ProfitLossBeforeIncomeTax": Decimal(100),
    "TaxBenefitExpenses": Decimal(-25),
    "ProfitLossFromContinuingOperations": Decimal(75),
    "ProfitLoss": Decimal(75),
    "ProfitLossAttributableToParentEntity": Decimal(70),
    "ProfitLossAttributableToNonControllingInterests": Decimal(5),
    "BasicEarningsLossPerShareFromContinuingOperations": Decimal(10),
    "NetCashFlowsReceivedFromUsedInOperatingActivities": Decimal(80),
    "NetCashFlowsReceivedFromUsedInInvestingActivities": Decimal(-30),
    "NetCashFlowsReceivedFromUsedInFinancingActivities": Decimal(-40),
    "NetIncreaseDecreaseInCashAndCashEquivalents": Decimal(10),
}
PRIOR_YEAR_END = {
    "Assets": Decimal(900),
    "EquityAttributableToEquityOwnersOfParentEntity": Decimal(340),
}


def test_common_metrics_annualize_and_average() -> None:
    result = evaluate(
        load_framework("common"), load_inputs("1"), HALF_YEAR, 2, PRIOR_YEAR_END
    )

    assert all(check.passed for check in result.checks.values())
    assert result.metrics["roe"].value == Decimal(140) / Decimal(360)
    assert result.metrics["roa"].value == Decimal(150) / Decimal(950)
    assert result.metrics["equity_to_assets"].value == Decimal("0.4")
    assert result.metrics["effective_tax_rate"].value == Decimal("0.25")


def test_failed_check_withholds_only_the_metrics_it_covers() -> None:
    facts = {**HALF_YEAR, "Assets": Decimal(1010)}

    result = evaluate(
        load_framework("common"), load_inputs("4"), facts, 2, PRIOR_YEAR_END
    )

    assert result.checks["balance_sheet"].difference == Decimal(10)
    assert result.metrics["roa"].value is None
    assert result.metrics["roa"].reason == "check balance_sheet failed"
    assert result.metrics["equity_to_assets"].value is None
    assert result.metrics["roe"].value is not None


def test_missing_required_concept_is_not_zero() -> None:
    facts = dict(HALF_YEAR)
    del facts["ProfitLossAttributableToParentEntity"]

    result = evaluate(
        load_framework("common"), load_inputs("1"), facts, 2, PRIOR_YEAR_END
    )

    assert result.checks["profit_split"].passed is None
    assert result.metrics["roe"].value is None
    assert result.metrics["roe"].reason == "input not available"


def test_optional_concept_counts_as_zero_when_absent() -> None:
    inputs = {"nci": ("NonControllingInterests?",), "parent": ("Equity", "-Assets")}

    values = resolve_inputs(inputs, {"Equity": Decimal(5), "Assets": Decimal(2)})

    assert values == {"nci": Decimal(0), "parent": Decimal(3)}


def test_average_needs_the_prior_year_end() -> None:
    result = evaluate(load_framework("common"), load_inputs("1"), HALF_YEAR, 2)

    assert result.metrics["roe"].reason == "prior year-end not available"
    assert result.metrics["equity_to_assets"].value == Decimal("0.4")


def test_zero_denominator_is_not_available() -> None:
    facts = {
        **HALF_YEAR,
        "ProfitLossBeforeIncomeTax": Decimal(0),
        "ProfitLossFromContinuingOperations": Decimal(-25),
        "ProfitLoss": Decimal(-25),
        "ProfitLossAttributableToParentEntity": Decimal(-30),
    }

    result = evaluate(load_framework("common"), load_inputs("1"), facts, 2)

    assert result.metrics["effective_tax_rate"].reason == "denominator is zero"


def test_derived_values_feed_metrics_and_carry_failed_checks(tmp_path: Path) -> None:
    (tmp_path / "common.toml").write_text(
        '[framework]\nname = "common"\n\n'
        '[derived]\nfunding = ["deposits", "borrowings"]\n'
        'net_funding = ["funding", "-cash"]\n\n'
        '[metrics]\nratio = { label = "Ratio", num = "loans", den = "net_funding" }\n\n'
        '[checks]\nfunded = { left = ["borrowings"], right = ["cash"] }\n',
        encoding="utf-8",
    )
    framework = load_framework("common", tmp_path)
    inputs = {
        name: (name.capitalize(),)
        for name in ("loans", "deposits", "borrowings", "cash")
    }
    facts = {
        "Loans": Decimal(90),
        "Deposits": Decimal(80),
        "Borrowings": Decimal(30),
        "Cash": Decimal(10),
    }

    failing = evaluate(framework, inputs, facts, 4)
    passing = evaluate(framework, inputs, {**facts, "Cash": Decimal(30)}, 4)

    assert failing.metrics["ratio"].reason == "check funded failed"
    assert passing.metrics["ratio"].value == Decimal(90) / Decimal(80)
