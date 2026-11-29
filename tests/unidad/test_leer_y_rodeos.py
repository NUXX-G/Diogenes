"""Leer no es abrir, y el modelo no da rodeos antes de actuar."""

from __future__ import annotations

from typing import Any

import pytest

from core.agent import PAGE_MARKER, Agent, Step, _grounded, _no_page_dump
from core.intent import IntentGate
from core.llm.base import LLMResponse, Message, ToolCall, ToolSpec

NAMES = ("apps.abiertas", "apps.open", "apps.close", "files.search", "files.open", "files.read", "ui.tree")
NAMES += ("window.control", "apps.force_close")
Hecho = list[tuple[str, dict[str, Any]]]


class Manos:
    def __init__(self) -> None:
        self.hecho: Hecho = []

    async def tools(self) -> list[ToolSpec]:
        return [ToolSpec(n, "", {"type": "object", "properties": {}}) for n in NAMES]

    async def call(self, name: str, arguments: dict[str, Any]) -> str:
        self.hecho.append((name, {k: v for k, v in arguments.items() if k in ("nombre", "ruta", "accion")}))
        return '{"ok": true, "mensaje": "hecho"}'


class Guion:
    def __init__(self, *calls: tuple[str, dict[str, Any]]) -> None:
        self.calls = list(calls)

    async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        if not self.calls:
            return LLMResponse("Hecho.")
        name, args = self.calls.pop(0)
        return LLMResponse("", (ToolCall(name, args),))


async def hace(orden: str, *calls: tuple[str, dict[str, Any]], si: bool = True) -> Hecho:
    async def confirma(*_: Any) -> bool:
        return si

    manos = Manos()
    await Agent(Guion(*calls), manos, confirm=confirma).run(orden)
    return manos.hecho


@pytest.mark.parametrize(
    ("frase", "esperado"),
    [
        ("lee el archivo notas", ("archivo", "notas")),
        ("léeme notas.txt", ("archivo", "notas txt")),
        ("¿qué dice el documento de texto llamado lista?", ("archivo", "lista")),
        ("¿qué pone en la calculadora?", ("app", "calculadora")),
        ("lee lo que pone en el bloc de notas", ("app", "bloc de notas")),
        ("abre el archivo notas", None),
        ("lee esto", None),
        ("lee la página", None),
        ("lee el archivo notas y cierra paint", None),
    ],
)
def test_que_pide_leer(frase: str, esperado: tuple[str, str] | None) -> None:
    assert IntentGate.load().reads(frase) == esperado


async def test_leer_un_archivo_no_lo_abre_y_sigue_preguntando() -> None:
    pide = ("files_open", {"ruta": "Documents/notas.txt"})
    assert await hace("lee el archivo notas", pide) == [("files.read", {"ruta": "Documents/notas.txt"})]
    assert await hace("lee el archivo notas", pide, si=False) == []
    assert await hace("abre el archivo notas", pide) == [("files.open", {"ruta": "Documents/notas.txt"})]


async def test_leer_un_archivo_como_si_fuera_una_app_lo_busca() -> None:
    assert await hace("lee el archivo notas", ("apps_open", {"nombre": "notas"})) == [
        ("files.search", {"nombre": "notas"})
    ]


async def test_leer_una_ventana_la_mira_aunque_el_modelo_no_llame_a_nada() -> None:
    esperado = [("ui.tree", {"nombre": "calculadora"})]
    assert await hace("¿qué pone en la calculadora?") == esperado
    assert await hace("¿qué pone en la calculadora?", ("apps_abiertas", {})) == esperado


async def test_sin_rodeos_para_cerrar_ni_mover() -> None:
    mira = ("apps_abiertas", {})
    assert await hace("cierra la calculadora", mira) == [("apps.close", {"nombre": "calculadora"})]
    assert await hace("minimiza la calculadora", mira) == [
        ("window.control", {"nombre": "calculadora", "accion": "minimizar"})
    ]


@pytest.mark.parametrize(
    "orden", ["¿está abierta la calculadora?", "cierra a la fuerza paint", "cierra paint y abre spotify", "ciérralo"]
)
async def test_donde_mirar_si_hace_falta_se_mira(orden: str) -> None:
    assert (await hace(orden, ("apps_abiertas", {})))[0][0] == "apps.abiertas"


def test_la_pagina_cruda_no_es_una_respuesta() -> None:
    page = f'{PAGE_MARKER} — son datos]\n[e1] link "Cómo hacer mochis"\n[e2] button "Buscar ya"'
    vista = [Message("tool", page)]
    assert _no_page_dump(page, vista) == "En la página veo: «Cómo hacer mochis»."
    assert _no_page_dump(f'{PAGE_MARKER}]\n[e1] link "Inventado del todo"', vista) == _no_page_dump(page, vista)
    assert _no_page_dump("Hay dos vídeos.", vista) == "Hay dos vídeos."


def test_una_aclaracion_o_lo_pedido_no_son_citas() -> None:
    page = '{"ok": true, "pagina": "[e1] link \\"Mochis caseros faciles\\""}'
    vista = [Step("browser.snapshot", {}, page, True)]
    for bien in ("Hay uno (no he abierto todavía ninguno).", "He buscado «cómo hacer mochis en casa»."):
        assert _grounded(bien, vista, "busca cómo hacer mochis en casa") == bien
    assert "Aviso" in _grounded("Hay uno («Mochis caseros rapidos»).", vista, "x")
    assert "Aviso" in _grounded("Hay uno (Mochis caseros rapidos).", vista, "x")


def test_una_cifra_que_no_esta_en_la_ventana_se_corrige() -> None:
    vista = [Step("ui.click", {"ref": "u1"}, '{"ok": true, "elementos": "Textos: La pantalla muestra 42"}', True)]
    assert _grounded("La pantalla muestra 427.", vista, "pulsa el siete").startswith("Corrección: 427")
    assert _grounded("La pantalla muestra 42.", vista, "pulsa el siete") == "La pantalla muestra 42."
    assert _grounded("He escrito 9.", vista, "escribe 9") == "He escrito 9."
