"""Lo que el usuario pide recordar. Solo entra lo que él dice («recuerda que…»): nunca lo que propone un modelo o una web."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from hands.apps.models import normalize

MAX_FACTS = 200
MAX_CHARS = 300
PROMPT_CHARS = 1200
_SAVE = re.compile(
    r"^(?:oye |diogenes,? )*(?:recuerda|acu[eé]rdate de|apunta|memoriza|remember)(?: de)? que\s+(.+)$", re.IGNORECASE
)
_LIST = re.compile(r"(?:que (?:recuerdas|sabes) (?:de|sobre) mi|que recuerdas|memoria|what do you remember)")
_FORGET = re.compile(r"^(?:olvida|olv[ií]date de|forget)(?: que| lo de)?\s+(.+)$", re.IGNORECASE)
_SECRET = re.compile(r"contrase[nñ]a|password|\bpin\b|tarjeta|cvv|\biban\b|clave", re.IGNORECASE)


class Memory:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, text TEXT NOT NULL UNIQUE)")
        self._db.commit()

    def all(self) -> list[tuple[int, str]]:
        return [(int(i), str(t)) for i, t in self._db.execute("SELECT id, text FROM facts ORDER BY id")]

    def add(self, text: str) -> str:
        fact = " ".join(text.split()).rstrip(".")
        if _SECRET.search(fact):
            return "Contraseñas, tarjetas y claves no las guardo."
        if len(fact) > MAX_CHARS or len(self.all()) >= MAX_FACTS:
            return "No me cabe: dímelo más corto o haz que olvide algo."
        with self._db:
            self._db.execute("INSERT OR IGNORE INTO facts (text) VALUES (?)", (fact,))
        return f"Apuntado: {fact}."

    def forget(self, what: str) -> str:
        """Por número («olvida 3», «olvida todo») o por las palabras que contiene."""
        wanted = normalize(what)
        facts = self.all()
        if wanted in ("todo", "everything"):
            gone = facts
        elif wanted.isdigit():
            gone = [f for f in facts if f[0] == int(wanted)]
        else:
            gone = [f for f in facts if wanted and wanted in normalize(f[1])]
        if not gone:
            return "No recuerdo nada de eso."
        if len(gone) > 1 and wanted not in ("todo", "everything"):
            return "¿Cuál?\n" + "\n".join(f"{i}. {t}" for i, t in gone) + "\nDi «olvida» y el número."
        with self._db:
            self._db.executemany("DELETE FROM facts WHERE id = ?", [(i,) for i, _ in gone])
        return f"Olvidado: {gone[0][1]}." if len(gone) == 1 else f"Olvidado todo ({len(gone)})."

    def prompt(self) -> str:
        """Lo recordado, para el prompt de la charla. Lo más nuevo primero si no cabe todo."""
        lines: list[str] = []
        size = 0
        for _, text in reversed(self.all()):
            size += len(text) + 3
            if size > PROMPT_CHARS:
                break
            lines.append(f"- {text}")
        return "\n\nLo que el usuario te ha pedido recordar (en sus palabras):\n" + "\n".join(lines) if lines else ""

    def command(self, line: str) -> str | None:
        if found := _SAVE.match(line.strip()):
            return self.add(found.group(1))
        if _LIST.fullmatch(normalize(line)) or line.strip().lower() == "/memoria":
            return "\n".join(f"{i}. {t}" for i, t in self.all()) or "No me has pedido recordar nada."
        if found := _FORGET.match(line.strip()):
            return self.forget(found.group(1))
        return None
