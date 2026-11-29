"""Catálogo de modelos (`configuracion/modelos.json`) y reparto: cuál piensa y cuál le sustituye si falla."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from core.llm.base import LLMError, LLMProvider, LLMResponse, Message, ToolSpec, WarmableLLM
from core.llm.claude_cli import ClaudeCliProvider
from core.llm.ollama import OllamaProvider
from core.llm.openai_compat import OpenAICompatProvider, is_loopback

CONFIG_DIR = Path("configuracion")
# Cambiar de modelo en la gráfica cuesta 7-10 s (medido): si uno mayor está recién usado, hace también lo pequeño.
STICKY_SECONDS = 60.0
REST_SECONDS = 60.0  # un modelo que acaba de fallar no se vuelve a probar hasta pasado este tiempo
CLOUD_SUFFIXES = ("-cloud", ":cloud")
USAGE = "Uso: /modelo · /modelo <nombre>"


@dataclass(frozen=True)
class Entry:
    name: str
    provider: LLMProvider
    cloud: bool  # lo que se le manda sale de este equipo
    model: str
    vram_gb: float = 0.0  # la gráfica que pide; con menos, se usa el siguiente de su nivel


def gpu_gb() -> float:
    """Memoria de la gráfica NVIDIA, o 0 si no hay."""
    tool = shutil.which("nvidia-smi")
    if tool is None:
        return 0.0
    try:
        out = subprocess.run(
            [tool, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout
        return max(float(line) for line in out.split()) / 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def _provider(name: str, spec: Mapping[str, Any], env: Mapping[str, str]) -> Entry:
    kind = spec.get("tipo")
    model = str(spec.get("modelo") or "")
    if kind == "ollama":
        ollama = OllamaProvider.from_env(env)
        if "contexto" in spec:
            ollama.set_context(int(spec["contexto"]))
        if model:
            ollama.model = model
        # los modelos «-cloud» de Ollama se piden al servidor local, pero piensan fuera
        remote = not is_loopback(ollama.base_url) or ollama.model.endswith(CLOUD_SUFFIXES)
        return Entry(name, ollama, remote, ollama.model, float(spec.get("vram_gb") or 0))
    cloud_model = model.endswith(CLOUD_SUFFIXES)
    if not model:
        raise LLMError(f"modelos.json: a «{name}» le falta «modelo».")
    if kind == "claude":
        return Entry(name, ClaudeCliProvider(model), True, model)
    if kind == "openai":
        url = str(spec.get("url") or "")
        # la clave no va en el fichero: se dice en qué variable está
        key = env.get(str(spec.get("clave_en") or ""), "")
        return Entry(name, OpenAICompatProvider(url, model, api_key=key), not is_loopback(url) or cloud_model, model)
    raise LLMError(f"modelos.json: «{name}» tiene un tipo que no conozco ({kind}).")


class Models:
    """Un `LLMProvider` que usa el modelo elegido y, si falla, el siguiente de la lista. Si el dueño elige uno local con
    `/modelo`, no se cae nunca hacia la nube."""

    def __init__(
        self,
        entries: list[Entry],
        *,
        on_note: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        levels: Mapping[str, list[str]] | None = None,
        gpu: Callable[[], float] = gpu_gb,
    ) -> None:
        if not entries:
            raise LLMError("No hay ningún modelo activo en modelos.json.")
        self._entries = entries
        self._levels = dict(levels or {})
        self._level = "medio"
        self._game = False
        self._warm: tuple[Entry, float] | None = None  # el último mayor que se usó, y hasta cuándo sigue cargado
        self._last = ""  # con cuál se pensó la última vez
        self._gpu = gpu() if any(e.vram_gb for e in entries) else 0.0
        self._tasks: set[asyncio.Task[None]] = set()
        self._chosen: Entry | None = None
        self._resting: dict[str, float] = {}
        self._on_note = on_note
        self._clock = clock

    @classmethod
    def load(
        cls,
        directory: Path = CONFIG_DIR,
        env: Mapping[str, str] | None = None,
        on_note: Callable[[str], None] | None = None,
    ) -> Models:
        env = os.environ if env is None else env
        for name in ("modelos.json", "modelos.example.json"):
            file = directory / name
            if file.is_file():
                try:
                    data = json.loads(file.read_text(encoding="utf-8"))
                    order = [(str(n), dict(data["modelos"][n])) for n in data["orden"]]
                    cloud = data.get("nube") is True
                    active = {n for n, _ in order}
                    levels = {str(k): [str(n) for n in v if n in active] for k, v in data.get("niveles", {}).items()}
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise LLMError(f"{file} no se entiende ({type(exc).__name__}).") from exc
                entries = [_provider(n, spec, env) for n, spec in order]
                blocked = [e.name for e in entries if e.cloud and not cloud]
                if blocked:
                    raise LLMError(
                        f"{', '.join(blocked)}: lo que le digas saldría de este equipo. "
                        f'Para permitirlo, pon "nube": true en {file}.'
                    )
                return cls(entries, on_note=on_note, levels=levels)
        raise LLMError(f"No hay modelos.json ni modelos.example.json en {directory}.")

    @property
    def model(self) -> str:
        entry = self._chain()[0]
        return f"{entry.name}: {entry.model}"

    def _chain(self) -> list[Entry]:
        chosen = self._chosen
        if chosen is None:
            level = "medio" if self._game and self._level == "grande" else self._level
            names = self._levels.get(level, [])
            first = [e for n in names for e in self._entries if e.name == n and (self._game or e.vram_gb <= self._gpu)]
            if self._warm and not self._game and level != "grande" and self._clock() < self._warm[1]:
                first.insert(0, self._warm[0])
            return first + [e for e in self._entries if e not in first]
        return [chosen, *(e for e in self._entries if e is not chosen and (chosen.cloud or not e.cloud))]

    def use_level(self, level: str) -> None:
        self._level = level

    async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        chain = self._chain()
        now = self._clock()
        awake = [e for e in chain if self._resting.get(e.name, 0.0) <= now] or chain
        last = LLMError("No hay ningún modelo activo.")
        for i, entry in enumerate(awake):
            if i and self._on_note:
                self._on_note(f"  ⚠ {last} Sigo con {entry.name}{' (en la nube)' if entry.cloud else ''}.")
            try:
                response = await entry.provider.chat(messages, tools)
            except LLMError as exc:
                last = exc
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                last = LLMError(f"{entry.name} ha fallado ({type(exc).__name__}).")
            else:
                self._resting.pop(entry.name, None)
                if entry.vram_gb and self._level == "grande":
                    self._warm = (entry, self._clock() + STICKY_SECONDS)
                self._last = f"{entry.name}: {entry.model}"
                return response
            self._resting[entry.name] = self._clock() + REST_SECONDS
        raise last

    @property
    def warmable(self) -> bool:
        return isinstance(self._chain()[0].provider, WarmableLLM)

    async def warm(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        provider = self._chain()[0].provider
        return await provider.warm(messages, tools) if isinstance(provider, WarmableLLM) else LLMResponse("")

    def command(self, line: str) -> str | None:
        """`/modelo` enseña la lista y `/modelo <nombre>` elige. `/modelo auto` vuelve al reparto por tarea y `/juego` suelta la gráfica.
        None si la línea no es de esto."""
        if line.strip().lower() in ("/juego", "modo juego", "activa el modo juego", "quita el modo juego"):
            return self._toggle_game("quita" not in line and not self._game)
        parts = line.split()
        if not parts or parts[0].lower() != "/modelo":
            return None
        if len(parts) == 1:
            now = self._chain()[0]
            rows = (
                f"{'→' if e is now else ' '} {e.name} · {e.model}{' · nube' if e.cloud else ''}" for e in self._entries
            )
            return "\n".join(rows)
        if parts[1].lower() == "auto":
            self._chosen = None
            return "Vuelvo a elegir el modelo según la tarea."
        found = next((e for e in self._entries if e.name.lower() == parts[1].lower()), None)
        if len(parts) > 2 or found is None:
            return f"No hay ningún modelo «{' '.join(parts[1:])}». {USAGE}"
        self._chosen = found
        self._resting.pop(found.name, None)
        return f"Ahora pienso con {self.model}{' (en la nube)' if found.cloud else ''}."

    def _toggle_game(self, on: bool) -> str:
        self._game = on
        for entry in self._entries:
            if isinstance(entry.provider, OllamaProvider):
                entry.provider.set_cpu_only(on)
                task = asyncio.get_running_loop().create_task(entry.provider.unload())
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        return "Modo juego: suelto la gráfica y pienso con la CPU." if on else "Fuera del modo juego."

    @property
    def any_cloud(self) -> bool:
        """¿Puede salir de este equipo lo que se le diga al modelo?"""
        return any(e.cloud for e in self._entries)

    @property
    def gaming(self) -> bool:
        return self._game

    @property
    def last(self) -> str:
        return self._last

    async def aclose(self) -> None:
        for entry in self._entries:
            close = getattr(entry.provider, "aclose", None)
            if close is not None:
                await close()
