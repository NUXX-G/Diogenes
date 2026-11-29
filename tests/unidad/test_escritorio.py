from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from core.router import Router
from core.safety import ConfirmationPolicy
from hands.browser.rules import BrowserRules
from hands.files import Files
from hands.system.desk import DeskService
from hands.system.windows import Win
from hands.uia.service import Element, UiaService, _literal


def win(title: str, exe: str, pid: int = 1) -> Win:
    return Win(pid, pid, title, f"C:/x/{exe}")


class Escritorio:
    def __init__(self) -> None:
        self.hecho: list[Any] = []

    def show(self, hwnd: int, mode: int) -> None:
        self.hecho.append((hwnd, mode))

    def focus(self, hwnd: int) -> bool:
        return True

    def read_clipboard(self) -> str:
        return "x" * 9000

    def write_clipboard(self, text: str) -> None:
        self.hecho.append(text)

    def lock(self) -> bool:
        return True

    def press(self, vk: int) -> None:
        self.hecho.append(vk)


def servicio(*wins: Win) -> tuple[DeskService, Escritorio]:
    e = Escritorio()
    return DeskService(e, e, lambda: list(wins), run=e.hecho.append), e


def test_ventanas_por_palabras_enteras_y_sin_adivinar_entre_varias() -> None:
    s, e = servicio(win("Nota - Bloc de notas", "notepad.exe"), win("Paint", "mspaint.exe", 2))
    assert s.window("bloc de notas", "minimizar")["ok"] and e.hecho == [(1, 6)]
    assert not s.window("bloc", "explotar")["ok"] and not s.window("", "minimizar")["ok"]
    s, _ = servicio(win("a Paint", "a.exe"), win("b Paint", "b.exe", 2))
    assert "varias" in s.window("paint", "minimizar")["mensaje"]


def test_volumen_exacto_y_acotado() -> None:
    s, e = servicio()
    assert s.volume(30)["mensaje"] == "Volumen al 30 %." and len(e.hecho) == 50 + 15
    assert "100" in s.volume(900)["mensaje"]


def test_apagar_pregunta_siempre() -> None:
    s, e = servicio()
    assert s.power("apagar", False)["requiere_confirmacion"] and not s.power("format c:", True)["ok"] and e.hecho == []
    assert s.power("apagar", True)["ok"] and e.hecho


def test_atajos_sin_modelo() -> None:
    r = Router.load()
    v, b = r.match("pon el volumen al 30"), r.match("bloquea la pantalla")
    assert v and (v.tool, v.arguments) == ("volume.set", {"nivel": 30}) and b and b.tool == "system.lock"
    assert r.match("sube el volumen") and r.match("pon el volumen al máximo del vídeo") is None


class Controles:
    def __init__(self, *elements: Element) -> None:
        self.lista, self.hecho = list(elements), []

    def elements(self, _hwnd: int) -> list[Element]:
        return self.lista

    def press(self, element: Element) -> None:
        self.hecho.append(element.name)

    def write(self, element: Element, text: str) -> None:
        self.hecho.append((element.name, text))


def uia(w: Win, *elements: Element) -> tuple[UiaService, Controles]:
    c = Controles(*elements)
    return UiaService(lambda: c, lambda: [w], BrowserRules.load()), c


def test_pulsar_y_escribir_en_una_app() -> None:
    s, c = uia(win("Bloc de notas", "notepad.exe"), Element("textbox", "Editor"), Element("button", "Negrita"))
    assert not s.click("bloc de notas", "u2", False)["ok"]  # sin haberla leído
    assert "u2 button" in s.tree("bloc de notas")["elementos"]
    assert s.write("bloc de notas", "u1", "hola")["ok"] and s.click("bloc de notas", "u2", False)["ok"]
    assert c.hecho == [("Editor", "hola"), "Negrita"]
    assert not s.write("bloc de notas", "u2", "x")["ok"] and not s.click("bloc de notas", "u99", False)["ok"]


@pytest.mark.parametrize("exe", ["regedit.exe", "keepassxc.exe", "bash.exe", "wt.exe", ""])
def test_hay_ventanas_que_ni_se_leen(exe: str) -> None:
    w = win("Cosa", exe) if exe else Win(1, 1, "Cosa", "")
    s, c = uia(w, Element("button", "x"))
    assert s.tree("cosa")["parar"] and c.hecho == []


def test_contrasenas_pagos_y_lo_irreversible() -> None:
    s, c = uia(
        win("App", "app.exe"), Element("textbox", "Clave", True, "secreto"), Element("button", "Pagar ahora"),
        Element("button", "Enviar"),
    )  # fmt: skip
    assert "secreto" not in s.tree("app")["elementos"]
    assert s.write("app", "u1", "x")["parar"] and s.click("app", "u2", True)["parar"]
    assert s.click("app", "u3", False)["requiere_confirmacion"] and c.hecho == []
    assert s.click("app", "u3", True)["ok"] and c.hecho == ["Enviar"]


def test_las_llaves_no_son_teclas() -> None:
    assert _literal("{Enter}(a)") == "{{}Enter{}}{(}a{)}"


@pytest.fixture
def casa(tmp_path: Path) -> Path:
    for f in ("Documents/Trabajo final.txt", "Documents/.oculto/a.txt", "Downloads/foto.png", "Downloads/instala.exe"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("contenido")
    for f in ("Documents/.env", "Documents/mi token.txt", "fuera.txt"):
        (tmp_path / f).write_text("SECRETO")
    return tmp_path


def test_buscar_abrir_leer_mover_y_tirar(casa: Path) -> None:
    tirado: list[Path] = []
    abierto: list[str] = []
    f = Files(casa, recycle=tirado.append, start=abierto.append)
    ruta = f.search("trabajo final")["archivos"][0]
    assert f.read(ruta)["texto"] == "contenido" and f.open(ruta)["ok"] and len(abierto) == 1
    assert f.recycle(ruta)["ok"] and tirado[0].name == "Trabajo final.txt"
    assert f.move(ruta, "Downloads")["ok"] and (casa / "Downloads/Trabajo final.txt").exists()
    (casa / ruta).write_text("otro")
    assert not f.move(ruta, "Downloads")["ok"]  # no pisa nada


@pytest.mark.parametrize(
    "ruta",
    ["fuera.txt", "Documents/../fuera.txt", "Documents/.env", "Documents/mi token.txt", "Documents/.oculto/a.txt",
     "Documents", "C:/Windows/win.ini", "/etc/passwd", "", "Documents/Trabajo final.txt:x"],
)  # fmt: skip
def test_fuera_de_las_carpetas_o_secreto_no_se_toca(casa: Path, ruta: str) -> None:
    f = Files(casa, recycle=lambda _p: pytest.fail("no"), start=lambda _p: pytest.fail("no"))
    for hacer in (f.read, f.open, f.recycle, lambda r: f.move(r, "Downloads")):
        assert not hacer(ruta)["ok"]


def test_un_programa_no_se_abre_como_archivo(casa: Path) -> None:
    assert not Files(casa, start=lambda _p: pytest.fail("no")).open("Downloads/instala.exe")["ok"]


def test_lo_delicado_se_confirma_aunque_la_configuracion_no_lo_diga() -> None:
    p = ConfirmationPolicy([])
    assert all(p.requires(t) for t in ("files.move", "files.trash", "clipboard.read", "apps.force_close"))
