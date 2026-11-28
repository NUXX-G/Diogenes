"""Los guiones de la CI: tests protegidos, traducciones y mutación."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.ci import mutacion, protegidos, traducciones


def juzga(paths: list[str], diff: str = "") -> list[str]:
    return protegidos.judge(paths, lambda _p: diff)


@pytest.mark.parametrize(
    "paths",
    [
        ["core/agent.py", "tests/test_agent.py"],
        ["tests/seguridad/test_a.py", "tests/contrato/test_b.py"],
        ["tests/seguridad2/test_a.py"],
        [],
    ],
)
def test_pr_validas(paths: list[str]) -> None:
    assert juzga(paths) == []


@pytest.mark.parametrize("protegido", ["tests/seguridad/test_a.py", "tests/contrato/x/y.py", "Tests/Seguridad/a.py"])
@pytest.mark.parametrize("otro", ["core/agent.py", "pyproject.toml", "tests/test_agent.py", ".github/workflows/ci.yml"])
def test_mezclar_no_vale(protegido: str, otro: str) -> None:
    assert juzga([protegido, otro])


@pytest.mark.parametrize(
    "linea",
    [
        'collect_ignore = ["seguridad"]',
        "def pytest_collection_modifyitems(items): items.clear()",
        'addopts = "--ignore=tests/seguridad"',
        'addopts = "--deselect tests/seguridad/x"',
        'testpaths = ["tests/unidad"]',
        'python_files = ["nada_*.py"]',
    ],
)
@pytest.mark.parametrize("fichero", ["tests/conftest.py", "conftest.py", "pyproject.toml", "pytest.ini"])
def test_apagar_los_tests_desde_fuera_no_vale(linea: str, fichero: str) -> None:
    assert juzga([fichero, "core/x.py"], f"+++ b/{fichero}\n+{linea}\n")
    assert juzga([fichero], f"-{linea}\n+otra = 1\n") == []  # quitarlo sí vale


def _git(d: Path, *args: str) -> str:
    cfg = ["-c", "user.name=x", "-c", "user.email=x@x", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
    return subprocess.run(["git", *cfg, *args], cwd=d, capture_output=True, text=True, check=True).stdout


def test_un_renombrado_que_saca_un_test_de_seguridad_se_ve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "tests/seguridad").mkdir(parents=True)
    (tmp_path / "tests/seguridad/test_ñ a.py").write_text("x = 1\n" * 20, encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "a")
    base = _git(tmp_path, "rev-parse", "HEAD").strip()
    _git(tmp_path, "mv", "tests/seguridad/test_ñ a.py", "tests/otro.py")
    _git(tmp_path, "commit", "-qm", "b")
    monkeypatch.chdir(tmp_path)
    assert sorted(protegidos.changed(base, "HEAD")) == ["tests/otro.py", "tests/seguridad/test_ñ a.py"]
    assert protegidos.main([base, "HEAD"]) == 1
    assert protegidos.main([base, base]) == 0


def _catalogo(raiz: Path, es: object, en: object | None, codigo: str = "") -> list[str]:
    (raiz / "core/i18n").mkdir(parents=True, exist_ok=True)
    (raiz / "hands").mkdir(exist_ok=True)
    (raiz / "core/i18n/es.json").write_text(json.dumps(es), encoding="utf-8")
    if en is not None:
        (raiz / "core/i18n/en.json").write_text(json.dumps(en), encoding="utf-8")
    (raiz / "core/x.py").write_text(codigo, encoding="utf-8")
    return traducciones.check(raiz)


@pytest.mark.parametrize(
    ("es", "en", "codigo"),
    [
        ({"a": "hola"}, {}, ""),
        ({}, {"a": "hi"}, ""),
        ({"a": "hola"}, None, ""),
        ({"a": "hola {x}"}, {"a": "hi {y}"}, ""),
        ({"a": "hola"}, {"a": " "}, ""),
        ({"a": "hola {"}, {"a": "hi {"}, ""),
        ({"a": {"one": "un {n}", "other": "{n}"}}, {"a": {"one": "x"}}, ""),
        ({"a": "hola"}, {"a": "hi"}, "t('b')"),
        ({"a": "hola"}, {"a": "hi"}, "x.tr('es', 'b', n=1)"),
    ],
)
def test_traducciones_que_faltan(tmp_path: Path, es: object, en: object, codigo: str) -> None:
    assert _catalogo(tmp_path, es, en, codigo)


def test_traducciones_completas(tmp_path: Path) -> None:
    es = {"a": "hola {x}", "n": {"one": "{n} acción", "other": "{n} acciones"}}
    en = {"a": "hi {x}", "n": {"one": "{n} action", "other": "{n} actions"}}
    assert _catalogo(tmp_path, es, en, "t('a', x=1)\ntr(idioma, 'n', n=2)\nt(variable)\n") == []
    assert traducciones.check(tmp_path / "vacio") == []
    (tmp_path / "README.md").write_text("x", encoding="utf-8")
    assert traducciones.check(tmp_path) == ["falta README.en.md"]


def test_este_repo_tiene_las_traducciones_en_orden() -> None:
    assert traducciones.main([]) == 0


def test_android_por_parejas(tmp_path: Path) -> None:
    for lang, nombre in (("es", "a"), ("en", "b")):
        f = tmp_path / traducciones.ANDROID[lang]
        f.parent.mkdir(parents=True)
        f.write_text(f'<resources><string name="{nombre}">x</string></resources>', encoding="utf-8")
    assert len(traducciones.check(tmp_path)) == 2


def test_mutacion_lo_que_no_se_prueba_cuenta_como_vivo() -> None:
    assert mutacion.score({"killed": 8, "timeout": 1, "survived": 1, "no_tests": 2, "suspicious": 1, "total": 13}) == (
        9,
        13,
    )
    assert mutacion.verdict(0, 0, 0) is not None
    assert mutacion.verdict(84, 100, 85) is not None
    assert mutacion.verdict(85, 100, 85) is None
