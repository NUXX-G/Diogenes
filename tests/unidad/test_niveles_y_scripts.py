from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest

from core import instant
from core.intent import IntentGate
from core.levels import GRANDE, MEDIO, PEQUENO, classify
from core.llm.base import LLMResponse, Message, ToolSpec
from core.llm.catalog import Entry, Models
from core.memory import Memory
from core.reminders import Reminders
from core.session import Session

AHORA = datetime(2026, 11, 29, 17, 5)  # domingo


def nivel(texto: str) -> tuple[str, bool]:
    gate = IntentGate.load()
    gate.begin_turn(texto)
    n = classify(texto, gate)
    return n.level, n.talk


@pytest.mark.parametrize("t", ["hola", "Hola, ¿qué tal?", "gracias", "cuéntame un chiste", "thanks", "¿quién eres?"])
def test_saludar_es_cosa_del_pequeno(t: str) -> None:
    assert nivel(t) == (PEQUENO, True)


@pytest.mark.parametrize("t", ["¿qué es la fotosíntesis?", "explícame la relatividad", "escribe un poema corto"])
def test_explicar_y_redactar_es_cosa_del_grande_sin_herramientas(t: str) -> None:
    assert nivel(t) == (GRANDE, True)


@pytest.mark.parametrize(
    "t", ["abre spotify", "cierra la calculadora", "pon música", "¿está abierto el bloc de notas?"]
)
def test_una_accion_es_cosa_del_mediano(t: str) -> None:
    assert nivel(t) == (MEDIO, False)


@pytest.mark.parametrize("t", ["abre el vídeo más visto del canal Hrom", "abre spotify y luego cierra la calculadora"])
def test_varios_pasos_es_cosa_del_grande(t: str) -> None:
    assert nivel(t) == (GRANDE, False)


@pytest.mark.parametrize(
    "t",
    ["hola, abre spotify", "escribe una carta en el bloc de notas", "resume esta página", "qué es lo que está abierto"],
)
def test_lo_que_toca_el_pc_nunca_es_charla(t: str) -> None:
    assert not nivel(t)[1]


class Falso:
    def __init__(self) -> None:
        self.veces = 0

    async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        self.veces += 1
        return LLMResponse("ok")


@pytest.mark.parametrize(("gpu", "esperado"), [(8.0, "g"), (0.0, "m")])
async def test_cada_nivel_usa_su_modelo_y_el_grande_pide_grafica(gpu: float, esperado: str) -> None:
    ms = {n: Falso() for n in "pmg"}
    entries = [Entry(n, m, False, n, 6.0 if n == "g" else 0.0) for n, m in ms.items()]
    niveles = {"pequeno": ["p"], "medio": ["m"], "grande": ["g", "m"]}
    models = Models(entries, levels=niveles, gpu=lambda: gpu)
    for level, usado in (("pequeno", "p"), ("medio", "m"), ("grande", esperado)):
        for m in ms.values():
            m.veces = 0
        models.use_level(level)
        await models.chat([], [])
        assert [n for n, m in ms.items() if m.veces] == [usado]


@pytest.mark.parametrize(
    ("t", "r"),
    [
        ("¿cuánto es 15 por 3?", "45."),
        ("cuánto es 15% de 80", "12."),
        ("calcula (2+3)*4", "20."),
        ("cuánto es 1 entre 4", "0,25."),
        ("cuánto es 2 elevado a 10", "1024."),
        ("cuánto es 5/0", "Entre cero no se divide, ni siquiera yo."),
        ("cuánto es 9**9**9", None),
        ("cuánto es un kilo de tomates", None),
        ("calcula __import__('os')", None),
        ("abre spotify", None),
        ("¿qué hora es?", "Son las 17:05."),
        ("qué día es hoy", "Es domingo, 29 de noviembre de 2026."),
    ],
)
def test_respuestas_sin_modelo(t: str, r: str | None) -> None:
    assert instant.answer(t, lambda: AHORA) == r


def test_memoria() -> None:
    m = Memory(":memory:")
    assert "Apuntado" in (m.command("recuerda que mi perro se llama Toby") or "")
    m.command("recuerda que me gusta el café")
    assert "Toby" in m.prompt() and "Toby" in (m.command("¿qué recuerdas de mí?") or "")
    assert "Toby" in (m.command("olvida lo de mi perro") or "") and "Toby" not in m.prompt()
    assert "no las guardo" in (m.command("recuerda que mi contraseña es 1234") or "") and "1234" not in m.prompt()
    assert m.command("abre spotify") is None


@pytest.mark.parametrize(
    ("t", "due", "texto"),
    [
        ("recuérdame sacar la basura en 20 minutos", AHORA + timedelta(minutes=20), "sacar la basura"),
        ("recuérdame en media hora", AHORA + timedelta(minutes=30), "lo que me pediste"),
        ("recuérdame a las 18:30 llamar a Ana", AHORA.replace(hour=18, minute=30), "llamar a Ana"),
        ("avísame mañana a las 9 de la reunión", datetime(2026, 11, 30, 9), "la reunión"),
        ("recuérdame comer a las 2", datetime(2026, 11, 30, 2), "comer"),
        ("pon un temporizador de 5 minutos", AHORA + timedelta(minutes=5), "se acabó el tiempo"),
    ],
)
def test_recordatorios(t: str, due: datetime | None, texto: str | None) -> None:
    r = Reminders(":memory:", lambda: AHORA)
    assert r.command(t) is not None
    assert [(j.due, j.text, j.order) for j in r.all()] == ([(due, texto, False)] if due else [])


def test_una_rutina_se_repite_y_no_salta_dos_veces_ni_horas_tarde() -> None:
    reloj = [AHORA]
    r = Reminders(":memory:", lambda: reloj[0])
    assert "Rutina" in (r.command("todos los días a las 9 abre Spotify") or "")
    assert r.due() == []
    reloj[0] = datetime(2026, 11, 30, 9, 0, 1)
    assert [j.text for j in r.due()] == ["abre Spotify"] and r.due() == []
    reloj[0] = datetime(2026, 12, 1, 15)
    assert r.due() == [] and r.all()[0].due == datetime(2026, 12, 2, 9)


@pytest.mark.parametrize(
    ("t", "due"),
    [
        ("de lunes a viernes a las 8 abre el correo", datetime(2026, 11, 30, 8)),
        ("todos los sábados a las 10 abre Steam", datetime(2026, 12, 5, 10)),
    ],
)
def test_rutinas_de_algunos_dias(t: str, due: datetime) -> None:
    r = Reminders(":memory:", lambda: AHORA)
    r.command(t)
    assert [j.due for j in r.all()] == [due]


@pytest.mark.parametrize("t", ["abre spotify", "pon música", "quita la música", "busca recordatorios en google"])
def test_una_orden_normal_no_es_un_recordatorio(t: str) -> None:
    assert Reminders(":memory:", lambda: AHORA).command(t) is None


async def test_una_rutina_no_puede_confirmar_nada() -> None:
    respuestas: list[Any] = []
    s = Session(lambda _t: None)

    class Agente:
        def command(self, _line: str) -> None:
            return None

        async def run(self, _line: str) -> Any:
            respuestas.append(await asyncio.wait_for(s.confirm("apps.force_close", {}), 2))
            raise RuntimeError

        def flush(self) -> None: ...

    async def read() -> str:
        if not respuestas:
            s.submit("fuerza el cierre", unattended=True)
        raise EOFError

    await s.serve(Agente(), read)  # type: ignore[arg-type]
    assert respuestas == [False]
