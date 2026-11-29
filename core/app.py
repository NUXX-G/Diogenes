"""Todo lo que rodea a la sesión: voz, personaje, atajos y el arranque de hands en un solo proceso padre."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any

from core.child import Child
from core.hotkey import HotkeyListener, parse_combo
from core.session import Session
from core.voice.text import is_stop, yes_or_no

CONFIG_DIR = Path("configuracion")
DEFAULTS = {"hablar": "ctrl+alt+espacio", "escribir": "ctrl+alt+d"}
# Los procesos de voz y de ventana no necesitan ninguna clave.
_PRIVATE = ("TOKEN", "KEY", "SECRET", "PASSWORD", "ANTHROPIC", "CLAUDE")


def public_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not any(word in k.upper() for word in _PRIVATE)}


def load_hotkeys(directory: Path = CONFIG_DIR) -> dict[str, str]:
    combos = dict(DEFAULTS)
    for name in ("atajos.json", "atajos.example.json"):
        if (directory / name).is_file():
            data = json.loads((directory / name).read_text(encoding="utf-8")).get("atajos", {})
            for key in combos:
                with contextlib.suppress(ValueError):
                    parse_combo(str(data.get(key, "")))
                    combos[key] = str(data[key])
            break
    return combos


def vocabulary(index: Path = Path("data/apps-index.json")) -> str:
    """Los nombres que el reconocedor tiene que conocer: las apps y juegos del equipo, los más raros primero."""
    try:
        data = json.loads(index.read_text(encoding="utf-8"))
        rows = data.get("entries") or data.get("apps") or data.get("entradas") or []
        names = [
            (str(r.get("source") or r.get("origen") or ""), str(r.get("name") or r.get("nombre") or "")) for r in rows
        ]
    except (OSError, ValueError, AttributeError):
        return ""
    games = [n for source, n in names if source.lower() in ("steam", "epic")]
    short = [n for _, n in names if 3 < len(n) < 24 and "." not in n]
    return ", ".join(dict.fromkeys([*games, *short]))[:600]


class Presence:
    """Une la sesión con la voz y el personaje. Cualquiera de los dos puede faltar o caerse."""

    def __init__(self, *, voice: bool, overlay: bool, write: Any = print) -> None:
        env = public_environment()
        self._voice = Child("core.voice.worker", self._heard, env) if voice else None
        self._overlay = Child("core.ui.overlay", self._seen, env) if overlay else None
        self._session: Session | None = None
        self._write = write
        self._hotkeys: list[HotkeyListener] = []

    async def start(self, session: Session) -> None:
        self._session = session
        for child in (self._voice, self._overlay):
            if child is not None:
                await child.start()
        loop = asyncio.get_running_loop()
        combos = load_hotkeys()
        actions = []
        if self._voice is not None:
            actions.append((combos["hablar"], self.listen))
        if self._overlay is not None:
            actions.append((combos["escribir"], self.open_panel))
        for combo, action in actions:
            listener = HotkeyListener(combo, lambda a=action: loop.call_soon_threadsafe(a))  # type: ignore[misc, arg-type]
            if listener.start():
                self._hotkeys.append(listener)
                self._write(f"{combo}: {'hablar' if action == self.listen else 'escribir'}")
            else:
                self._write(f"AVISO: no he podido registrar {combo}.")

    def listen(self) -> None:
        if self._voice is not None:
            self._voice.send(cmd="escucha")

    def command(self, line: str) -> str | None:
        word, *rest = line.split() or [""]
        if word.lower() not in ("/microfono", "/micrófono"):
            return None
        if self._voice is None or not self._voice.alive:
            return "La voz no está en marcha."
        self._voice.send(cmd="microfono", cual=rest[0] if rest else "")
        return "Un momento."

    def open_panel(self) -> None:
        if self._overlay is not None:
            self._overlay.send(cmd="mostrar")

    def say(self, text: str) -> None:
        if self._voice is not None:
            self._voice.send(cmd="di", texto=text)

    def state(self, state: str, text: str) -> None:
        if self._overlay is not None:
            self._overlay.send(cmd="estado", estado=state, texto=text)
        if state == "parado" and self._voice is not None:
            self._voice.send(cmd="calla")
        elif state == "confirmar":
            self.say(text)

    def panic(self) -> None:
        if self._session is not None:
            self._session.panic()
        self.state("parado", "Parado.")

    def _heard(self, event: dict[str, Any]) -> None:
        kind = event.get("ev")
        if kind == "listo":
            self._write("(voz lista)")
            if self._voice is not None:
                self._voice.send(cmd="palabras", texto=vocabulary())
        elif kind == "escuchando":
            self.state("escuchando", "")
        elif kind == "transcribiendo":
            self.state("pensando", "…")
        elif kind == "nada":
            self.state("reposo", "")
            if event.get("texto"):
                self._write(f"🎤 {event['texto']}")
        elif kind == "aviso":
            self._write(str(event.get("texto", "")))
        elif kind in ("error", "fin"):
            self._write(f"AVISO de la voz: {event.get('texto', 'se ha cerrado')}")
        elif kind == "texto":
            self.heard(str(event.get("texto", "")), pressed=event.get("pulsado") is True)

    def heard(self, text: str, *, pressed: bool) -> None:
        if self._session is None or not text.strip():
            return
        self._write(f"> {text}")
        if is_stop(text):
            self.panic()
            return
        if self._session.waiting:
            # Un «sí» oído sin pulsar la tecla puede ser de la tele: solo vale el que se dice pulsándola.
            verdict = yes_or_no(text)
            if verdict is False or (verdict is True and pressed):
                self._session.answer(verdict)
            return
        self._session.submit(text, spoken=True)

    def _seen(self, event: dict[str, Any]) -> None:
        if self._session is None:
            return
        kind = event.get("ev")
        if kind == "texto":
            text = str(event.get("texto", ""))
            if text.lower() in ("/parar", "/para"):
                self.panic()
            elif self._session.only_console(text):
                self._write("Eso se escribe en la consola.")
            else:
                self._write(f"> {text}")
                self._session.submit(text)
        elif kind == "respuesta":
            self._session.answer(event.get("si") is True)
        elif kind == "escucha":
            self.listen()

    async def stop(self) -> None:
        for listener in self._hotkeys:
            listener.stop()
        for child in (self._voice, self._overlay):
            if child is not None:
                await child.stop()


class Hands:
    """Arranca hands-mcp como hijo, con un token nuevo cada vez que solo conocen los dos."""

    def __init__(self) -> None:
        self._process: asyncio.subprocess.Process | None = None

    async def start(self) -> None:
        os.environ["HANDS_MCP_TOKEN"] = secrets.token_hex(32)
        Path("logs").mkdir(exist_ok=True)
        with Path("logs/hands.log").open("ab") as log:  # noqa: ASYNC230  (una vez, al arrancar)
            self._process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "hands.server",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=0x08000000 if sys.platform == "win32" else 0,
            )

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.returncode is None

    async def stop(self) -> None:
        if self.alive and self._process is not None:
            self._process.terminate()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._process.wait(), 5)
            if self.alive:
                self._process.kill()
