"""Cuándo empieza y acaba una frase, sin nada de audio (se prueba sin micrófono).

El umbral es relativo al ruido de cada micrófono: uno fijo no oye a los que graban bajo. Si se ha pulsado para hablar, lo
grabado se transcribe aunque parezca flojo: quien decide si había voz es el reconocedor, no el volumen.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BLOCKS_PER_SECOND = 10
SILENCE = 6
WAIT = 60
LONGEST = 200
CALIBRATE = 3
FAINT = 0.0004  # por debajo, el micrófono no da nada: apagado, silenciado o es otro
LOUDER = 2.2
TARGET_PEAK = 0.6
MAX_GAIN = 60.0


@dataclass
class Phrase:
    pressed: bool
    started: bool = False
    blocks: int = 0
    heard: int = 0
    quiet: int = 0
    peak: float = 0.0
    floor: float = 0.0
    first: list[float] = field(default_factory=list)
    voice: float = (
        0.0  # a cuánto habla: con un micrófono que se sube solo, el silencio no baja hasta el ruido del principio
    )

    def _threshold(self) -> float:
        return max(self.floor * LOUDER, 0.0012 if self.pressed else 0.006)

    def feed(self, level: float) -> str:
        """El volumen de cada décima de segundo → "sigue", "fin" (hay frase) o "nada"."""
        self.blocks += 1
        self.peak = max(self.peak, level)
        if len(self.first) < CALIBRATE:
            self.first.append(level)
            # si ya habla al pulsar, lo primero no es ruido: se toma el bloque más flojo y con tope
            self.floor = min(min(self.first), 0.01)
        elif not self.started:
            self.floor = min(0.9 * self.floor + 0.1 * level, 0.02) if level < self._threshold() else self.floor
        loud = level > self._threshold() and level > self.voice * 0.18
        if loud:
            self.voice = max(self.voice * 0.97, level)
        if loud:
            self.started, self.quiet = True, 0
            self.heard += 1
        elif self.started:
            self.quiet += 1
        if self.started and (self.quiet >= SILENCE or self.blocks >= LONGEST):
            return "fin" if self.heard >= 2 or self.pressed else "nada"
        if self.pressed and not self.started and self.blocks >= WAIT:
            return "fin" if self.peak > FAINT else "nada"
        return "sigue"

    def why_nothing(self, device: str) -> str:
        if self.peak <= FAINT:
            return f"No llega sonido de «{device}»: ¿está silenciado o es otro? Escribe /microfono para elegir."
        return f"He oído algo en «{device}» (nivel {self.peak * 100:.1f} %), pero no he entendido palabras."


def gain_for(peak: float) -> float:
    """Cuánto subir un audio flojo antes de transcribirlo."""
    return min(MAX_GAIN, TARGET_PEAK / peak) if 0 < peak < TARGET_PEAK else 1.0


def usable(devices: list[tuple[int, str, int, str]]) -> list[tuple[int, str]]:
    """Los micrófonos que se pueden elegir: (número, nombre), una vez cada uno. Entran (número, nombre, canales, API)."""
    seen: dict[str, tuple[int, str]] = {}
    for number, name, channels, api in devices:
        if channels > 0 and "WDM-KS" not in api and "Asignador" not in name and "Mapper" not in name:
            key = name[:28]
            if key not in seen or "MME" in api:
                seen[key] = (number, name)
    return sorted(seen.values())
