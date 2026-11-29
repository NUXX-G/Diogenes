"""Autenticación de los servidores locales (hands-mcp, casa-mcp, cerebro): token, y nada de confiar en 127.0.0.1.

Que una petición llegue por 127.0.0.1 no significa nada: cualquier web abierta en el navegador puede lanzarla (por eso se
rechaza todo lo que traiga `Origin`), un proxy mal puesto la puede reenviar (`X-Forwarded-*`) y un dominio puede
resolverse a 127.0.0.1 (`Host`). Los intentos fallidos se frenan también en local.
"""

from __future__ import annotations

import hmac
import re
import time
from collections import deque
from collections.abc import Callable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

MAX_FAILURES, FAILURE_WINDOW = 10, 60.0
FORWARDED = frozenset({b"forwarded", b"x-real-ip", b"via"})
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})


class TokenAuthMiddleware:
    """ASGI puro: rechaza toda petición sin el token correcto (comparación en tiempo constante)."""

    def __init__(
        self,
        app: ASGIApp,
        token: str,
        *,
        hosts: frozenset[str] = LOCAL_HOSTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not token:
            raise ValueError("token vacío: el servidor no arranca sin token")
        self._app = app
        self._token = token.encode()
        self._hosts = hosts
        self._clock = clock
        self._failures: deque[float] = deque(maxlen=MAX_FAILURES)

    def _problem(self, headers: list[tuple[bytes, bytes]]) -> tuple[int, str] | None:
        names = [name.lower() for name, _ in headers]
        if b"origin" in names:
            return 403, "los navegadores no pueden llamar aquí"
        if any(name in FORWARDED or name.startswith(b"x-forwarded") for name in names):
            return 403, "no se aceptan peticiones reenviadas"
        hosts = [value.decode("latin-1").casefold() for name, value in headers if name.lower() == b"host"]
        if len(hosts) != 1 or re.sub(r":\d{1,5}$", "", hosts[0]) not in self._hosts:
            return 403, "Host no permitido"
        tokens = [value for name, value in headers if name.lower() == b"authorization"]
        prefix = b"Bearer "
        candidate = tokens[0][len(prefix) :] if len(tokens) == 1 and tokens[0].startswith(prefix) else b""
        if hmac.compare_digest(candidate, self._token):
            return None
        now = self._clock()
        throttled = len(self._failures) == MAX_FAILURES and now - self._failures[0] < FAILURE_WINDOW
        self._failures.append(now)
        return (429, "demasiados intentos") if throttled else (401, "no autorizado")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] == "http" and (problem := self._problem(list(scope["headers"]))) is not None:
            await JSONResponse({"error": problem[1]}, status_code=problem[0])(scope, receive, send)
            return
        await self._app(scope, receive, send)
