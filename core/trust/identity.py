"""Quién da la orden y qué es suyo: canales, usuarios y recursos compartidos."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class Channel(StrEnum):
    LOCAL_TEXT = "local_texto"
    LOCAL_VOICE = "local_voz"
    WEB = "web"
    APP = "app"
    TELEGRAM = "telegram"
    SHORTCUT = "atajo_movil"
    ROUTINE = "rutina"

    @property
    def local(self) -> bool:
        return self._is_local()

    def _is_local(self) -> bool:
        return self in (Channel.LOCAL_TEXT, Channel.LOCAL_VOICE)


@dataclass(frozen=True)
class Origin:
    """Se crea al autenticar el canal y no sale nunca del texto de un mensaje."""

    channel: Channel
    user: str
    node: str = "local"

    @property
    def local(self) -> bool:
        return self.channel.local

    @property
    def key(self) -> str:
        return self._key()

    def _key(self) -> str:
        return json.dumps([self.channel.value, self.user, self.node])  # sin separadores que se puedan falsear


@dataclass(frozen=True)
class User:
    id: str
    name: str
    admin: bool
    lang: str
    tz: str


LANGS = ("es", "en")
ROLES = ("ver", "usar", "administrar")
_ID = re.compile(r"[a-z0-9_-]{1,32}")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios (id TEXT PRIMARY KEY, nombre TEXT, admin INTEGER, idioma TEXT, zona TEXT);
CREATE TABLE IF NOT EXISTS chats (chat INTEGER PRIMARY KEY, usuario TEXT);
CREATE TABLE IF NOT EXISTS recursos (recurso TEXT PRIMARY KEY, duenio TEXT);
CREATE TABLE IF NOT EXISTS compartidos (recurso TEXT, usuario TEXT, rol TEXT, PRIMARY KEY (recurso, usuario));
"""


def valid_tz(tz: str) -> bool:
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


class UserStore:
    def __init__(self, db: Path | str = ":memory:") -> None:
        self._db = sqlite3.connect(str(db), check_same_thread=False)
        self._db.executescript(_SCHEMA)

    def create(self, id: str, name: str, *, admin: bool = False, lang: str = "es", tz: str = "Europe/Madrid") -> User:
        if not _ID.fullmatch(id) or lang not in LANGS or not valid_tz(tz) or self.get(id) is not None:
            raise ValueError("usuario no válido")
        with self._db:
            self._db.execute("INSERT INTO usuarios VALUES (?, ?, ?, ?, ?)", (id, name, int(admin), lang, tz))
        return User(id, name, admin, lang, tz)

    def get(self, id: str) -> User | None:
        row = self._db.execute("SELECT id, nombre, admin, idioma, zona FROM usuarios WHERE id = ?", (id,)).fetchone()
        return User(row[0], row[1], bool(row[2]), row[3], row[4]) if row else None

    def all(self) -> list[User]:
        ids = [row[0] for row in self._db.execute("SELECT id FROM usuarios ORDER BY id")]
        return [user for id in ids if (user := self.get(id)) is not None]

    # --- chats ---------------------------------------------------------------------------------------------------------

    def bind_chat(self, user: str, chat: int) -> None:
        taken = self.by_chat(chat)
        if type(chat) is not int or self.get(user) is None or (taken is not None and taken.id != user):
            raise ValueError("chat no válido")
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO chats VALUES (?, ?)", (chat, user))

    def unbind_chat(self, chat: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM chats WHERE chat = ?", (chat,))

    def by_chat(self, chat: int) -> User | None:
        if type(chat) is not int:  # ni "42" ni True: solo lo que dice la API del mensajero
            return None
        try:
            row = self._db.execute("SELECT usuario FROM chats WHERE chat = ?", (chat,)).fetchone()
        except OverflowError:
            return None
        return self.get(row[0]) if row else None

    # --- recursos -----------------------------------------------------------------------------------------------------

    def owner(self, resource: str) -> str | None:
        row = self._db.execute("SELECT duenio FROM recursos WHERE recurso = ?", (resource,)).fetchone()
        return row[0] if row else None

    def own(self, resource: str, user: str) -> None:
        if not resource or self.get(user) is None or self.owner(resource) is not None:
            raise ValueError("recurso no válido o con dueño")
        with self._db:
            self._db.execute("INSERT INTO recursos VALUES (?, ?)", (resource, user))

    def _check_owner(self, resource: str, owner: str) -> None:
        if self.owner(resource) != owner:
            raise PermissionError("solo su dueño lo comparte")

    def share(self, resource: str, owner: str, user: str, role: str) -> None:
        self._check_owner(resource, owner)
        if role not in ROLES or self.get(user) is None:
            raise ValueError("rol o usuario desconocido")
        with self._db:
            self._db.execute("INSERT OR REPLACE INTO compartidos VALUES (?, ?, ?)", (resource, user, role))

    def unshare(self, resource: str, owner: str, user: str) -> None:
        self._check_owner(resource, owner)
        with self._db:
            self._db.execute("DELETE FROM compartidos WHERE recurso = ? AND usuario = ?", (resource, user))

    def may_use(self, user: str, resource: str, role: str = "usar") -> bool:
        """Solo su dueño o con quien lo comparta. Ser administrador del sistema no da acceso a lo de otro."""
        if role not in ROLES or self.get(user) is None:
            return False
        if self.owner(resource) == user:
            return True
        row = self._db.execute(
            "SELECT rol FROM compartidos WHERE recurso = ? AND usuario = ?", (resource, user)
        ).fetchone()
        return row is not None and ROLES.index(row[0]) >= ROLES.index(role)
