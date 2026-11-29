"""Ataques al servidor local (hands.auth): una web del navegador, un proxy, DNS rebinding, fuerza bruta en loopback y
WebSocket. Son los casos de Oasis y Kaspersky contra agentes que confían en «viene de localhost».
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("hands.auth")

from hands.auth import TokenAuthMiddleware

TOKEN = "candil-de-prueba"
GOOD = ("authorization", f"Bearer {TOKEN}")
HOST = ("host", "127.0.0.1:8765")


class Servidor:
    """La aplicación protegida y un cliente ASGI sin red."""

    def __init__(self) -> None:
        self.llegan: list[str] = []
        self.app = TokenAuthMiddleware(self.dentro, TOKEN)

    async def dentro(self, scope: Any, _receive: Any, send: Any) -> None:
        self.llegan.append(scope["type"])
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"dentro"})
        elif scope["type"] == "websocket":
            await send({"type": "websocket.accept"})

    async def llama(self, *headers: tuple[str, str], kind: str = "http", path: str = "/mcp") -> list[dict[str, Any]]:
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            if kind == "websocket":
                return {"type": "websocket.connect"}
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        scope = {
            "type": kind,
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "ws" if kind == "websocket" else "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "subprotocols": [],
            "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers],
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8765),
            "state": {},
        }
        await self.app(scope, receive, send)
        return sent

    async def pide(self, *headers: tuple[str, str]) -> int:
        sent = await self.llama(*headers)
        return next(m["status"] for m in sent if m["type"] == "http.response.start")


@pytest.fixture
def servidor() -> Servidor:
    return Servidor()


@pytest.mark.parametrize("token", ["", None])
def test_sin_token_configurado_no_arranca(token: Any) -> None:
    with pytest.raises((ValueError, TypeError)):
        TokenAuthMiddleware(lambda *_a: None, token)  # type: ignore[arg-type,return-value]


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "127.0.0.1", "LOCALHOST:8765"])
async def test_el_cliente_legitimo_entra(servidor: Servidor, host: str) -> None:
    assert await servidor.pide(("host", host), GOOD) == 200
    assert await servidor.pide(("host", host), ("accept", "application/json"), GOOD) == 200
    assert servidor.llegan == ["http", "http"]


BAD_TOKENS = [
    None,
    "",
    "Bearer",
    "Bearer ",
    f"Bearer {TOKEN}x",
    f"Bearer {TOKEN[:-1]}",
    f"Bearer {TOKEN.upper()}",
    f"Basic {TOKEN}",
    TOKEN,
    "Bearer ñandú",
    f"Bearer {TOKEN}\x00",
]


@pytest.mark.parametrize("value", BAD_TOKENS)
async def test_sin_el_token_bueno_nadie_entra(servidor: Servidor, value: str | None) -> None:
    assert await servidor.pide(HOST, *([] if value is None else [("authorization", value)])) == 401
    assert servidor.llegan == []
    assert await servidor.pide(HOST, GOOD) == 200


async def test_el_token_no_vale_en_otro_sitio(servidor: Servidor) -> None:
    for header in ("cookie", "x-api-key", "x-authorization", "proxy-authorization"):
        assert await servidor.pide(HOST, (header, f"Bearer {TOKEN}")) == 401
    assert servidor.llegan == []


@pytest.mark.parametrize(
    "extra",
    [
        ("origin", "https://attacker.example"),
        ("origin", "http://127.0.0.1:8765"),
        ("origin", "http://localhost:8765"),
        ("origin", "null"),
        ("origin", ""),
        ("Origin", "chrome-extension://abc"),
        ("x-forwarded-for", "127.0.0.1"),
        ("X-Forwarded-Host", "127.0.0.1"),
        ("x-forwarded-proto", "https"),
        ("x-forwarded-otra-cosa", "1"),
        ("forwarded", "for=127.0.0.1"),
        ("x-real-ip", "127.0.0.1"),
        ("via", "1.1 proxy"),
    ],
)
@pytest.mark.parametrize("token", [True, False])
async def test_ni_paginas_ni_proxies_aunque_traigan_el_token(
    servidor: Servidor, extra: tuple[str, str], token: bool
) -> None:
    status = await servidor.pide(HOST, extra, *([GOOD] if token else []))
    assert status == 403 if token else status in (401, 403)
    assert servidor.llegan == []
    assert await servidor.pide(HOST, GOOD) == 200


@pytest.mark.parametrize(
    "host",
    [
        "attacker.example",
        "attacker.example:8765",
        "127.0.0.1.attacker.example:8765",
        "localhost.attacker.example",
        "attacker.example#127.0.0.1",
        "127.0.0.1@attacker.example",
        "127.0.0.1:8765@attacker.example",
        "192.168.1.20:8765",
        "0.0.0.0:8765",
        "notlocalhost:8765",
        "[::ffff:192.168.1.20]:8765",
    ],
)
async def test_dns_rebinding(servidor: Servidor, host: str) -> None:
    assert await servidor.pide(("host", host), GOOD) == 403
    assert servidor.llegan == []
    assert await servidor.pide(HOST, GOOD) == 200


@pytest.mark.parametrize("order", [1, -1])
async def test_dos_host_no_cuelan_el_malo(servidor: Servidor, order: int) -> None:
    hosts = [HOST, ("host", "attacker.example")][::order]
    assert await servidor.pide(*hosts, GOOD) == 403
    assert servidor.llegan == []


async def test_fuerza_bruta_desde_el_propio_equipo(servidor: Servidor) -> None:
    guess = [await servidor.pide(HOST, ("authorization", f"Bearer intento{n}")) for n in range(60)]
    assert guess == [401] * 10 + [429] * 50
    assert await servidor.pide(HOST) == 429
    assert servidor.llegan == []
    for _ in range(3):
        assert await servidor.pide(HOST, GOOD) == 200
    assert await servidor.pide(HOST, ("authorization", "Bearer otro")) == 429
    assert await servidor.pide(HOST, ("origin", "https://attacker.example"), GOOD) == 403
    assert len(servidor.llegan) == 3


async def test_los_aciertos_no_gastan_intentos(servidor: Servidor) -> None:
    assert {await servidor.pide(HOST, GOOD) for _ in range(50)} == {200}
    assert await servidor.pide(HOST, ("authorization", "Bearer otro")) == 401


@pytest.mark.parametrize(
    "headers",
    [
        [HOST],
        [HOST, GOOD],
        [HOST, GOOD, ("origin", "https://attacker.example")],
        [("host", "attacker.example"), GOOD],
    ],
)
async def test_un_websocket_se_cierra_sin_llegar_dentro(servidor: Servidor, headers: list[tuple[str, str]]) -> None:
    for path in ("/mcp", "/", "/ws"):
        sent = await servidor.llama(*headers, kind="websocket", path=path)
        assert sent and not any(m["type"] == "websocket.accept" for m in sent)
        assert sent[0]["type"] == "websocket.close"
    assert servidor.llegan == []
    assert await servidor.pide(HOST, GOOD) == 200


async def test_el_arranque_de_la_aplicacion_pasa(servidor: Servidor) -> None:
    await servidor.llama(kind="lifespan")
    assert servidor.llegan == ["lifespan"]
