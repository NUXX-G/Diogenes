"""Router: atajos deterministas que se resuelven sin llamar al LLM (teclas multimedia y volumen).

Son una optimización de velocidad, nunca el mecanismo principal: solo se activan cuando TODA la frase del usuario
es uno de los atajos configurados (`configuracion/atajos.json`, o el `.example`). "Pon música de Daft Punk en Spotify"
no coincide con ninguno y sigue al planificador.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from hands.apps.models import normalize

CONFIG_DIR = Path("configuracion")
MEDIA_TOOL = "media.key"

# Solo se puede decir lo que se hizo (pulsar la tecla), no el efecto: nadie ha comprobado si suena o está en pausa.
ANSWERS = {
    "play_pausa": "He pulsado play/pausa.",
    "siguiente": "He pulsado siguiente.",
    "anterior": "He pulsado anterior.",
    "parar": "He pulsado parar.",
    "subir_volumen": "He pulsado subir volumen.",
    "bajar_volumen": "He pulsado bajar volumen.",
    "silencio": "He pulsado silencio.",
}

_VOLUME = re.compile(r"(?:pon|ponme|sube|baja|set)? ?(?:el )?volumen? (?:al?|en|hasta el|to) (\d{1,3})(?: por ciento)?")
_LOCK = frozenset(
    [
        "bloquea la pantalla",
        "bloquea el pc",
        "bloquea el ordenador",
        "bloquea el equipo",
        "lock the screen",
        "lock the pc",
    ]
)


@dataclass(frozen=True)
class Shortcut:
    tool: str
    arguments: dict[str, object]
    answer: str


class Router:
    def __init__(self, keys: dict[str, tuple[tuple[str, ...], int]], filler: tuple[str, ...]) -> None:
        self._phrases: dict[str, tuple[str, int]] = {}
        for key, (phrases, times) in keys.items():
            for phrase in phrases:
                self._phrases[normalize(phrase)] = (key, times)
        self._filler = tuple(sorted((normalize(f) for f in filler), key=len, reverse=True))

    @classmethod
    def load(cls, directory: Path = CONFIG_DIR) -> Router:
        for name in ("atajos.json", "atajos.example.json"):
            file = directory / name
            if file.is_file():
                data = json.loads(file.read_text(encoding="utf-8"))
                keys = {key: (tuple(spec["frases"]), int(spec.get("veces", 1))) for key, spec in data["teclas"].items()}
                return cls(keys, tuple(data.get("relleno", [])))
        raise FileNotFoundError(f"No hay atajos.json ni atajos.example.json en {directory}")

    def _strip_filler(self, text: str) -> str:
        words = f" {normalize(text)} "
        for filler in self._filler:
            words = words.replace(f" {filler} ", " ")
        return " ".join(words.split())

    def match(self, text: str) -> Shortcut | None:
        words = self._strip_filler(text)
        if level := _VOLUME.fullmatch(words):
            value = min(100, int(level.group(1)))
            return Shortcut("volume.set", {"nivel": value}, f"Volumen al {value} %.")
        if words in _LOCK:
            return Shortcut("system.lock", {}, "Pantalla bloqueada.")
        found = self._phrases.get(words)
        if found is None:
            return None
        key, times = found
        return Shortcut(MEDIA_TOOL, {"tecla": key, "veces": times}, ANSWERS.get(key, "Hecho."))
