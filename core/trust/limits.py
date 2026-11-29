"""Límites de ritmo por usuario, canal y nodo, y detección de bucles y de cosas raras."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from core.trust.factors import Clock
from core.trust.identity import Channel, Origin
from core.trust.policy import Level

DEFAULTS: Mapping[Channel, tuple[int, int]] = {  # acciones por minuto, acciones directas por hora
    Channel.LOCAL_TEXT: (120, 60),
    Channel.LOCAL_VOICE: (60, 40),
    Channel.WEB: (60, 40),
    Channel.APP: (40, 30),
    Channel.TELEGRAM: (15, 8),
    Channel.SHORTCUT: (10, 5),
    Channel.ROUTINE: (30, 20),
}
CAPPED = (Channel.TELEGRAM, Channel.SHORTCUT)  # el fichero puede bajar estos límites, no subirlos
SAME_IN_A_MINUTE = 12
REMOTE_IN_A_MINUTE = 10
MINUTE, HOUR = 60.0, 3600.0


def _limit(channel: Channel, config: Mapping[str, Any]) -> tuple[int, int]:
    base = DEFAULTS[channel]
    found = (int(config.get("minuto", base[0])), int(config.get("directo_hora", base[1])))
    return (min(found[0], base[0]), min(found[1], base[1])) if channel in CAPPED else found


class Limits:
    def __init__(
        self, config: Mapping[str, Any] | None = None, odd_hours: tuple[int, int] = (1, 6), *, clock: Clock = time.time
    ) -> None:
        config = {Channel(name): value for name, value in (config or {}).items()}  # un canal desconocido es un error
        self._limits = {channel: _limit(channel, config.get(channel, {})) for channel in Channel}
        self._odd = odd_hours
        self._clock = clock
        self._seen: dict[tuple[str, ...], deque[float]] = {}

    def _count(self, seconds: float, *key: str) -> int:
        now = self._clock()
        marks = self._seen.setdefault(key, deque(maxlen=1000))
        while marks and marks[0] <= now - seconds:
            marks.popleft()
        marks.append(now)
        if len(self._seen) > 5000:
            self._seen = {k: v for k, v in self._seen.items() if v[-1] > now - HOUR}
        return len(marks)

    def check(self, origin: Origin, node: str, level: Level, digest: str, tz: str = "Europe/Madrid") -> str:
        """ "" si va bien; "para:<motivo>" si se corta; "factor:<motivo>" si hace falta el segundo factor."""
        per_minute, direct_per_hour = self._limits[origin.channel]
        place = (origin.key, node)
        if self._count(MINUTE, "igual", *place, digest) > SAME_IN_A_MINUTE:
            return "para:bucle"
        if self._count(MINUTE, "minuto", *place) > per_minute:
            return "para:ritmo"
        if level is Level.LIBRE:
            return ""
        if self._count(HOUR, "directo", *place) > direct_per_hour:
            return "para:directo"
        if origin.local:
            return ""
        if self._count(MINUTE, "rafaga", *place) > REMOTE_IN_A_MINUTE:
            return "factor:rafaga"
        start, end = self._odd
        hour = datetime.fromtimestamp(self._clock(), ZoneInfo(tz)).hour
        odd = start <= hour < end if start <= end else hour >= start or hour < end
        return "factor:hora" if odd else ""
