# tradingagents-investboard

Connect a locally run [TradingAgents](https://github.com/TauricResearch/TradingAgents) analysis to
your [Investboard](https://app.investboard.de) account.

TradingAgents is a multi-agent research framework that you run on your own machine, on your own LLM
keys. This package lets it research with what Investboard knows: market data for the instrument, your
mandate, and the position you already hold.

The analysis itself stays the framework's, and its result is not sent to Investboard. This package adds
two things to it: your own data behind the framework's core data reads, and your policy and your
position in every agent's context.

## Requirements

- Python 3.11 or newer. Check with `python3 --version`; on macOS, `brew install python@3.13` if
  the system Python is older
- Your own LLM provider key, the same one TradingAgents already needs
- TradingAgents v0.7.1, the release this package is tested against. Versions up to 0.5.1 are too old
  for it, and TradingAgents 1.0 is no longer a Python package, so it cannot use this one
- An Investboard account

## Install

You need TradingAgents itself first. It is TauricResearch's framework and is not on PyPI (the PyPI
project called `tradingagents` is an unrelated one), so it installs from GitHub:

```bash
pip install git+https://github.com/TauricResearch/TradingAgents.git@v0.7.1
```

If you already run TradingAgents from a clone, you have it. Then:

```bash
pip install tradingagents-investboard
```

Or, from source:

```bash
pip install git+https://github.com/Investboard/tradingagents-investboard.git
```

`connect` works without the framework; `analyze` checks for it before it starts and tells you what to
run if it is missing or too old.

## Connect

```bash
tradingagents-investboard connect
```

This prints the authorization URL and opens it in your browser, you sign in to Investboard and press
Allow once. On a machine with no browser, copy the printed URL. Tokens are written to
`~/.tradingagents/investboard/tokens.json` with owner-only permissions.

It is the same Allow that every AI agent gets from Investboard, and it covers more than this package
uses: with it, an agent can also read your whole portfolio and prepare an import, which you then
approve in Investboard. This package only reads market data, your mandate and your position in the
instrument you research, and registers an instrument when you ask for it with `--register`. Keep the
token file to yourself, because it carries the whole Allow. You can end the connection in Investboard
at any time.

You connect once per machine. An access token lives a day; when it has run out, the next command
spends the stored refresh token at Investboard's token endpoint and writes the new pair back to the
same file. The refresh token is long-lived, so no later run needs a browser.

## Analyze

```bash
tradingagents-investboard analyze SAP.DE
tradingagents-investboard analyze AAPL --date 2026-09-08
tradingagents-investboard analyze BTC-USD --asset-type crypto
tradingagents-investboard analyze NVDA --register           # research one you do not hold
tradingagents-investboard analyze SAP.DE --vendor default   # the framework's own data vendors
```

The run prints the agent rating. The full result is the framework's own log on your machine: one JSON
file per ticker and analysis date, under the framework's results directory (by default
`~/.tradingagents/logs/<ticker>/TradingAgentsStrategy_logs/`).

## Data

By default (`--vendor investboard`) the framework's core data categories are served by your
Investboard account instead of by its own vendors:

- daily price history (OHLCV) for the window an agent asks for
- the technical indicators, computed on your machine with `stockstats` from that price history,
  which is why there is no separate indicator read
- company fundamentals: profile, trailing-twelve-month ratios and key metrics
- income statement, balance sheet and cash flow, annual or quarterly

The reads are scoped to instruments you already hold, watch, or registered. Anything else is
refused, and the refusal names registration as the remedy. To research an instrument outside that
scope, register it first:

```bash
tradingagents-investboard analyze NVDA --register
```

Researching an instrument you do not hold is part of Investboard Premium. On the free plan, the reads
cover your own holdings.

Registration is idempotent: a second one reports the instrument as already registered. Investboard
allows twenty registrations and 2,000 data reads per UTC day.

Nothing dated after the analysis date is served where the read carries a date: the price history,
the dated fundamentals rows and the statement periods all stop there, so a run dated in the past
does not read a later filing or a later session. One exception is named rather than hidden: the
company profile and the trailing-twelve-month ratios carry no date of their own, so they are current
values, and each line says so where it is served for a past date.

What Investboard does not serve, and what serves it instead:

- company news, global news and insider transactions come from the framework's own vendor, which is
  Yahoo Finance unless you configure another
- macroeconomic data (FRED) and prediction markets (Polymarket) stay on the framework's vendors,
  untouched by this package
- the retail-sentiment blocks (StockTwits, Reddit) are fetched by the framework itself, not through
  a vendor at all
- three framework calls bypass vendor routing and read yfinance directly: its verified market
  snapshot, the instrument identity lookup, and the realized returns it scores past
  decisions with

`--vendor default` leaves every category on the framework's own vendors, which is the way to
compare a run against the framework's unmodified data. The scope rule still applies to it: the
position block below is read at the start of every run, whichever vendor serves the data.

Either way, every analyst, researcher and manager in the run reads two blocks appended to the
framework's instrument context: your investment policy (`investing.md`, as Investboard composed
it) and your position in the instrument, per portfolio, with quantity, weight, cost basis and
market value, the weight of your whole household, and the mandate band for the asset class where
your mandate sets one. Nothing in those blocks is computed here: the numbers are the ones
Investboard holds, on the date it states. An owner with no policy on file is told so in one line
and the run continues.

## Troubleshooting

**`Error: Not connected. Run: tradingagents-investboard connect`**

The machine has no usable token: it was never connected, the token file was removed, or the stored
refresh token no longer works. Run `connect` again. `analyze` asks for the token before it starts the
analysis, so this never costs you a run.

**`Investboard does not accept this connection`**

Most often you revoked its access in Investboard. A new sign-in is refused too until you allow it
again: open Your AI agents in Investboard, choose "Allow access again" for TradingAgents connect, and
run the command again. If you did not revoke it, run `connect`.

**`Your Investboard account has reached its AI agent connection limit`**

The free plan connects one AI agent. End the other connection in Your AI agents, or use Premium, which
has no limit, then run `connect` again.

**`This connection does not cover market data and your position`**

The connection is an older one. Run `connect` once and press Allow.

**`Portfolio sharing is off for this connection`**

You turned portfolio sharing off for this connection in Investboard, so your position is not read.
The run stops before the first agent, so it costs you no model time. Turn sharing on again in
Investboard to run the analysis.

**`Error: Investboard could not be reached while refreshing the connection`**

The refresh got no answer: no network, or Investboard was briefly unavailable. Your connection is
intact and `connect` is not the remedy. Run the command again in a moment.

**An instrument outside your scope (`subject_out_of_scope`)**

The instrument is not one you hold, not on a watchlist and not registered, so Investboard serves
neither data nor a position for it. The position block is read before the first agent runs, so this
costs you no model time. With Premium, either add the instrument to a watchlist in Investboard, or
run `analyze` again with `--register`.

**The reports say that data was unavailable (`DATA_UNAVAILABLE`)**

Investboard refused a data read with a daily cap (429) or could not answer it (500 and above, such as a
provider outage), and it is the only vendor configured for prices, indicators and fundamentals. TradingAgents then tells the agents that
the data could not be fetched and finishes the run without it. The warning it logs names the reason.
`daily_read_cap_reached` is your own reads for this UTC day, spent, and it carries
`retry_after_seconds`, the wait in whole seconds. `provider_unavailable` is the market-data provider
behind Investboard, and waiting is the remedy there too. Run the analysis again after the wait, or
run it now with `--vendor default`, which takes prices, indicators and fundamentals from the
framework's own vendors and asks Investboard only for the policy and position blocks. The position
block is read under the same cap, so a cap fully spent is a wait either way.

**`The installed TradingAgents is too old for this release`**

Run the install command the message names.

## Use it from Python

```python
from tradingagents.default_config import DEFAULT_CONFIG

from tradingagents_investboard.graph import InvestboardTradingAgentsGraph

graph = InvestboardTradingAgentsGraph(debug=False, config=DEFAULT_CONFIG.copy())
final_state, signal = graph.propagate("SAP.DE", "2026-09-08")
print(signal)
```

`InvestboardTradingAgentsGraph` is a subclass of `TradingAgentsGraph` with the same behavior, plus
the two context blocks.

That run reads the framework's own data vendors, because nothing pointed them elsewhere. To read
Investboard data as `analyze` does, import the vendor module, which registers it, and name it in a
copy of the vendor mapping rather than in the framework's own:

```python
# Importing the module is what registers the vendor with the framework.
from tradingagents_investboard import vendor  # noqa: F401

config = DEFAULT_CONFIG.copy()
config["data_vendors"] = dict(DEFAULT_CONFIG["data_vendors"])
config["data_vendors"].update(
    {
        "core_stock_apis": "investboard",
        "technical_indicators": "investboard",
        "fundamental_data": "investboard",
    }
)
graph = InvestboardTradingAgentsGraph(debug=False, config=config)
```

## What Investboard receives

Only what it needs to answer: the ticker you research, the date window and, for a statement, the
period. `--register` also adds that ticker to the instruments you may research.

## What is never sent to Investboard

- the result of a run: the rating, the reports and the debates
- your LLM provider keys, which this package never reads
- the agent prompts and the framework's internal reasoning traffic
- the market data the framework pulls from its own vendors while it works

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `INVESTBOARD_BASE_URL` | `https://app.investboard.de` | Point the client at another environment |
| `TRADINGAGENTS_INVESTBOARD_HOME` | `~/.tradingagents/investboard` | Where the tokens live |

## Changed in 0.4.0

- `connect` works again. Investboard now answers an agent's first request without asking for a
  sign-in, which left 0.3.0 without a token. `connect` opens the browser itself and asks for the same
  Allow that every AI agent gets.
- It runs on TradingAgents 0.7.1 and needs Python 3.11 or newer.
- Company news and insider transactions come from the framework's own vendor, because Investboard no
  longer offers them.
- Runs are no longer sent to Investboard, so `status` and `replay` are gone. A run that 0.3.0 left in
  `~/.tradingagents/investboard/outbox/` stays there as a JSON file; delete it when you no longer
  want it.

## Upstream

The vendor registers itself when this package is imported, so nothing in TradingAgents needs to change
for it to work. A thin optional shim that registers it automatically when the package is installed is
proposed upstream as [TauricResearch/TradingAgents#1365](https://github.com/TauricResearch/TradingAgents/pull/1365).
Whether or not it merges, `analyze` works as described above.

## License

Apache 2.0, see [LICENSE](LICENSE). TradingAgents is Apache 2.0 and belongs to
[Tauric Research](https://github.com/TauricResearch).

Investboard is a tool for investment strategy and analysis. Nothing it stores or shows is financial
advice, and it does not place orders.
