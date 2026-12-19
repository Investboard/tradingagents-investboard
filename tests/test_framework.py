import sys
import types
from importlib.machinery import ModuleSpec

import pytest

from tradingagents_investboard import _framework


def test_the_installed_framework_is_recognised():
    # The dev environment installs TauricResearch's framework from its tag.
    assert _framework.missing() is None


def test_no_framework_at_all_names_the_install_command(monkeypatch):
    def refuse(name):
        raise ImportError(name)

    monkeypatch.setattr(_framework, "import_module", refuse)

    message = _framework.missing()

    assert message is not None
    assert _framework.INSTALL_COMMAND in message
    assert "TauricResearch" in message


def install(monkeypatch, *modules):
    """Replace the installed framework with bare modules of these names."""
    for name in [n for n in sys.modules if n.split(".")[0] == "tradingagents"]:
        monkeypatch.delitem(sys.modules, name)
    for name in ("tradingagents", *modules):
        module = types.ModuleType(name)
        module.__path__ = []
        module.__spec__ = ModuleSpec(name, None, is_package=True)
        monkeypatch.setitem(sys.modules, name, module)


def test_the_pypi_namesake_is_told_apart_from_the_framework(monkeypatch):
    # A package called `tradingagents` that lacks the vendor table is the
    # unrelated project that owns the name on PyPI, not the framework.
    install(monkeypatch)

    message = _framework.missing()

    assert message is not None
    assert "different project" in message
    assert _framework.INSTALL_COMMAND in message


@pytest.mark.parametrize("table", ["interface", "router"], ids=["up to 0.5.0", "0.5.1"])
def test_an_older_framework_is_told_to_update(monkeypatch, table):
    # 0.5.1 has the router already, without the error a refused read needs.
    install(monkeypatch, "tradingagents.dataflows", f"tradingagents.dataflows.{table}")

    message = _framework.missing()

    assert message is not None
    assert "too old" in message
    assert _framework.INSTALL_COMMAND in message


def test_require_raises_with_the_same_message(monkeypatch):
    monkeypatch.setattr(_framework, "missing", lambda: "not here")
    with pytest.raises(_framework.FrameworkMissing, match="not here"):
        _framework.require()
