"""Lo que falló en la prueba del dueño en su escritorio (29 de noviembre de 2026)."""

from __future__ import annotations

from typing import Any

import pytest

from core.agent import Agent
from core.gate import Gate, GuardedTools
from core.intent import IntentGate
from core.levels import classify
from core.llm.base import LLMResponse, Message, ToolCall, ToolSpec
from core.trust.identity import Channel
from core.trust.policy import PolicyEngine
from core.trust.secrets import MemorySecrets
from core.voice.listen import Phrase, gain_for, usable
from hands.web.pick import Picker, best, channel_link, items, language, latest

TREE = """- tab "Vídeos" [ref=e9]
- heading [level=3]:
  - link "Mochis fáciles en casa 8 minutos y 9 segundos" [ref=e1]:
    - /url: /watch?v=es
    - text: Mochis fáciles en casa
- generic: 429 K
- generic: •hace 3 a
- link "Cocina Ana" [ref=e2]:
  - /url: /@CocinaAna
- link "How to make the best mochi for you 6 minutes, 22 seconds" [ref=e3]:
  - /url: /watch?v=en
- generic "3,6 millones de visualizaciones": 3,6 M
- generic "hace 3 días": hace 3 d
- link "Gatos graciosos 10 minutos" [ref=e4]:
  - /url: /watch?v=gato
- generic: 900 M
- generic: hace 2 h
- link "Receta de mochis de una hora 1 hora y 2 minutos" [ref=e5]:
  - /url: /watch?v=largo
- generic: 10 K
- generic: hace 1 mes
"""


def test_se_lee_lo_que_dice_la_lista() -> None:
    found = {i.href[-2:]: i for i in items(TREE)}
    assert (found["es"].seconds, found["es"].views, found["es"].days, found["es"].channel) == (
        489,
        429e3,
        1095,
        "Cocina Ana",
    )
    assert (found["en"].seconds, found["en"].views, found["en"].days) == (382, 3.6e6, 3)
    assert found["es"].name == "Mochis fáciles en casa"
    assert items("") == [] and items("- link x\n" * 50) == []


def test_se_elige_por_tema_e_idioma_y_no_solo_por_visitas() -> None:
    found = items(TREE)
    elegido = best(found, "cómo hacer mochis", "es")
    assert elegido and elegido.href.endswith("=es")
    ingles = best(found, "how to make mochi", "en")
    assert ingles and ingles.href.endswith("=en")
    largo = best(found, "mochis", "es", "largo")
    assert largo and largo.href.endswith("=largo")
    assert best(found, "fontanería industrial", "es") is None


def test_el_ultimo_es_el_mas_reciente_y_el_canal_no_es_un_video() -> None:
    reciente = latest(items(TREE))
    assert reciente and reciente.href.endswith("=gato")
    assert channel_link(TREE, "cocina ana") == "/@CocinaAna" and channel_link(TREE, "hacer mochis") is None


@pytest.mark.parametrize(("texto", "lang"), [("cómo hacer pan", "es"), ("how to make bread", "en"), ("xyz", "")])
def test_idioma(texto: str, lang: str) -> None:
    assert language(texto) == lang


class Pagina:
    def __init__(self, tree: str) -> None:
        self.url, self.tree, self.pulsado = "https://www.videos.com/r", tree, list[str]()

    async def goto(self, url: str) -> None:
        self.url = url

    async def current(self) -> tuple[str, str]:
        return self.url, ""

    async def aria(self) -> str:
        return self.tree

    async def click(self, ref: str) -> None:
        self.pulsado.append(ref)
        self.tree = TREE


class Navegador:
    def __init__(self, tree: str = TREE) -> None:
        self.pagina, self.sueltas = Pagina(tree), 0

    async def page(self) -> Pagina:
        return self.pagina

    async def release(self) -> None:
        self.sueltas += 1


class Web:
    async def site_search(self, _site: str, _query: str) -> dict[str, Any]:
        return {"ok": True}


async def nada(_s: float) -> None: ...


async def test_se_abre_en_el_navegador_del_usuario_y_el_otro_se_cierra() -> None:
    abierto: list[str] = []
    nav = Navegador()
    dicho = await Picker(Web(), nav, nada, "videos", abierto.append).pick("", "cómo hacer mochis")
    assert dicho["ok"] and abierto == ["https://www.videos.com/watch?v=es"] and nav.sueltas == 1
    assert "8:09" in dicho["mensaje"] and "429 mil" in dicho["mensaje"]


@pytest.mark.parametrize(
    "href",
    ["https://malo.com/x", "//malo.com/x", "javascript:alert(1)", "file:///c:/x", "https://videos.com.malo.com/x"],
)
async def test_un_resultado_que_lleva_a_otra_web_no_se_abre(href: str) -> None:
    abierto: list[str] = []
    nav = Navegador(TREE.replace("/watch?v=es", href))
    dicho = await Picker(Web(), nav, nada, "videos", abierto.append).pick("", "cómo hacer mochis")
    assert dicho["ok"] is False and abierto == []


async def test_las_cookies_se_rechazan() -> None:
    nav = Navegador('- button "Aceptar todo" [ref=e7]\n- button "Rechazar todo" [ref=e8]\n')
    await Picker(Web(), nav, nada, "videos", lambda _u: None).pick("", "mochis")
    assert nav.pagina.pulsado == ["e8"]


@pytest.mark.parametrize(
    ("orden", "consulta", "sitio", "criterio", "duracion"),
    [
        ("busca en youtube cómo hacer mochis", "como hacer mochis", "youtube", "mejor", ""),
        ("busca mochis en youtube", "mochis", "youtube", "mejor", ""),
        ("pon el último vídeo de ibai llanos", "ibai llanos", "", "ultimo", ""),
        ("ponme el último vídeo que ha subido auronplay en youtube", None, "", "", ""),
        ("ponme un vídeo corto de guitarra", "guitarra", "", "mejor", "corto"),
        ("quiero ver un vídeo sobre volcanes", "volcanes", "", "mejor", ""),
        ("play the latest video from Veritasium", "veritasium", "", "ultimo", ""),
    ],
)
def test_que_video_se_pide(orden: str, consulta: str | None, sitio: str, criterio: str, duracion: str) -> None:
    video = IntentGate.load().video_request(orden)
    if consulta is None:
        return
    assert video == {"consulta": consulta, "sitio": sitio, "criterio": criterio, "duracion": duracion}


@pytest.mark.parametrize(
    "orden",
    ["busca mochis en wikipedia", "abre spotify", "pausa el vídeo", "abre el vídeo más visto del canal Hrom en youtube",
     "pon daft punk en spotify", "cierra youtube", "¿qué hay en la foto del vídeo?", "pon un vídeo de gatos y cierra paint"],
)  # fmt: skip
def test_lo_que_no_pide_un_video_concreto(orden: str) -> None:
    assert IntentGate.load().video_request(orden) is None


@pytest.mark.parametrize(
    "orden", ["que se ve en la calculadora??", "¿qué ves en la calculadora?", "¿qué sale en la calculadora?"]
)
def test_que_se_ve_en_una_ventana(orden: str) -> None:
    assert IntentGate.load().reads(orden) == ("app", "calculadora")


def test_un_cuento_es_charla_aunque_haya_una_web_abierta() -> None:
    gate = IntentGate.load()
    gate._web_ok = True
    assert classify("cuéntame un cuento largo", gate).talk and classify("¿qué es la fotosíntesis?", gate).talk
    assert not classify("explica el primer resultado", gate).talk and not classify("pulsa el botón", gate).talk


class Manos:
    async def tools(self) -> list[ToolSpec]:
        return [ToolSpec("system.power", "", {})]

    async def call(self, _name: str, _args: dict[str, Any]) -> str:
        raise AssertionError("no se aprobó")


async def test_lo_no_aprobado_no_se_queda_en_la_conversacion() -> None:
    async def no(_q: str) -> str:
        return "no"

    class Guion:
        async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
            return LLMResponse("", (ToolCall("system_power", {"accion": "apagar"}),))

    gate = Gate(_policy(), MemorySecrets(), None, no)
    gate.begin(Channel.LOCAL_TEXT, "apaga el ordenador")
    agent = Agent(Guion(), GuardedTools(Manos(), gate), confirm=None)
    answer = (await agent.run("apaga el ordenador")).answer
    assert answer == "No lo he hecho: no se ha aprobado. Hace falta segundo factor: ponlo con /factor."
    assert agent.history == ()


def _policy() -> PolicyEngine:
    from pathlib import Path

    return PolicyEngine.load(Path("configuracion/politicas.example.json"))


def oye(niveles: list[float], pulsado: bool = True) -> tuple[str, Phrase]:
    frase = Phrase(pulsado)
    for nivel in niveles:
        if (estado := frase.feed(nivel)) != "sigue":
            return estado, frase
    return "sigue", frase


def test_se_oye_a_un_microfono_que_graba_bajo() -> None:
    assert oye([0.0003] * 10 + [0.002] * 12 + [0.0003] * 12)[0] == "fin"


def test_se_oye_aunque_se_hable_nada_mas_pulsar_o_haya_ruido() -> None:
    assert oye([0.08] * 15 + [0.002] * 12)[0] == "fin"
    assert oye([0.01] * 10 + [0.06] * 12 + [0.01] * 12)[0] == "fin"


def test_si_se_pulso_lo_flojo_tambien_se_transcribe_y_si_no_llega_nada_se_dice() -> None:
    assert oye([0.0009] * 70)[0] == "fin"
    estado, frase = oye([0.0] * 70)
    assert estado == "nada" and "/microfono" in frase.why_nothing("Micro")


def test_una_frase_no_dura_para_siempre_y_sin_pulsar_un_golpe_no_es_hablar() -> None:
    assert oye([0.0003] * 5 + [0.1] * 400)[0] == "fin"
    assert oye([0.0003] * 10 + [0.1] + [0.0003] * 20, pulsado=False)[0] == "nada"


def test_lo_flojo_se_sube_con_tope() -> None:
    assert gain_for(0.06) == pytest.approx(10) and gain_for(0.9) == 1 and gain_for(0) == 1 and gain_for(1e-6) == 60


def test_los_microfonos_salen_una_vez() -> None:
    filas = [(0, "Asignador de sonido", 2, "MME"), (1, "Micro USB", 1, "MME"), (2, "Altavoces", 0, "MME"),
             (13, "Micro USB", 1, "Windows WASAPI"), (45, "Micro USB", 1, "Windows WDM-KS")]  # fmt: skip
    assert usable(filas) == [(1, "Micro USB")]
