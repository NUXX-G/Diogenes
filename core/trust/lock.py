"""/bloquear, por usuario. Sobrevive a reinicios y, si el estado no se puede leer, está puesto para todos."""

from __future__ import annotations

import json
import os
from pathlib import Path


class Lock:
    def __init__(self, file: Path | None = None) -> None:
        self._file = file
        self._users: set[str] = set()
        self._broken = False
        if file is not None and file.exists():
            self._read(file)

    def _read(self, file: Path) -> None:
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            users = data["bloqueados"]
            self._broken = not (isinstance(users, list) and all(isinstance(u, str) for u in users))
            self._users = set() if self._broken else set(users)
        except (OSError, ValueError, KeyError, TypeError):
            self._broken = True

    def _write(self) -> None:
        if self._file is not None:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            temp = self._file.with_name(self._file.name + ".tmp")
            temp.write_text(json.dumps({"bloqueados": sorted(self._users)}), encoding="utf-8")
            os.replace(temp, self._file)

    def locked(self, user: str) -> bool:
        return self._broken or user in self._users

    def lock(self, user: str) -> None:
        self._users.add(user)  # primero en memoria: si el disco falla, sigue bloqueado
        if not self._broken:
            self._write()

    def unlock(self, user: str) -> None:
        """Con el estado ilegible, quien desbloquea lo arregla solo para sí: a los demás no se les puede reconstruir."""
        self._users.discard(user)
        self._broken = False
        self._write()
