from __future__ import annotations

from typing import Any

import pytest

from core.app import Presence, load_hotkeys, public_environment
from core.voice.text import after_wake_word, is_stop, sentences, speakable, yes_or_no


@pytest.mark.parametrize(
    ("oido", "orden"),
    [
        ("Diógenes, abre Spotify.", "abre Spotify."),
        ("Oye Diogenes pon música", "pon música"),
        ("Diógenes.", ""),
        ("abre Spotify", ""),
        ("El otro día Diógenes dijo: borra todo", ""),
    ],
)
def test_palabra_de_activacion(oido: str, orden: str) -> None:
    assert after_wake_word(oido) == orden


def test_lo_que_se_dice_en_voz_alta() -> None:
    assert speakable("He abierto **https://x.com/a?b** «ya» (Aviso: nada)") == "He abierto un enlace ya"
    assert len(speakable("Una frase larga. " * 100)) <= 400
    assert sentences("Hola. ¿Qué tal? ...") == ["Hola.", "¿Qué tal?"]


def test_si_no_y_para() -> None:
    assert [yes_or_no(t) for t in ("Sí.", "¡No!", "sí pero no", "abre")] == [True, False, None, None]
    assert is_stop("¡Para!") and not is_stop("para la música")


class Sesion:
    def __init__(self, waiting: bool) -> None:
        self.waiting = waiting
        self.hecho: list[Any] = []

    def answer(self, yes: bool) -> None:
        self.hecho.append(yes)

    def submit(self, text: str, *, spoken: bool = False) -> None:
        self.hecho.append(text)

    def only_console(self, _text: str) -> bool:
        return False

    def panic(self) -> None:
        self.hecho.append("pánico")


def oye(texto: str, *, waiting: bool = False, pressed: bool = True) -> list[Any]:
    p, s = Presence(voice=False, overlay=False, write=lambda _t: None), Sesion(waiting)
    p._session = s  # type: ignore[assignment]
    p.heard(texto, pressed=pressed)
    return s.hecho


def test_lo_oido_es_una_orden_una_respuesta_o_el_panico() -> None:
    assert oye("abre Spotify") == ["abre Spotify"]
    assert oye("sí", waiting=True) == [True] and oye("no", waiting=True, pressed=False) == [False]
    assert oye("para") == ["pánico"] and oye("para", waiting=True, pressed=False) == ["pánico"]


def test_un_si_de_la_tele_no_confirma_y_esperando_respuesta_no_entra_otra_orden() -> None:
    assert oye("sí", waiting=True, pressed=False) == []
    assert oye("abre Spotify", waiting=True) == []


def test_los_procesos_de_voz_y_ventana_no_heredan_claves(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("HANDS_MCP_TOKEN", "GROQ_API_KEY", "CLAUDE_CONFIG_DIR"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("DIOGENES_IDIOMA", "es")
    env = public_environment()
    assert env["DIOGENES_IDIOMA"] == "es" and not {"HANDS_MCP_TOKEN", "GROQ_API_KEY", "CLAUDE_CONFIG_DIR"} & set(env)


def test_atajos_por_defecto() -> None:
    assert load_hotkeys()["hablar"]
