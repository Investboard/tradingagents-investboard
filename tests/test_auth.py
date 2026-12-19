import importlib
import json
import os
import socket
import stat
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import httpx
import httpx2
import pytest
from mcp.shared.auth import OAuthToken

from tradingagents_investboard import auth
from tradingagents_investboard.auth import (
    CALLBACK_PORT,
    NOT_CONNECTED,
    FileTokenStorage,
    _CallbackServer,
    _provider,
)

HOME_VAR = "TRADINGAGENTS_INVESTBOARD_HOME"
ISSUER = "https://clerk.investboard.de"
TOKEN_ENDPOINT = f"{ISSUER}/oauth/token"
DISCOVERY_PATH = "/.well-known/oauth-authorization-server"


async def test_tokens_are_stored_owner_only(tmp_path):
    storage = FileTokenStorage(tmp_path / "tokens.json")
    assert await storage.get_tokens() is None

    await storage.set_tokens(OAuthToken(access_token="abc", token_type="Bearer"))

    assert stat.S_IMODE(os.stat(storage.path).st_mode) == 0o600
    stored = await storage.get_tokens()
    assert stored is not None
    assert stored.access_token == "abc"


async def test_the_token_directory_is_owner_only(tmp_path):
    """The tokens file sits in its own directory, which nobody else may read either.

    `TOKEN_DIR` is read from the environment at import time, so the module is
    reloaded around a temporary home and reloaded again afterwards.
    """
    previous = os.environ.get(HOME_VAR)
    os.environ[HOME_VAR] = str(tmp_path / "home")
    reloaded = importlib.reload(auth)
    try:
        storage = reloaded.FileTokenStorage()
        assert storage.path.parent == tmp_path / "home"

        await storage.set_tokens(OAuthToken(access_token="abc", token_type="Bearer"))

        assert stat.S_IMODE(os.stat(storage.path.parent).st_mode) == 0o700
        assert stat.S_IMODE(os.stat(storage.path).st_mode) == 0o600
    finally:
        if previous is None:
            os.environ.pop(HOME_VAR, None)
        else:
            os.environ[HOME_VAR] = previous
        importlib.reload(reloaded)


def test_building_a_provider_does_not_bind_the_callback_port(tmp_path):
    """The listener belongs to the moment the browser opens, not to the provider."""
    storage = FileTokenStorage(tmp_path / "tokens.json")
    _provider(storage)
    _provider(storage)

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # As the listener does: a connection closed seconds ago is not a listener.
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind(("127.0.0.1", CALLBACK_PORT))
    finally:
        probe.close()


APP = "https://app.example"
REQUEST = "openid offline_access investboard:use"


class Investboard:
    """Investboard and its authorization server, as the SDK meets them.

    The resource metadata advertises what an ordinary AI agent asks for, as the
    live server does, and the 401 carries no challenge, as the live REST
    addresses do. The browser is the person pressing Allow.
    """

    def __init__(self, monkeypatch, *, answer=(200, {"data": {}}), consent=None):
        self.answer = answer
        self.consent = consent or {"code": "code-1"}
        self.requests: list[httpx2.Request] = []
        self.authorize: dict[str, str] = {}
        self.registered: dict | None = None
        self.exchanged: dict[str, str] = {}
        transport = httpx2.MockTransport(self.respond)
        monkeypatch.setattr(
            auth,
            "create_mcp_http_client",
            lambda auth: httpx2.AsyncClient(transport=transport, auth=auth),
        )
        monkeypatch.setattr(auth.webbrowser, "open", self.allow)

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        url = str(request.url).split("?")[0]
        if url == f"{APP}{auth.CONNECT_PATH}":
            if request.headers.get("authorization") != "Bearer new-token":
                return httpx2.Response(401, json={"data": None, "error": {"message": "no"}})
            status, body = self.answer
            return httpx2.Response(status, json=body)
        if url == f"{APP}/.well-known/oauth-protected-resource/mcp":
            return httpx2.Response(
                200,
                json={
                    "resource": f"{APP}/mcp",
                    "authorization_servers": [ISSUER],
                    "scopes_supported": ["openid", "offline_access", "investboard:use"],
                },
            )
        if url == f"{ISSUER}/.well-known/oauth-authorization-server":
            return httpx2.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/oauth/authorize",
                    "token_endpoint": TOKEN_ENDPOINT,
                    "registration_endpoint": f"{ISSUER}/oauth/register",
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code", "refresh_token"],
                    "code_challenge_methods_supported": ["S256"],
                    "scopes_supported": ["openid", "offline_access", "portfolio:import"],
                    "authorization_response_iss_parameter_supported": True,
                },
            )
        if url == f"{ISSUER}/oauth/register":
            self.registered = json.loads(request.content)
            return httpx2.Response(201, json={**self.registered, "client_id": "client-1"})
        if url == TOKEN_ENDPOINT:
            self.exchanged = dict(urllib.parse.parse_qsl(request.content.decode()))
            return httpx2.Response(
                200,
                json={
                    "access_token": "new-token",
                    "token_type": "Bearer",
                    "expires_in": 86400,
                    "refresh_token": "refresh-1",
                },
            )
        raise AssertionError(f"unexpected request: {request.method} {url}")

    def allow(self, url: str) -> None:
        self.authorize = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        query = urllib.parse.urlencode(
            {**self.consent, "state": self.authorize["state"], "iss": ISSUER}
        )
        target = f"{self.authorize['redirect_uri']}?{query}"

        def press():
            try:
                urllib.request.urlopen(target, timeout=5).close()
            except urllib.error.HTTPError:
                pass  # the listener answers a refused consent with a 400

        threading.Thread(target=press, daemon=True).start()

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "TOKEN_DIR", tmp_path)
    monkeypatch.setenv("INVESTBOARD_BASE_URL", APP)
    return tmp_path / "tokens.json"


def test_connect_opens_the_browser_and_asks_for_the_one_permission(home, monkeypatch):
    """The whole sign-in, through the SDK's own flow."""
    server = Investboard(monkeypatch)

    auth.connect()

    # The SDK asks for the scopes Investboard publishes, so what this package
    # itself names is checked beside the request.
    assert auth.SIGN_IN_SCOPE == REQUEST
    assert server.registered is not None
    assert server.registered["scope"] == REQUEST
    assert server.authorize["scope"] == REQUEST
    # The token is issued for the resource Investboard checks it against.
    assert server.authorize["resource"] == f"{APP}/mcp"
    assert server.exchanged["resource"] == f"{APP}/mcp"
    stored = json.loads(home.read_text(encoding="utf-8"))
    assert stored["tokens"]["access_token"] == "new-token"
    assert stored["client"]["client_id"] == "client-1"
    assert auth.access_token() == "new-token"


def test_connect_never_opens_an_mcp_session(home, monkeypatch):
    """Investboard lets a guest open one, so it never leads to a sign-in."""
    server = Investboard(monkeypatch)

    auth.connect()

    assert "/mcp" not in server.paths()


def test_connect_replaces_a_stored_token_and_keeps_the_registration(home, monkeypatch):
    """An older token can answer the sign-in read and still be refused every data
    read. A second registration would be a second connection in Investboard."""
    _store(home.parent, monkeypatch, obtained_at=time.time(), access="old")
    data = json.loads(home.read_text(encoding="utf-8"))
    data["client"]["issuer"] = ISSUER
    home.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("INVESTBOARD_BASE_URL", APP)
    server = Investboard(monkeypatch)

    auth.connect()

    assert server.authorize["scope"] == REQUEST
    assert server.authorize["client_id"] == "client-1"
    assert server.registered is None
    assert auth.access_token() == "new-token"


def test_a_sign_in_that_is_given_up_keeps_the_connection_there_was(home, monkeypatch):
    _store(home.parent, monkeypatch, obtained_at=time.time(), access="old")
    monkeypatch.setenv("INVESTBOARD_BASE_URL", APP)
    Investboard(monkeypatch, consent={"error": "access_denied"})

    with pytest.raises(Exception, match="access_denied"):
        auth.connect()

    assert auth.access_token() == "old"


def test_an_owner_without_a_mandate_is_connected(home, monkeypatch):
    body = {"error": {"message": "No policy", "details": {"reason": "no_policy"}}}
    Investboard(monkeypatch, answer=(404, body))

    auth.connect()

    assert auth.access_token() == "new-token"


def test_a_refused_connection_says_why(home, monkeypatch):
    """Free holds one connection; the server says what to do about it."""
    message = "This plan allows one connected AI agent."
    body = {"error": {"message": message, "details": {"reason": "connection_limit"}}}
    Investboard(monkeypatch, answer=(403, body))

    with pytest.raises(RuntimeError, match=f"Signed in, but Investboard refused.*{message}"):
        auth.connect()


def test_a_connection_ended_in_investboard_is_told_where_to_allow_it_again(home, monkeypatch):
    """Access revoked there refuses every new token of this client. Signing in
    again cannot repair it, and a second registration would walk around it."""
    _store(home.parent, monkeypatch, obtained_at=time.time(), access="old")
    data = json.loads(home.read_text(encoding="utf-8"))
    data["client"]["issuer"] = ISSUER
    home.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("INVESTBOARD_BASE_URL", APP)
    body = {"error": {"message": "Authentication required"}}
    server = Investboard(monkeypatch, answer=(401, body))

    with pytest.raises(RuntimeError, match="Your AI agents.*Allow access again"):
        auth.connect()

    assert server.registered is None


def test_the_callback_records_the_code_the_state_and_the_issuer():
    """RFC 9207: Investboard returns `iss`, and the SDK checks it.

    Dropping the parameter here left the client unable to detect an
    authorization-server mix-up, so the redirect is read in full.
    """
    server = _CallbackServer(port=0)
    server.start()
    try:
        query = urllib.parse.urlencode({"code": "code-1", "state": "state-1", "iss": ISSUER})
        with urllib.request.urlopen(
            f"http://127.0.0.1:{server.port}/callback?{query}", timeout=5
        ) as response:
            assert response.status == 200
        result = server.wait(timeout=5)
    finally:
        server.stop()

    assert result.code == "code-1"
    assert result.state == "state-1"
    assert result.iss == ISSUER


def _store(tmp_path, monkeypatch, *, obtained_at, access="stored", refresh="refresh-1", **extra):
    monkeypatch.setattr(auth, "TOKEN_DIR", tmp_path)
    monkeypatch.setenv("INVESTBOARD_BASE_URL", "https://app.example")
    storage = auth.FileTokenStorage(tmp_path / "tokens.json")
    data = {
        "tokens": {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": 86400,
            "refresh_token": refresh,
        },
        "tokens_obtained_at": obtained_at,
        "client": {"client_id": "client-1", "redirect_uris": ["http://127.0.0.1:8765/callback"]},
    }
    data.update(extra)
    storage.write(data)
    return storage


def test_a_fresh_access_token_is_returned_without_a_request(tmp_path, monkeypatch):
    """A day-long token is used as it stands; the network is not touched."""
    _store(tmp_path, monkeypatch, obtained_at=time.time() - 60)

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"no request expected, got {request.url}")

    assert auth.access_token(transport=httpx.MockTransport(handler)) == "stored"


def test_an_expired_access_token_is_refreshed_in_a_fresh_process(tmp_path, monkeypatch):
    """The SDK's expiry state is in memory, so a new process must judge for itself.

    `tokens_obtained_at` is what makes that possible: a token stamped a day ago
    is spent, and the refresh token buys a new one without a browser.
    """
    storage = _store(tmp_path, monkeypatch, obtained_at=time.time() - 90_000)
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == DISCOVERY_PATH:
            seen["discovery"] = str(request.url)
            return httpx.Response(200, json={"issuer": ISSUER, "token_endpoint": TOKEN_ENDPOINT})
        seen["token_url"] = str(request.url)
        seen["body"] = dict(urllib.parse.parse_qsl(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "access_token": "refreshed",
                "token_type": "Bearer",
                "expires_in": 86400,
                "refresh_token": "refresh-2",
            },
        )

    assert auth.access_token(transport=httpx.MockTransport(handler)) == "refreshed"

    assert seen["discovery"] == f"https://app.example{DISCOVERY_PATH}"
    assert seen["token_url"] == TOKEN_ENDPOINT
    assert seen["body"] == {
        "grant_type": "refresh_token",
        "refresh_token": "refresh-1",
        "client_id": "client-1",
    }
    stored = json.loads(storage.path.read_text(encoding="utf-8"))
    assert stored["tokens"]["access_token"] == "refreshed"
    assert stored["tokens"]["refresh_token"] == "refresh-2"
    assert stored["tokens_obtained_at"] > time.time() - 60
    # Cached, so the next refresh is one request rather than two.
    assert stored["token_endpoint"] == TOKEN_ENDPOINT


def test_a_cached_token_endpoint_skips_discovery(tmp_path, monkeypatch):
    _store(
        tmp_path,
        monkeypatch,
        obtained_at=time.time() - 90_000,
        token_endpoint=TOKEN_ENDPOINT,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path != DISCOVERY_PATH
        return httpx.Response(
            200, json={"access_token": "refreshed", "token_type": "Bearer", "expires_in": 86400}
        )

    assert auth.access_token(transport=httpx.MockTransport(handler)) == "refreshed"


def test_a_kept_refresh_token_survives_a_response_that_omits_it(tmp_path, monkeypatch):
    """A server that does not rotate refresh tokens must not cost us ours."""
    storage = _store(
        tmp_path, monkeypatch, obtained_at=time.time() - 90_000, token_endpoint=TOKEN_ENDPOINT
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"access_token": "refreshed", "token_type": "Bearer", "expires_in": 86400}
        )

    auth.access_token(transport=httpx.MockTransport(handler))

    stored = json.loads(storage.path.read_text(encoding="utf-8"))
    assert stored["tokens"]["refresh_token"] == "refresh-1"


def test_a_confidential_client_sends_the_secret_it_was_issued(tmp_path, monkeypatch):
    """Registration settles how the client authenticates, and we have to obey it.

    This CLI asks to be a public PKCE client, but a server may register it as
    `client_secret_post` instead and then refuse every exchange that arrives
    without the secret. The user would read that refusal as a lost connection
    and reconnect straight into the same wall.
    """
    _store(
        tmp_path,
        monkeypatch,
        obtained_at=time.time() - 90_000,
        token_endpoint=TOKEN_ENDPOINT,
        client={
            "client_id": "client-1",
            "client_secret": "secret-1",
            "token_endpoint_auth_method": "client_secret_post",
            "redirect_uris": ["http://127.0.0.1:8765/callback"],
        },
    )
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = dict(urllib.parse.parse_qsl(request.content.decode()))
        return httpx.Response(
            200, json={"access_token": "refreshed", "token_type": "Bearer", "expires_in": 86400}
        )

    assert auth.access_token(transport=httpx.MockTransport(handler)) == "refreshed"

    assert seen["body"] == {
        "grant_type": "refresh_token",
        "refresh_token": "refresh-1",
        "client_id": "client-1",
        "client_secret": "secret-1",
    }


def test_a_failed_refresh_reads_as_not_connected(tmp_path, monkeypatch):
    """`invalid_grant` is the one refusal `connect` fixes: the token is spent."""
    _store(tmp_path, monkeypatch, obtained_at=time.time() - 90_000, token_endpoint=TOKEN_ENDPOINT)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(RuntimeError, match="tradingagents-investboard connect"):
        auth.access_token(transport=httpx.MockTransport(handler))


def _no_route(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("no route to host")


def _server_error(request: httpx.Request) -> httpx.Response:
    return httpx.Response(500, text="down")


def _another_refusal(request: httpx.Request) -> httpx.Response:
    return httpx.Response(400, json={"error": "invalid_request"})


@pytest.mark.parametrize("handler", [_no_route, _server_error, _another_refusal])
def test_a_refresh_that_got_no_answer_is_not_a_lost_connection(tmp_path, monkeypatch, handler):
    """Everything other than the refused grant is somebody else's problem.

    Reporting an outage as a lost connection sends the user through a browser
    round trip that cannot fix it, and leaves them believing a connection that
    still works is gone.
    """
    _store(tmp_path, monkeypatch, obtained_at=time.time() - 90_000, token_endpoint=TOKEN_ENDPOINT)

    with pytest.raises(RuntimeError) as excinfo:
        auth.access_token(transport=httpx.MockTransport(handler))

    assert str(excinfo.value) == auth.UNREACHABLE
    # And it does not send the user to the browser to fix somebody else's outage.
    assert "tradingagents-investboard connect" not in str(excinfo.value)


def test_no_stored_token_reads_as_not_connected(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "TOKEN_DIR", tmp_path / "empty")

    with pytest.raises(RuntimeError) as excinfo:
        auth.access_token()

    assert str(excinfo.value) == NOT_CONNECTED
