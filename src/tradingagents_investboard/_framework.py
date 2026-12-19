"""Whether the TradingAgents framework is installed, and what to run when it is not.

The framework is NOT a declared dependency of this package, on purpose. It is
not published on PyPI: the PyPI project named ``tradingagents`` is an unrelated
one, so declaring that name would install a stranger's code, and PyPI refuses
the direct Git reference that would name the right one. Whoever runs
TradingAgents already has it, from the clone they run it from, so this package
checks for it when ``analyze`` starts and says exactly what to do otherwise.
``connect`` needs no framework and never asks.
"""

from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec

# The tag this release is tested against. It is also the last line this package
# can plug into: TradingAgents 1.0 is no longer a Python package.
FRAMEWORK_TAG = "v0.7.1"
INSTALL_COMMAND = (
    "pip install git+https://github.com/TauricResearch/TradingAgents.git@" + FRAMEWORK_TAG
)


class FrameworkMissing(RuntimeError):
    """The framework is absent, too old, or the installed ``tradingagents`` is not it."""


def _has(module: str, name: str) -> bool:
    try:
        return hasattr(import_module(module), name)
    except ImportError:
        return False


def _is_an_older_release() -> bool:
    """Up to 0.5.0 the vendor table sat in ``dataflows.interface``.

    0.5.1 already has the router, but not the error this package answers with.
    """
    try:
        return any(
            find_spec(f"tradingagents.dataflows.{name}") is not None
            for name in ("interface", "router")
        )
    except ImportError:
        return False


def missing() -> str | None:
    """One actionable sentence when the framework cannot be used, else None."""
    try:
        import_module("tradingagents")
    except ImportError:
        return (
            "TradingAgents is not installed. It is TauricResearch's framework and is "
            f"not on PyPI; install it with: {INSTALL_COMMAND}"
        )
    if _has("tradingagents.dataflows.router", "VENDOR_METHODS") and _has(
        "tradingagents.dataflows.errors", "VendorUnavailableError"
    ):
        return None
    if _is_an_older_release():
        return (
            "The installed TradingAgents is too old for this release, which needs "
            f"{FRAMEWORK_TAG}. Update it with: {INSTALL_COMMAND}"
        )
    return (
        "The installed package named 'tradingagents' is a different project from "
        "TauricResearch's framework (the PyPI name belongs to someone else). "
        f"Remove it and install the framework with: {INSTALL_COMMAND}"
    )


def require() -> None:
    """Raise ``FrameworkMissing`` with the sentence ``missing`` would give."""
    message = missing()
    if message is not None:
        raise FrameworkMissing(message)
