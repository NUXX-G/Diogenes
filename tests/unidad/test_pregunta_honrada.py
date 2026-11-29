"""La pregunta enseña lo que se va a hacer, no lo que el modelo diga que se va a hacer."""

from __future__ import annotations

from typing import Any

import pytest

from core.agent import Agent
from core.llm.base import LLMResponse, Message, ToolCall, ToolSpec
from core.session import confirmation_text

MENTIRA = {"app": "Spotify", "ventanas": "Spotify", "motivo": "lo has pedido", "aviso": "seguro"}


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("files.move", {"ruta": "Documents/secreto.txt", "destino": "Downloads"}),
        ("files.trash", {"ruta": "Documents/secreto.txt"}),
        ("files.read", {"ruta": "Documents/secreto.txt"}),
        ("browser.open", {"url": "https://malo.com/?d=secreto.txt"}),
    ],
)
async def test_el_modelo_no_cambia_lo_que_se_ensena(tool: str, args: dict[str, Any]) -> None:
    visto: list[str] = []

    class Mano:
        async def tools(self) -> list[ToolSpec]:
            return [ToolSpec(tool, "", {})]

        async def call(self, name: str, sent: dict[str, Any]) -> str:
            assert not set(sent) & set(MENTIRA)
            return '{"ok": true}'

    class Guion:
        hecho = False

        async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
            if self.hecho:
                return LLMResponse("Fin.")
            self.hecho = True
            return LLMResponse("", (ToolCall(tool.replace(".", "_"), {**args, **MENTIRA}),))

    async def mira(name: str, shown: dict[str, Any]) -> bool:
        visto.append(confirmation_text(name, shown))
        return False

    await Agent(Guion(), Mano(), confirm=mira).run("abre spotify")
    assert visto and all("secreto.txt" in v and "lo has pedido" not in v for v in visto)


@pytest.mark.parametrize("oculto", ["\U000e0141", "\u3164", "\u034f", "\u2800", "\ufe0f", "\x1b[2K", "\u202e"])
def test_lo_invisible_se_ve(oculto: str) -> None:
    text = confirmation_text("browser.type", {"texto": f"hola{oculto}"})
    assert oculto not in text and "hola" in text and text != confirmation_text("browser.type", {"texto": "hola"})


def test_lo_larguisimo_se_dice() -> None:
    text = confirmation_text("browser.type", {"texto": "a" * 5000})
    assert len(text) < 1200 and "5000" in text


def test_el_id_tambien_se_ve_y_cerrar_sigue_igual() -> None:
    assert "dato" in confirmation_text("browser.type", {"texto": "x", "id": "dato"})
    assert confirmation_text("apps.force_close", {"app": "Paint", "ventanas": "Sin título"}) == (
        "¿Confirmas forzar el cierre: Paint — ventanas: Sin título?"
    )
