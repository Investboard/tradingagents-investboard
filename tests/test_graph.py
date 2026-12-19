from tradingagents_investboard import graph


def test_the_instrument_context_carries_the_two_blocks(monkeypatch):
    """The framework's paragraph first, then the owner's policy and position.

    The base method is patched on the framework class the override calls
    through ``super()``, so no yfinance lookup runs; ``__new__`` skips the
    eager LLM construction in ``__init__``, which this test must not run.
    """
    from tradingagents.graph.trading_graph import TradingAgentsGraph

    from tradingagents_investboard import context as context_module

    seen: dict[str, object] = {}

    def blocks(client, ticker):
        seen["client"] = client
        seen["ticker"] = ticker
        return "\n\nPOLICY\n\nPOSITION"

    monkeypatch.setattr(graph, "access_token", lambda *args, **kwargs: "tok")
    monkeypatch.setattr(graph, "base_url", lambda: "https://app.example")
    monkeypatch.setattr(
        TradingAgentsGraph,
        "resolve_instrument_context",
        lambda self, ticker, asset_type="stock", trade_date=None: (
            f"The instrument to analyze is `{ticker}` on {trade_date}."
        ),
    )
    monkeypatch.setattr(context_module, "instrument_context_blocks", blocks)

    instance = graph.InvestboardTradingAgentsGraph.__new__(graph.InvestboardTradingAgentsGraph)
    # As `propagate` calls it: the ticker, the asset type and the run's date.
    text = instance.resolve_instrument_context("SAP.DE", "stock", "2026-09-08")

    assert text == "The instrument to analyze is `SAP.DE` on 2026-09-08.\n\nPOLICY\n\nPOSITION"
    assert seen["ticker"] == "SAP.DE"
    # The client holds a connection pool and is used once, so the run must not
    # leave it open behind the graph.
    assert seen["client"].is_closed


def test_the_run_itself_is_the_frameworks():
    """Only the context differs: 0.3.0 also wrapped the run to post it."""
    assert "propagate" not in vars(graph.InvestboardTradingAgentsGraph)
