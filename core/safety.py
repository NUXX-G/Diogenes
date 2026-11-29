"""Confirmación impuesta en código para las acciones irreversibles.

Esta es la defensa real contra una orden inyectada (en una web, un correo, un nombre de app): el modelo puede
proponer cualquier herramienta, pero las de la lista no se ejecutan sin un "sí" humano. Si no hay forma de
preguntar, la respuesta es no. Las herramientas del navegador deciden por el elemento concreto (su nombre accesible
y las reglas de `configuracion/confirmaciones.json`): devuelven `requiere_confirmacion` y el agente pregunta aquí.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any

Confirm = Callable[[str, dict[str, Any]], Awaitable[bool]]

CONFIG_DIR = Path("configuracion")
# Siempre piden confirmación, aunque un confirmaciones.json antiguo o recortado no las liste.
ALWAYS_CONFIRM = frozenset(
    {
        "screen.look",
        "apps.force_close",
        "files.move",
        "files.trash",
        "files.read",
        "clipboard.read",
        "files.look",
        "clipboard.look",
    }
)
IRREVERSIBLE_REASONS = {
    "apps.force_close": "forzar el cierre pierde los cambios sin guardar",
    "clipboard.read": "lo copiado puede ser privado",
    "files.read": "lo que pone puede ser privado",
    "clipboard.look": "lo copiado puede ser privado",
    "screen.look": "lo que hay en la pantalla puede ser privado",
    "files.look": "la imagen puede ser privada",
    "files.move": "mueve un archivo tuyo",
    "files.trash": "tira un archivo tuyo",
}


class ConfirmationPolicy:
    def __init__(self, tools: Iterable[str]) -> None:
        self._tools = frozenset(tools) | ALWAYS_CONFIRM

    @classmethod
    def load(cls, directory: Path = CONFIG_DIR) -> ConfirmationPolicy:
        """Lee `confirmaciones.json` (real, no versionado) o, si no existe, el `.example`. Un fichero roto lanza."""
        for name in ("confirmaciones.json", "confirmaciones.example.json"):
            file = directory / name
            if file.is_file():
                data = json.loads(file.read_text(encoding="utf-8"))
                return cls(data["herramientas"])
        raise FileNotFoundError(f"No hay confirmaciones.json ni confirmaciones.example.json en {directory}")

    def requires(self, tool: str) -> bool:
        return tool in self._tools

    @staticmethod
    def reason(tool: str) -> str:
        """Por qué esa herramienta se confirma siempre, para enseñárselo al usuario junto al resto de motivos."""
        return IRREVERSIBLE_REASONS.get(tool, "es una acción irreversible")

    async def approve(self, tool: str, args: dict[str, Any], confirm: Confirm | None) -> bool:
        """Pregunta siempre al humano. Sin forma de preguntar, la respuesta es no."""
        return confirm is not None and await confirm(tool, args)

    async def allows(self, tool: str, args: dict[str, Any], confirm: Confirm | None) -> bool:
        if not self.requires(tool):
            return True
        return await self.approve(tool, args, confirm)
