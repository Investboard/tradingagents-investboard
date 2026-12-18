import sys

import pytest
from typer.testing import CliRunner

from tradingagents_investboard import cli

runner = CliRunner()


@pytest.fixture(autouse=True)
def framework_vendors(monkeypatch):
    """Every test meets the framework's vendor defaults as the framework left them.

    `analyze` configures a copy, and the test below says so. The claim would be
    vacuous without this: an earlier test in the file runs `analyze` too, so a
    leak from it would already have written the same choice into the module
    default, and the comparison would then hold for the wrong reason.
    """
    from tradingagents.default_config import DEFAULT_CONFIG

    monkeypatch.setitem(DEFAULT_CONFIG, "data_vendors", dict(DEFAULT_CONFIG["data_vendors"]))


@pytest.fixture
def connected(monkeypatch):
    """A token is available, so nothing below fails for want of a connection."""
    monkeypatch.setattr(cli, "_today", lambda: "2026-09-08")
    import tradingagents_investboard.auth as auth

    monkeypatch.setattr(auth, "access_token", lambda *args, **kwargs: "tok")
    return auth


def test_an_impossible_date_is_refused_before_any_model_runs(connected):
    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "2026-02-30"])

    assert result.exit_code == 1
    assert "not a real calendar date" in result.output


def test_a_misshaped_date_is_refused(connected):
    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "08.09.2026"])

    assert result.exit_code == 1
    assert "YYYY-MM-DD" in result.output


@pytest.mark.parametrize(
    "ticker",
    [
        "SAP DE; rm -rf /",
        # Punctuation is allowed inside a symbol, but it never is the symbol.
        "...",
        "___",
        # And no instrument is named by 65 characters.
        "A" * 65,
    ],
)
def test_a_ticker_that_is_not_a_ticker_is_refused(connected, ticker):
    result = runner.invoke(cli.app, ["analyze", ticker])

    assert result.exit_code == 1
    assert "not a usable ticker" in result.output


def test_analyze_stops_at_the_missing_connection_before_the_llm(monkeypatch):
    """An expired connection found after the analysis would cost the whole run."""
    import tradingagents_investboard.auth as auth

    def refuse(*args, **kwargs):
        raise RuntimeError(auth.NOT_CONNECTED)

    monkeypatch.setattr(auth, "access_token", refuse)

    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08"])

    assert result.exit_code == 1
    assert result.output.strip() == f"Error: {auth.NOT_CONNECTED}"


def test_a_failure_is_one_line_not_a_traceback(monkeypatch):
    import tradingagents_investboard.auth as auth

    def explode(*args, **kwargs):
        raise ValueError("the endpoint moved")

    monkeypatch.setattr(auth, "access_token", explode)

    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08"])

    assert result.exit_code == 1
    assert result.output.strip() == "Error: the endpoint moved"
    assert "Traceback" not in result.output


def test_analyze_points_the_core_categories_at_investboard_without_touching_the_default(
    connected, monkeypatch
):
    """The run configures a copy: a second run in the same process, and every
    other consumer of the framework's default, must be unaffected."""
    from tradingagents.default_config import DEFAULT_CONFIG

    captured: dict = {}

    class FakeGraph:
        def __init__(self, debug=False, config=None):
            captured["config"] = config

        def propagate(self, ticker, trade_date, asset_type="stock"):
            return {}, "Hold"

    monkeypatch.setattr("tradingagents_investboard.graph.InvestboardTradingAgentsGraph", FakeGraph)
    before = dict(DEFAULT_CONFIG["data_vendors"])

    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08"])

    assert result.exit_code == 0, result.output
    vendors = captured["config"]["data_vendors"]
    assert vendors["core_stock_apis"] == "investboard"
    assert vendors["technical_indicators"] == "investboard"
    assert vendors["fundamental_data"] == "investboard"
    # get_global_news is not ours, and a category of "investboard" alone would
    # raise for it, so the chain names yfinance behind us.
    assert vendors["news_data"] == "investboard,yfinance"
    assert DEFAULT_CONFIG["data_vendors"] == before
    assert "investboard" in sys.modules.get("tradingagents.dataflows.interface").VENDOR_LIST


def test_analyze_keeps_the_framework_vendors_on_request(connected, monkeypatch):
    captured: dict = {}

    class FakeGraph:
        def __init__(self, debug=False, config=None):
            captured["config"] = config

        def propagate(self, ticker, trade_date, asset_type="stock"):
            return {}, "Hold"

    monkeypatch.setattr("tradingagents_investboard.graph.InvestboardTradingAgentsGraph", FakeGraph)

    result = runner.invoke(
        cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08", "--vendor", "default"]
    )

    assert result.exit_code == 0, result.output
    assert captured["config"]["data_vendors"]["core_stock_apis"] != "investboard"


def test_an_unknown_vendor_is_refused_before_the_analysis(connected, monkeypatch):
    """A typo must not run the whole analysis on the framework's own vendors."""

    class FakeGraph:
        def __init__(self, debug=False, config=None):
            raise AssertionError("the graph must not be built for an unknown vendor")

    monkeypatch.setattr("tradingagents_investboard.graph.InvestboardTradingAgentsGraph", FakeGraph)

    result = runner.invoke(
        cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08", "--vendor", "yfinance"]
    )

    assert result.exit_code == 1
    assert "Unknown vendor yfinance" in result.stderr


def test_analyze_registers_the_subject_first_when_asked(connected, monkeypatch):
    registered: list[str] = []

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def register_subject(self, ticker):
            registered.append(ticker)
            return {"created": True}

        def close(self):
            pass

    class FakeGraph:
        def __init__(self, debug=False, config=None):
            pass

        def propagate(self, ticker, trade_date, asset_type="stock"):
            return {}, "Hold"

    monkeypatch.setattr("tradingagents_investboard.client.InvestboardClient", FakeClient)
    monkeypatch.setattr("tradingagents_investboard.graph.InvestboardTradingAgentsGraph", FakeGraph)

    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08", "--register"])

    assert result.exit_code == 0, result.output
    assert registered == ["SAP.DE"]
    assert "Registered SAP.DE" in result.output


def test_a_second_registration_says_so(connected, monkeypatch):
    """The server answers 200 with created: false; the user should not read
    that as a fresh registration against the daily cap."""

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def register_subject(self, ticker):
            return {"created": False}

        def close(self):
            pass

    class FakeGraph:
        def __init__(self, debug=False, config=None):
            pass

        def propagate(self, ticker, trade_date, asset_type="stock"):
            return {}, "Hold"

    monkeypatch.setattr("tradingagents_investboard.client.InvestboardClient", FakeClient)
    monkeypatch.setattr("tradingagents_investboard.graph.InvestboardTradingAgentsGraph", FakeGraph)

    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08", "--register"])

    assert result.exit_code == 0, result.output
    assert "Registered SAP.DE (already registered)" in result.output


def test_analyze_stops_before_any_model_runs_when_the_framework_is_missing(connected, monkeypatch):
    from tradingagents_investboard import _framework

    monkeypatch.setattr(_framework, "missing", lambda: "TradingAgents is not installed. X")

    result = runner.invoke(cli.app, ["analyze", "SAP.DE"])

    assert result.exit_code == 1
    assert "Error: TradingAgents is not installed. X" in result.output


def test_the_run_stays_on_the_machine(connected, monkeypatch):
    """The research permission covers reads and registration, nothing that sends
    a result back, so `analyze` ends with the rating and makes no request."""

    class FakeGraph:
        def __init__(self, debug=False, config=None):
            pass

        def propagate(self, ticker, trade_date, asset_type="stock"):
            return {}, "Overweight"

    class NoClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("nothing is sent after the run")

    monkeypatch.setattr("tradingagents_investboard.graph.InvestboardTradingAgentsGraph", FakeGraph)
    monkeypatch.setattr("tradingagents_investboard.client.InvestboardClient", NoClient)

    result = runner.invoke(cli.app, ["analyze", "SAP.DE", "--date", "2026-09-08"])

    assert result.exit_code == 0, result.output
    assert result.output.strip() == "Agent rating: Overweight"


def test_there_are_two_commands():
    """`status` read the stored runs and `replay` sent them; both are gone."""
    assert sorted(command.callback.__name__ for command in cli.app.registered_commands) == [
        "analyze",
        "connect",
    ]
