"""Recordatorios, temporizadores y rutinas, sin modelo.

«recuérdame sacar la basura en 20 minutos», «pon un temporizador de 5 minutos», «todos los días a las 9 abre Spotify».
Una rutina es una orden que escribió el usuario: se ejecuta por la puerta de siempre, pero como nadie está delante, lo que
necesite un «sí» no se hace.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from hands.apps.models import normalize

NUMBERS = {w: n for n, w in enumerate(["cero", "un", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"])} | {
    "una": 1, "quince": 15, "veinte": 20, "treinta": 30, "media": 30, "a": 1, "an": 1,
}  # fmt: skip
WEEKDAYS = {d: n for n, d in enumerate(["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"])}
DAILY, WORKDAYS = "diario", "laborables"
LATE = timedelta(hours=1)  # una rutina que se pasó (PC apagado) no se ejecuta horas después

_NUM = r"(\d{1,4}|" + "|".join(NUMBERS) + r")"
_IN = re.compile(
    rf"\b(?:en|dentro de|de|in)\s+{_NUM}\s*(segundos?|minutos?|min|horas?|h|seconds?|minutes?|hours?)\b", re.IGNORECASE
)
_AT = re.compile(
    r"\b(?:a las?|at)\s+(\d{1,2})(?:[:.h](\d{2}))?(?:\s*(y media|y cuarto|de la tarde|de la noche|pm))?\b",
    re.IGNORECASE,
)
_REMIND = re.compile(
    r"^(?:oye |diogenes,? )*(?:recu[eé]rdame|av[ií]same|remind me)\b(?: (?:de|que|to))?\s*(.*)$", re.IGNORECASE
)
_TIMER = re.compile(
    r"^(?:oye |diogenes,? )*(?:pon(?:me)? |set )?(?:un |una |a )?(?:temporizador|alarma|timer)\b(.*)$", re.IGNORECASE
)
_ROUTINE = re.compile(
    r"^(?:cada d[ií]a|todos los d[ií]as|every day|de lunes a viernes|(?:todos los|cada) "
    r"(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bados?|domingos?))\b,?\s*(.+)$",
    re.IGNORECASE,
)
_LIST = re.compile(r"(?:mis |que |lista de |ver )?(?:recordatorios|rutinas|alarmas)(?: tengo| hay)?")
_DELETE = re.compile(r"(?:borra|quita|cancela|elimina) (?:el |la )?(?:recordatorio|rutina|alarma|temporizador) (\d+)")


@dataclass(frozen=True)
class Job:
    id: int
    due: datetime
    text: str
    repeat: str  # "", "diario", "laborables" o el número del día de la semana
    order: bool  # es una orden para ejecutar, no un aviso


def _number(text: str) -> int:
    return int(text) if text.isdigit() else NUMBERS[text.lower()]


def find_time(text: str, now: datetime) -> tuple[datetime, str] | None:
    """(cuándo, el texto sin la parte del tiempo), o None si no dice cuándo."""
    text = re.sub(r"\bmedia hora\b|\bhalf an hour\b", "30 minutos", text, flags=re.IGNORECASE)
    if found := _IN.search(text):
        unit = found.group(2).lower()
        seconds = 1 if unit.startswith("s") else 60 if unit.startswith("m") else 3600
        due = now + timedelta(seconds=_number(found.group(1)) * seconds)
    elif found := _AT.search(text):
        hour, minute, extra = int(found.group(1)), int(found.group(2) or 0), (found.group(3) or "").lower()
        minute = 30 if extra == "y media" else 15 if extra == "y cuarto" else minute
        if extra in ("de la tarde", "de la noche", "pm") and hour < 12:
            hour += 12
        if hour > 23 or minute > 59:
            return None
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if re.search(r"\bma[nñ]ana\b|\btomorrow\b", text, re.IGNORECASE) or due <= now:
            due += timedelta(days=1)
    else:
        return None
    rest = text[: found.start()] + " " + text[found.end() :]
    rest = re.sub(r"\b(?:ma[nñ]ana|tomorrow|hoy|today)\b", " ", rest, flags=re.IGNORECASE)
    return due, re.sub(r"^(?:que|de|to|y)\s+", "", " ".join(rest.split()).strip(" ,."), flags=re.IGNORECASE)


def next_due(due: datetime, repeat: str, now: datetime) -> datetime:
    while True:
        due += timedelta(days=1)
        fits = repeat == DAILY or (repeat == WORKDAYS and due.weekday() < 5) or repeat == str(due.weekday())
        if due > now and fits:
            return due


class Reminders:
    def __init__(self, path: Path | str, now: Callable[[], datetime] = datetime.now) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._now = now
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, due TEXT NOT NULL, text TEXT NOT NULL, "
            "repeat TEXT NOT NULL, is_order INTEGER NOT NULL)"
        )
        self._db.commit()

    def all(self) -> list[Job]:
        rows = self._db.execute("SELECT id, due, text, repeat, is_order FROM jobs ORDER BY due")
        return [Job(int(i), datetime.fromisoformat(d), str(t), str(r), bool(o)) for i, d, t, r, o in rows]

    def add(self, due: datetime, text: str, repeat: str = "", order: bool = False) -> int:
        with self._db:
            row = self._db.execute(
                "INSERT INTO jobs (due, text, repeat, is_order) VALUES (?, ?, ?, ?)",
                (due.isoformat(), text, repeat, int(order)),
            )
        return int(row.lastrowid or 0)

    def delete(self, number: int) -> bool:
        with self._db:
            return self._db.execute("DELETE FROM jobs WHERE id = ?", (number,)).rowcount > 0

    def due(self) -> list[Job]:
        """Lo que toca ahora. Se apunta la siguiente vez (o se borra) antes de devolverlo: nunca salta dos veces."""
        now = self._now()
        ready = [j for j in self.all() if j.due <= now]
        with self._db:
            for job in ready:
                if job.repeat:
                    following = next_due(job.due, job.repeat, now).isoformat()
                    self._db.execute("UPDATE jobs SET due = ? WHERE id = ?", (following, job.id))
                else:
                    self._db.execute("DELETE FROM jobs WHERE id = ?", (job.id,))
        return [j for j in ready if not j.order or now - j.due < LATE]

    def _when(self, due: datetime) -> str:
        days = (due.date() - self._now().date()).days
        day = "hoy" if days == 0 else "mañana" if days == 1 else f"el {due:%d/%m}"
        return f"{day} a las {due:%H:%M}"

    def command(self, line: str) -> str | None:
        text, words = line.strip(), normalize(line)
        if _LIST.fullmatch(words) or text.lower() in ("/recordatorios", "/rutinas"):
            rows = [f"{j.id}. {self._when(j.due)}{' (se repite)' if j.repeat else ''}: {j.text}" for j in self.all()]
            return "\n".join(rows) or "No hay nada pendiente."
        if found := _DELETE.fullmatch(words):
            return "Borrado." if self.delete(int(found.group(1))) else "No hay ninguno con ese número."
        if found := _ROUTINE.match(text):
            when = find_time(found.group(2), self._now())
            if when is None or not when[1]:
                return None
            day = normalize(found.group(1) or "").removesuffix("s") if found.group(1) else ""
            index = next((n for d, n in WEEKDAYS.items() if day and d.startswith(day)), None)
            repeat = str(index) if index is not None else WORKDAYS if words.startswith("de lunes") else DAILY
            due = when[0]
            if repeat != DAILY and not (repeat == str(due.weekday()) or (repeat == WORKDAYS and due.weekday() < 5)):
                due = next_due(due, repeat, self._now())
            number = self.add(due, when[1], repeat, order=True)
            return f"Rutina n.º {number}: «{when[1]}», la primera vez {self._when(due)}."
        for pattern, default in ((_REMIND, ""), (_TIMER, "se acabó el tiempo")):
            if found := pattern.match(text):
                when = find_time(found.group(1), self._now())
                if when is None:
                    return "¿Cuándo? Por ejemplo: «en 10 minutos» o «a las 18:30»." if default == "" else None
                number = self.add(when[0], when[1] or default or "lo que me pediste")
                return f"Vale, te aviso {self._when(when[0])} (n.º {number})."
        return None
