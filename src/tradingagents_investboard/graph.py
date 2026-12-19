"""TradingAgentsGraph with the owner's mandate and position in every agent's context."""

from __future__ import annotations

from tradingagents.graph.trading_graph import TradingAgentsGraph

from . import context
from .auth import access_token, base_url
from .client import InvestboardClient


class InvestboardTradingAgentsGraph(TradingAgentsGraph):
    """Same graph, same result; only the instrument context says more.

    Nothing about the run is sent to Investboard.
    """

    def resolve_instrument_context(
        self, ticker: str, asset_type: str = "stock", trade_date: str | None = None
    ) -> str:
        """The framework's paragraph, then the owner's policy and position.

        The framework calls this once at the start of a run and threads the
        result to every agent, so one client is built here and closed again
        rather than held: these two reads are the only ones it serves.

        The base method is fail-open by design, and this override deliberately
        is not. Its identity lookup returns ``{}`` when yfinance cannot answer,
        so the run continues on ticker-only context rather than failing before
        analysis starts. A missing mandate is not the same kind of gap: a
        mandate-blind run is not a degraded run, it is a run whose report the
        user will read as written with the mandate in view. So a policy or
        position read that cannot be served stops the run here, rather than
        dropping the owner's mandate out of every agent's context without saying
        so.
        """
        base = super().resolve_instrument_context(ticker, asset_type, trade_date)
        client = InvestboardClient(base_url(), access_token())
        try:
            return base + context.instrument_context_blocks(client, ticker)
        finally:
            client.close()
