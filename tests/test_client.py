import json

import httpx
import pytest

from tradingagents_investboard.client import InvestboardApiError, InvestboardClient


def make_client(handler):
    transport = httpx.MockTransport(handler)
    return InvestboardClient("https://app.example", "tok", transport=transport)


def test_a_registration_is_posted_with_the_bearer():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            201, json={"data": {"created": True}, "error": None, "meta": {"idempotent": False}}
        )

    assert make_client(handler).register_subject("NVDA") == {"created": True}
    assert seen == {
        "auth": "Bearer tok",
        "path": "/api/v1/agent/subjects",
        "body": {"ticker": "NVDA"},
    }


def refusing(status, reason, message="m"):
    def handler(request: httpx.Request) -> httpx.Response:
        error = {"code": "X", "message": message, "details": {"reason": reason}}
        return httpx.Response(status, json={"data": None, "error": error, "meta": {}})

    return make_client(handler)


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "unauthorized"),
        (402, "access_paused"),
        (403, "subject_out_of_scope"),
        (422, "subject_unresolvable"),
        (429, "daily_cap_reached"),
    ],
)
def test_a_refusal_keeps_its_status_and_reason(status, code):
    with pytest.raises(InvestboardApiError) as excinfo:
        refusing(status, code).get_policy()
    assert excinfo.value.status == status
    assert excinfo.value.reason == code


def test_a_connection_that_lacks_the_permission_is_told_to_connect_again():
    """The server's own sentence names no command."""
    with pytest.raises(InvestboardApiError) as excinfo:
        refusing(403, "insufficient_scope").get_position("SAP.DE")
    assert "Run: tradingagents-investboard connect" in excinfo.value.message


def test_a_connection_investboard_no_longer_accepts_names_both_ways_back():
    """Once access is revoked there, a new sign-in alone is refused as well."""
    with pytest.raises(InvestboardApiError) as excinfo:
        refusing(401, "unauthorized", "Authentication required").get_policy()
    assert "Allow access again" in excinfo.value.message
    assert "run: tradingagents-investboard connect" in excinfo.value.message


def test_the_ohlcv_read_returns_the_csv_text_and_a_refusal_still_reads_the_envelope():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/agent/data/ohlcv"
        assert request.url.params["from"] == "2026-06-01"
        if request.url.params["ticker"] == "SAP.DE":
            return httpx.Response(200, text="# Stock data\n", headers={"content-type": "text/csv"})
        return httpx.Response(
            403,
            json={
                "data": None,
                "error": {
                    "code": "FORBIDDEN",
                    "message": "not yours",
                    "details": {"reason": "subject_out_of_scope", "hint": "register it"},
                },
                "meta": {},
            },
        )

    client = make_client(handler)
    assert client.get_ohlcv("SAP.DE", "2026-06-01", "2026-09-08") == "# Stock data\n"
    with pytest.raises(InvestboardApiError) as raised:
        client.get_ohlcv("BAS.DE", "2026-06-01", "2026-09-08")
    assert raised.value.reason == "subject_out_of_scope"


def test_the_json_reads_unwrap_data():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"data": {"path": request.url.path}, "error": None, "meta": {}}
        )

    client = make_client(handler)
    fundamentals = client.get_fundamentals("SAP.DE", "2026-09-08")
    assert fundamentals["path"] == "/api/v1/agent/data/fundamentals"
    assert client.get_statements("SAP.DE", "income", "quarterly")["path"].endswith("/statements")
    assert client.register_subject("SAP.DE")["path"].endswith("/subjects")
    assert client.get_policy()["path"].endswith("/context/policy")
    assert client.get_position("SAP.DE")["path"].endswith("/context/position")
