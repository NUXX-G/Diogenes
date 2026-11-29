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
    await Picker(Web(), nav, nada, "videos", abierto.append).pick("", "cómo hacer mochis")
    assert all(u.startswith("https://www.videos.com/watch?") for u in abierto)
    solo = TREE[: TREE.index('- link "How to')].replace("/watch?v=es", href)  # y si es el único resultado, nada
    abierto.clear()
    dicho = await Picker(Web(), Navegador(solo), nada, "videos", abierto.append).pick("", "cómo hacer mochis")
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


class Redirige(Pagina):
    def __init__(self, tree: str, final: str) -> None:
        super().__init__(tree)
        self.final = final

    async def goto(self, url: str) -> None:
        self.url = self.final


@pytest.mark.parametrize(
    "final", ["https://malo.com/", "https://malo.com\\@www.videos.com/x", "http://www.videos.com:81/x"]
)
async def test_una_redireccion_del_mismo_sitio_a_otro_no_se_abre(final: str) -> None:
    abierto: list[str] = []
    nav = Navegador()
    nav.pagina = Redirige(TREE, final)
    dicho = await Picker(Web(), nav, nada, "videos", abierto.append).pick("", "cómo hacer mochis")
    assert dicho["ok"] is False and abierto == []


async def test_se_abre_la_direccion_a_la_que_se_llego_y_no_la_de_la_lista() -> None:
    abierto: list[str] = []
    nav = Navegador()
    nav.pagina = Redirige(TREE, "https://www.videos.com/watch/final")
    await Picker(Web(), nav, nada, "videos", abierto.append).pick("", "cómo hacer mochis")
    assert abierto == ["https://www.videos.com/watch/final"]


@pytest.mark.parametrize(
    "url",
    ["https://malo.com\\@www.videos.com/x", "https://www.videos.com@malo.com/x", "https://a@www.videos.com/x", "https://www.videos.com:81/x",
     "https://www.vídeos.com/x", "https://www.videos.com/\x01", "https://www.videos.com。malo.com/", "javascript:alert(1)//videos.com"],
)  # fmt: skip
def test_direcciones_que_no_son_lo_que_parecen(url: str) -> None:
    assert Picker._foreign(url, "videos.com") is not None


async def test_un_resultado_distinto_a_los_demas_no_gana() -> None:
    trampa = (
        TREE
        + '- link "cómo hacer mochis hacer mochis 5 minutos" [ref=e6]:\n  - /url: /logout?x=1\n- generic: 999 M\n- generic: hace 1 h\n'
    )
    abierto: list[str] = []
    await Picker(Web(), Navegador(trampa), nada, "videos", abierto.append).pick("", "cómo hacer mochis")
    assert abierto == ["https://www.videos.com/watch?v=es"]


@pytest.mark.parametrize(
    "linea",
    ['- link "1 minuto ' + "-" * 50_000 + 'x" [ref=e1]:\n  - /url: /w\n', "- generic: " + "9" * 200_000 + "\n", '- tab "' + "a" * 200_000 + "\n",
     '- link "x 1 minuto" [ref=e1]:\n  - /url: /w\n- generic: hace ' + "9" * 9000 + " a\n", "- generic: x\n" * 300_000],
)  # fmt: skip
async def test_una_pagina_hostil_no_congela_nada(linea: str) -> None:
    import time

    started = time.perf_counter()
    await Picker(Web(), Navegador(linea), nada, "videos", lambda _u: None).pick("", "mochis", "ultimo")
    assert time.perf_counter() - started < 1.5


async def test_dos_a_la_vez_no_se_pisan_y_uno_que_no_acaba_se_corta() -> None:
    import asyncio

    class Cuenta(Navegador):
        dentro = maximo = 0

        async def page(self) -> Pagina:
            self.dentro += 1
            self.maximo = max(self.maximo, self.dentro)
            await asyncio.sleep(0.01)
            return self.pagina

        async def release(self) -> None:
            self.dentro -= 1

    nav = Cuenta()
    picker = Picker(Web(), nav, nada, "videos", lambda _u: None)
    await asyncio.gather(*(picker.pick("", "cómo hacer mochis") for _ in range(3)))
    assert nav.maximo == 1

    class Eterna(Pagina):
        async def aria(self) -> str:
            await asyncio.sleep(60)
            return ""

    lento = Navegador()
    lento.pagina = Eterna(TREE)
    picker = Picker(Web(), lento, nada, "videos", lambda _u: None, limit=0.05)
    assert (await asyncio.wait_for(picker.pick("", "x"), 2))["ok"] is False and lento.sueltas == 1


@pytest.mark.parametrize(
    "orden",
    ["abre el vídeo boda.mp4", "abre el vídeo de la boda", "abre el canal Hrom en youtube", "pon el vídeo en pantalla completa",
     "pon el vídeo en pausa", "abre la lista de reproducción en youtube", "abre un vídeo de mis descargas", "pon un vídeo de la carpeta fotos",
     "abre mis suscripciones en youtube"],
)  # fmt: skip
def test_ni_archivos_ni_canales_ni_controles_son_buscar_un_video(orden: str) -> None:
    assert IntentGate.load().video_request(orden) is None


@pytest.mark.parametrize(
    ("orden", "consulta"),
    [
        ("pon un vídeo de cómo hacer pan en casa", "como hacer pan en casa"),
        ("pon un vídeo de yoga en español", "yoga en espanol"),
    ],
)
def test_en_casa_no_es_una_web(orden: str, consulta: str) -> None:
    video = IntentGate.load().video_request(orden)
    assert video and video["consulta"] == consulta and video["sitio"] == ""


@pytest.mark.parametrize("tool", ["files.search", "files.open", "media.control", "browser.click", "ui.tree"])
def test_solo_se_cambian_busquedas_y_aperturas(tool: str) -> None:
    agent = Agent(None, Manos())  # type: ignore[arg-type]
    wire = {tool.replace(".", "_"): tool, "web_pick": "web.pick"}
    call = ToolCall(tool.replace(".", "_"), {"x": 1})
    assert agent._straight(call, wire, [], "pon un vídeo de gatos") == call


async def test_lo_abierto_en_tu_navegador_no_se_lee_ni_se_pulsa_en_el_otro() -> None:
    hecho: list[str] = []

    class Dos:
        async def tools(self) -> list[ToolSpec]:
            return [ToolSpec(n, "", {}) for n in ("web.open", "browser.snapshot", "browser.click", "browser.open")]

        async def call(self, name: str, args: dict[str, Any]) -> str:
            hecho.append(name)
            donde = ', "abierto_en": "navegador del sistema"' if name == "web.open" else ""
            return f'{{"ok": true, "url": "https://banco.es/", "pagina": "la vieja"{donde}}}'

    class Guion:
        def __init__(self) -> None:
            self.pasos: list[tuple[str, dict[str, Any]]] = [("web_open", {"url": "https://banco.es"}), ("browser_snapshot", {}), ("browser_click", {"ref": "e1"}),
                 ("browser_open", {"url": "https://banco.es"}), ("browser_snapshot", {})]  # fmt: skip

        async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
            if not self.pasos:
                return LLMResponse("Listo.")
            name, args = self.pasos[0]
            self.pasos = self.pasos[1:]
            return LLMResponse("", (ToolCall(name, args),))

    agent = Agent(Guion(), Dos(), confirm=None)
    await agent.run("abre banco.es y dime qué pone")
    assert hecho == ["web.open", "browser.open", "browser.snapshot"]


async def test_dos_llamadas_a_la_vez_no_abren_dos_videos() -> None:
    hecho: list[str] = []

    class Mano:
        async def tools(self) -> list[ToolSpec]:
            return [ToolSpec(n, "", {}) for n in ("web.pick", "web.site_search", "apps.search")]

        async def call(self, name: str, _args: dict[str, Any]) -> str:
            hecho.append(name)
            return '{"ok": true, "elegido": true, "mensaje": "He abierto «x»."}'

    class Guion:
        async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
            return LLMResponse(
                "", (ToolCall("web_site_search", {"sitio": "a"}), ToolCall("apps_search", {"nombre": "b"}))
            )

    await Agent(Guion(), Mano()).run("pon un vídeo de gatos")
    assert hecho == ["web.pick"]


# --- segunda prueba del dueño: demasiado capado y no encuentra lo que acaba de abrir


class Puerta:
    def __init__(self, responde: bool, canal: Channel = Channel.LOCAL_VOICE) -> None:
        self.hecho: list[tuple[str, dict[str, Any]]] = []
        self.preguntas: list[dict[str, Any]] = []
        self.codigos = 0

        async def codigo(_q: str) -> str:
            self.codigos += 1
            return "no"

        async def si(_tool: str, shown: dict[str, Any]) -> bool:
            self.preguntas.append(shown)
            return responde

        self.gate = Gate(_policy(), MemorySecrets(), None, codigo)
        self.gate.ask_yes = si
        self.gate.begin(canal, "busca noticias de Fernando Alonso")
        self.gate.talk.taint.saw("files.read")

    async def tools(self) -> list[ToolSpec]:
        return []

    async def call(self, name: str, args: dict[str, Any]) -> str:
        self.hecho.append((name, args))
        return "{}"

    async def pide(self, name: str, **args: Any) -> bool:
        antes = len(self.hecho)
        await GuardedTools(self, self.gate).call(name, args)
        return len(self.hecho) > antes


async def test_buscar_por_voz_lo_que_se_ha_dicho_no_pide_nada() -> None:
    p = Puerta(True)
    assert await p.pide("web.pick", sitio="", consulta="últimas noticias Alonso Fernando", criterio="mejor")
    assert p.hecho[-1][1]["consulta"] == "noticias de Fernando Alonso" and not p.preguntas


async def test_lo_que_no_has_dicho_se_ve_y_basta_un_si() -> None:
    p = Puerta(True)
    assert await p.pide("web.site_search", sitio="noticias.com", consulta="Fernando Alonso")
    assert p.preguntas[0]["sitio"] == "noticias.com" and p.codigos == 0


@pytest.mark.parametrize("canal", [Channel.ROUTINE, Channel.TELEGRAM, Channel.WEB])
async def test_el_si_solo_vale_aqui_y_un_no_es_no(canal: Channel) -> None:
    assert not await Puerta(False).pide("browser.open", url="https://otra.com/?d=1")
    fuera = Puerta(True, canal)
    assert not await fuera.pide("browser.open", url="https://otra.com/?d=1") and not fuera.preguntas


@pytest.mark.parametrize(
    ("tool", "args"),
    [("system.power", {"accion": "apagar"}), ("algo.nuevo", {"x": "y"}), ("files.read", {"ruta": ".ssh/id_rsa"}),
     ("browser.type", {"ref": "e1", "texto": "ghp_" + "aB3dE6gH9" * 4})],
)  # fmt: skip
async def test_el_si_no_baja_lo_peligroso(tool: str, args: dict[str, Any]) -> None:
    p = Puerta(True)
    assert not await p.pide(tool, **args) and not p.preguntas


class Lee:
    def __init__(self, nube: bool) -> None:
        self.any_cloud = nube
        self.pasos = ["files_read"]

    async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        return (
            LLMResponse("", (ToolCall(self.pasos.pop(), {"ruta": "a.txt"}),)) if self.pasos else LLMResponse("Leído.")
        )


@pytest.mark.parametrize(
    ("orden", "nube", "pregunta"),
    [
        ("lee el archivo notas", False, False),
        ("lee el archivo notas", True, True),
        ("abre spotify", False, True),
        ("¿qué tiempo hace?", False, True),
    ],
)
async def test_leer_lo_que_se_pide_leer_no_se_pregunta_dos_veces(orden: str, nube: bool, pregunta: bool) -> None:
    preguntado: list[str] = []

    class Mano:
        async def tools(self) -> list[ToolSpec]:
            return [ToolSpec("files.read", "", {})]

        async def call(self, _n: str, _a: dict[str, Any]) -> str:
            return '{"ok": true, "texto": "x"}'

    async def si(tool: str, _a: dict[str, Any]) -> bool:
        preguntado.append(tool)
        return True

    await Agent(Lee(nube), Mano(), confirm=si).run(orden)
    assert bool(preguntado) is pregunta


@pytest.mark.parametrize(
    "orden",
    [
        "cierra el juego que abriste hace nada",
        "cierra lo que acabas de abrir",
        "ciérralo",
        "cierra ese juego",
        "cierra el juego",
        "cierra la app que has abierto",
    ],
)
async def test_se_cierra_lo_ultimo_que_se_abrio(orden: str) -> None:
    hecho: list[dict[str, Any]] = []

    class Mano:
        async def tools(self) -> list[ToolSpec]:
            return [ToolSpec(n, "", {}) for n in ("apps.search", "apps.launch", "apps.close")]

        async def call(self, name: str, args: dict[str, Any]) -> str:
            if name == "apps.search":
                return '{"ok": true, "ganador_claro": true, "id_ganador": "s:1", "resultados": [{"id": "s:1", "nombre": "Papers, Please"}]}'
            hecho.append(args)
            return (
                '{"ok": true, "cerrada": true, "mensaje": "He cerrado Papers, Please."}'
                if name == "apps.close"
                else '{"ok": true}'
            )

    class Guion:
        def __init__(self) -> None:
            self.pasos = [
                ("apps_search", {"nombre": "papers please"}),
                ("apps_launch", {"id": "s:1"}),
                None,
                ("apps_close", {"nombre": "juego abriste hace nada"}),
            ]

        async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
            paso = self.pasos.pop(0) if self.pasos else None
            return LLMResponse("", (ToolCall(*paso),)) if paso else LLMResponse("Hecho.")

    llm = Guion()
    agent = Agent(llm, Mano(), confirm=None)
    await agent.run("abre papers please")
    llm.pasos = llm.pasos[-1:]
    hecho.clear()
    await agent.run(orden)
    assert hecho and hecho[0]["nombre"] == "Papers, Please" and hecho[0]["nombrado"] is True


def test_un_nombre_mal_oido_encuentra_el_canal() -> None:
    tree = (
        '- link "Ibai Verificada" [ref=e1]:\n  - /url: /@IbaiLlanos\n- link "Otro" [ref=e2]:\n  - /url: /@OtroCanal\n'
    )
    for oido in ("ibai yano", "ibai janos", "ibai llanos", "ivai llanos"):
        assert channel_link(tree, oido) == "/@IbaiLlanos", oido
    assert channel_link(tree, "auronplay") is None


def test_con_una_web_abierta_una_orden_suelta_no_cambia_de_modelo() -> None:
    gate = IntentGate.load()
    gate._web_ok = True
    for orden in (
        "abre spotify",
        "pon el último vídeo de ibai llanos",
        "cierra la calculadora",
        "busca gatos en wikipedia",
    ):
        assert classify(orden, gate).level == "medio", orden
    assert classify("pulsa el primer resultado", gate).level == "grande"


def test_el_reconocedor_conoce_las_apps(tmp_path: Any) -> None:
    from core.app import vocabulary

    file = tmp_path / "i.json"
    file.write_text(
        '{"entradas": [{"name": "Bloc de notas", "source": "startapps"}, {"name": "Papers, Please", "source": "steam"}]}',
        encoding="utf-8",
    )
    assert vocabulary(file) == "Papers, Please, Bloc de notas"
    assert vocabulary(tmp_path / "no.json") == ""
