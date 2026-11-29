"""Un proceso aparte con el que se habla por líneas JSON (voz, overlay). Si se cae, Diogenes sigue."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
from collections.abc import Callable
from typing import Any

MAX_LINE = 1 << 20


class Child:
    def __init__(self, module: str, on_event: Callable[[dict[str, Any]], None], env: dict[str, str]) -> None:
        self._module = module
        self._on_event = on_event
        self._env = {**env, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            self._module,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=self._env,
            limit=MAX_LINE,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        while line := await self._process.stdout.readline():
            with contextlib.suppress(ValueError):  # algo que no es nuestro (avisos de una biblioteca)
                event = json.loads(line)
                if isinstance(event, dict):
                    self._on_event(event)
        self._on_event({"ev": "fin"})

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.returncode is None

    def send(self, **message: Any) -> None:
        if self.alive and self._process is not None and self._process.stdin is not None:
            with contextlib.suppress(OSError, RuntimeError):
                self._process.stdin.write(json.dumps(message).encode() + b"\n")

    async def stop(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
        if self.alive and self._process is not None:
            with contextlib.suppress(ProcessLookupError):
                self._process.kill()
            await self._process.wait()
        if self._process is not None:  # en Windows, las tuberías sin cerrar sueltan avisos al salir
            transport = getattr(self._process, "_transport", None)
            if transport is not None:
                transport.close()
