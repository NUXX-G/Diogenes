"""Registro de auditoría por nodo: una línea JSON por decisión, encadenadas por hash y firmadas con la clave del nodo.

Nunca guarda textos privados ni secretos. El número y el hash de la última línea se guardan fuera del fichero, así que
truncar el final o borrarlo también se nota.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets as random
import threading
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.trust.factors import Clock
from core.trust.identity import Origin
from core.trust.inspect import has_secret
from core.trust.policy import Action, Level
from core.trust.provenance import worst
from core.trust.secrets import SecretStore

PRIVATE = frozenset({"texto", "cuerpo", "contenido", "mensaje", "codigo", "consulta", "asunto", "nota"})
MAX_TEXT = 80
CUT = "corte"


class Audit:
    def __init__(self, file: Path | None, secrets: SecretStore, node: str, *, clock: Clock = time.time) -> None:
        self._file = file
        self._secrets = secrets
        self._node = node
        self._clock = clock
        self._mutex = threading.Lock()
        self._memory: list[str] = []  # sin fichero (tests y banco)
        self._key = Ed25519PrivateKey.from_private_bytes(self._secret("clave"))
        self._salt = self._secret("sal")

    def _secret(self, name: str) -> bytes:
        stored = self._secrets.get(f"auditoria_{name}:{self._node}")
        if stored is None:
            stored = random.token_hex(32)
            self._secrets.set(f"auditoria_{name}:{self._node}", stored)
        return bytes.fromhex(stored)

    def public_key(self) -> bytes:
        return self._key.public_key().public_bytes_raw()

    # --- escribir -------------------------------------------------------------------------------------------------------

    def _redact(self, name: str, value: Any, known: tuple[str, ...]) -> Any:
        if isinstance(value, dict):
            return {
                self._redact("", str(k), known): self._redact(str(k), v, known) for k, v in list(value.items())[:20]
            }
        if isinstance(value, (list, tuple)):
            return [self._redact(name, v, known) for v in list(value)[:10]]
        private = name.casefold() in PRIVATE
        if not private and (value is None or isinstance(value, (bool, int, float))):
            return value
        text = value if isinstance(value, str) else repr(value)
        if has_secret(text, known):
            return "<secreto>"
        if private or len(text) > MAX_TEXT:
            return f"<{len(text)}:{hmac.new(self._salt, text.encode(), 'sha256').hexdigest()[:12]}>"
        return re.sub(r"[?#].*", "?…", text, flags=re.DOTALL) if "://" in text else text

    def record(
        self,
        *,
        origin: Origin,
        action: Action,
        level: Level,
        result: str,
        reasons: tuple[str, ...] = (),
        secrets_known: tuple[str, ...] = (),
        **extra: Any,
    ) -> dict[str, Any]:
        body = {
            "canal": origin.channel.value,
            "usuario": origin.user,
            "nodo": action.node,
            "herramienta": self._redact("", action.tool, secrets_known),
            "nivel": level.name,
            "procedencia": worst(action.sources.values()).value,
            "resultado": self._redact("", result, secrets_known),
            "motivos": self._redact("", list(reasons), secrets_known),
            "args": self._redact("", dict(action.args), secrets_known),
            **self._redact("", extra, secrets_known),
        }
        with self._mutex:
            return self._append(body)

    def _append(self, body: Mapping[str, Any], *, n: int | None = None, previous: str | None = None) -> dict[str, Any]:
        last_n, last_hash = self._head()
        line = {
            "n": last_n + 1 if n is None else n,
            "ts": round(self._clock(), 3),
            **body,
            "ant": last_hash if previous is None else previous,
        }
        line["hash"] = _hash(line)
        line["firma"] = base64.b64encode(self._key.sign(line["hash"].encode())).decode()
        raw = json.dumps(line, ensure_ascii=False)
        if self._file is None:
            self._memory.append(raw)
        else:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            with self._file.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(raw + "\n")
        if n is None:
            self._secrets.set(f"auditoria_fin:{self._node}", f"{line['n']}:{line['hash']}")
        return line

    def _head(self) -> tuple[int, str]:
        n, _, digest = (self._secrets.get(f"auditoria_fin:{self._node}") or "0:").partition(":")
        return int(n), digest

    # --- leer -----------------------------------------------------------------------------------------------------------

    def _raw(self) -> list[str]:
        if self._file is None:
            return list(self._memory)
        return self._file.read_text(encoding="utf-8", errors="replace").splitlines() if self._file.is_file() else []

    def _lines(self) -> Iterator[dict[str, Any]]:
        for raw in self._raw():
            try:
                line = json.loads(raw)
            except (ValueError, RecursionError):
                line = {}
            yield line if isinstance(line, dict) else {}

    def verify(self) -> int | None:
        """El número de la primera línea mala (cambiada, borrada, metida, reordenada o truncada), o None si está bien."""
        n, previous = 0, ""
        for position, line in enumerate(self._lines(), start=1):
            number = line.get("n")
            if position == 1 and line.get("resultado") == CUT and isinstance(number, int):
                n, previous = number - 1, str(line.get("ant"))
            n += 1
            if line.get("n") != n or line.get("ant") != previous or not self._signed(line):
                return n
            previous = str(line.get("enlaza", line["hash"]))
        return None if (n, previous) == self._head() else n + 1

    def _signed(self, line: Mapping[str, Any]) -> bool:
        body = {k: v for k, v in line.items() if k not in ("hash", "firma")}
        try:
            signature = base64.b64decode(str(line.get("firma")), validate=True)
            self._key.public_key().verify(signature, str(line.get("hash")).encode())
        except (InvalidSignature, ValueError):
            return False
        return line.get("hash") == _hash(body)

    def since(self, n: int, user: str | None = None) -> list[dict[str, Any]]:
        return [x for x in self._lines() if x.get("n", 0) > n and user in (None, x.get("usuario"))]

    def prune(self, before_ts: float) -> int:
        """Borra lo anterior a esa fecha (nunca la última línea) y deja en su sitio una línea de corte firmada."""
        with self._mutex:
            lines = list(self._lines())
            old = [x for x in lines[:-1] if float(x.get("ts", 0)) < before_ts]
            if not old or self.verify() is not None:
                return 0  # un registro alterado no se toca: es la prueba
            keep = self._raw()[len(old) :]
            self._rewrite([])
            # La línea de corte ocupa el número de la última borrada y enlaza con la siguiente
            self._append(
                {"resultado": CUT, "enlaza": old[-1].get("enlaza", old[-1]["hash"])}, n=old[-1]["n"], previous=""
            )
            self._rewrite([*self._raw(), *keep])
            return len(old)

    def _rewrite(self, raw: list[str]) -> None:
        if self._file is None:
            self._memory = raw
            return
        temp = self._file.with_name(self._file.name + ".tmp")
        temp.write_text("".join(f"{line}\n" for line in raw), encoding="utf-8", newline="\n")
        os.replace(temp, self._file)


def _hash(body: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
