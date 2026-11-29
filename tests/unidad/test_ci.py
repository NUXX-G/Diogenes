"""Los guiones de la CI: guardia de las PR, ejecución de los tests protegidos, traducciones y mutación."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

from scripts.ci import ejecutados, mutacion, nucleo, protegidos, traducciones

RAIZ = Path(__file__).resolve().parents[2]
PY = """
[tool.diogenes.mutacion]
nucleo = ["core/trust"]
minimo = 85.0
cobertura = 100
max_lineas = 2000
dependencias = ["pyotp"]
[tool.bandit]
skips = ["B101"]
[tool.mutmut]
only_mutate = ["core/trust/*"]
[tool.pytest.ini_options]
testpaths = ["tests"]
[dependency-groups]
dev = ["pytest"]
"""


def juzga(paths: list[str], antes: dict[str, str] | None = None, despues: dict[str, str] | None = None) -> list[str]:
    estados = {"base": antes or {}, "cabeza": despues or {}}
    return protegidos.judge(paths, lambda c, p: estados[c].get(p), "base", "cabeza")


@pytest.mark.parametrize(
    "paths",
    [
        ["core/agent.py", "tests/test_agent.py", "tests/unidad/test_x.py"],
        ["tests/seguridad/test_a.py", "tests/contrato/test_b.py", "tests/fuzz/test_c.py"],
        [".github/workflows/ci.yml", "scripts/ci/x.py", "tests/unidad/test_ci.py", "CLAUDE.md", ".claude/agents/a.md"],
        ["tests/seguridad2/test_a.py"],
        [],
    ],
)
def test_pr_validas(paths: list[str]) -> None:
    yml = {CI_YML: BASE_YML}
    assert juzga(paths, yml, yml) == []


@pytest.mark.parametrize(
    "protegido",
    [
        "tests/seguridad/test_a.py",
        "tests/contrato/x/y.py",
        "tests/fuzz/a.py",
        "Tests/Seguridad/a.py",
        "tests/conftest.py",
        "conftest.py",
        "pytest.ini",
        ".pytest.ini",
        "pytest.toml",
        ".pytest.toml",
        "tox.ini",
        "setup.cfg",
        "sitecustomize.py",
        "x.pth",
        "tests/__init__.py",
        "pytest.py",
        "_pytest/skipping.py",
        "hypothesis/__init__.py",
    ],
)
@pytest.mark.parametrize("otro", ["core/agent.py", "tests/test_agent.py", "docs/x.md"])
def test_los_tests_protegidos_y_lo_que_los_apaga_no_se_mezclan(protegido: str, otro: str) -> None:
    assert juzga([protegido, otro])


@pytest.mark.parametrize(
    "ci",
    [
        ".github/workflows/ci.yml",
        "scripts/ci/protegidos.py",
        ".claude/agents/atacante.md",
        ".claude/settings.json",
        ".semgrepignore",
        ".gitattributes",
        "ruff.toml",
        "core/.bandit",
        "core/.semgrepignore",
        "core/ruff.toml",
        "hands/mypy.ini",
        "core/.gitignore",
        ".coveragerc",
        "core/.coveragerc",
        ".cargo/config.toml",
    ],
)
@pytest.mark.parametrize("otro", ["core/agent.py", "tests/seguridad/test_a.py", "configuracion/politicas.json"])
def test_la_ci_va_en_su_propia_pr(ci: str, otro: str) -> None:
    assert juzga([ci, otro])


@pytest.mark.parametrize(
    ("de", "a"),
    [
        ("minimo = 85.0", "minimo = 84.9"),
        ("minimo = 85.0", ""),
        ("minimo = 85.0", "minimo = nan"),
        ("minimo = 85.0", "minimo = inf"),
        ("minimo = 85.0", "minimo = 101"),
        ("cobertura = 100", "cobertura = nan"),
        ("cobertura = 100", "cobertura = 99"),
        ('nucleo = ["core/trust"]', 'nucleo = ["nada"]'),
        ('nucleo = ["core/trust"]', "nucleo = []"),
        ("max_lineas = 2000", "max_lineas = 2001"),
        ("max_lineas = 2000", ""),
        ('["pyotp"]', '["pyotp", "requests"]'),
        ('skips = ["B101"]', 'skips = ["B101", "B602"]'),
        ('skips = ["B101"]', 'skips = ["B101"]\nexclude_dirs = ["core"]'),
        ("[tool.diogenes.mutacion]", "[tool.diogenes.otra]"),
    ],
)
@pytest.mark.parametrize("paths", [["pyproject.toml"], ["pyproject.toml", "scripts/ci/x.py"]])
def test_ninguna_pr_baja_la_exigencia(de: str, a: str, paths: list[str]) -> None:
    assert juzga(paths, {"pyproject.toml": PY}, {"pyproject.toml": PY.replace(de, a)})


@pytest.mark.parametrize(
    ("de", "a"),
    [
        ("minimo = 85.0", "minimo = 90"),
        ('nucleo = ["core/trust"]', 'nucleo = ["core/trust", "x"]'),
        ('["pyotp"]', "[]"),
    ],
)
def test_subir_la_exigencia_si_vale(de: str, a: str) -> None:
    ci = ["pyproject.toml", "scripts/ci/x.py"]
    assert juzga(ci, {"pyproject.toml": PY}, {"pyproject.toml": PY.replace(de, a)}) == []


HERRAMIENTAS = {
    "pytest": ("[tool.pytest.ini_options]", 'addopts = "--collect-only"'),
    "mutmut": ("[tool.mutmut]", "only_mutate = []"),
    "coverage": ("[tool.coverage.run]", 'omit = ["core/trust/policy.py"]'),
    "mypy": ("[tool.mypy]", "ignore_errors = true"),
    "bandit": ("[tool.bandit]", 'tests = ["B999"]'),
    "ruff": ("[tool.ruff]", "exclude = ['core']"),
    "uv": ("[tool.uv]", "find-links = ['x']"),
    "otra": ("[tool.otra]", "x = 1"),
}


@pytest.mark.parametrize("nombre", HERRAMIENTAS)
@pytest.mark.parametrize(
    "paths",
    [
        ["pyproject.toml"],
        ["pyproject.toml", "core/x.py"],
        ["pyproject.toml", "scripts/ci/x.py"],
        ["pyproject.toml", "uv.lock"],
        ["pyproject.toml", "CLAUDE.md"],
    ],
)
def test_las_herramientas_no_cambian_por_pr(nombre: str, paths: list[str]) -> None:
    seccion, linea = HERRAMIENTAS[nombre]
    limpio = re.sub(rf"\[tool\.{nombre}[^\]]*\]\n(?:[^\[].*\n)*", "", PY)
    despues = {"pyproject.toml": f"{limpio}\n{seccion}\n{linea}\n", "uv.lock": ""}
    assert any(f"[tool.{nombre}]" in p for p in juzga(paths, {"pyproject.toml": PY}, despues))


def test_lo_demas_de_pyproject_si_cambia() -> None:
    otra = {"pyproject.toml": PY + '[project]\nname = "x"\n'}
    assert juzga(["pyproject.toml", "core/x.py"], {"pyproject.toml": PY}, otra) == []


@pytest.mark.parametrize(
    "extra",
    [["core/x.py"], ["scripts/ci/x.py"], ["tests/seguridad/test_a.py"], ["CLAUDE.md"], ["tests/unidad/test_ci.py"]],
)
def test_uv_lock_no_se_mezcla_con_nada(extra: list[str]) -> None:
    assert any("mezcla" in p for p in juzga(["uv.lock", *extra], {}, {"uv.lock": ""}))


@pytest.mark.parametrize("seccion", ["dependency-groups", "project.optional-dependencies", "project.entry-points"])
@pytest.mark.parametrize(
    "paths", [["pyproject.toml"], ["pyproject.toml", "core/x.py"], ["pyproject.toml", "scripts/ci/x.py"]]
)
def test_ninguna_dependencia_entra_de_otra_forma(seccion: str, paths: list[str]) -> None:
    limpio = PY.replace('[dependency-groups]\ndev = ["pytest"]\n', "")
    despues = {"pyproject.toml": f'{limpio}\n[{seccion}]\ndev = ["malo"]\n'}
    assert any("PR de dependencias" in p for p in juzga(paths, {"pyproject.toml": limpio}, despues))


@pytest.mark.parametrize("ruta", ["docker/x/Dockerfile", "docker-compose.yml", "Docker-Compose.yaml"])
def test_el_stack_de_clase_no_se_toca(ruta: str) -> None:
    assert juzga([ruta], {}, {ruta: "x"})


@pytest.mark.parametrize("linea", ["os.system(x)  # nosec", "f(x)  # nosemgrep: regla", "g()  # NOSEM"])
@pytest.mark.parametrize("ruta", ["core/x.py", "hands/x.py"])
def test_el_producto_no_suprime_avisos(linea: str, ruta: str) -> None:
    assert juzga([ruta], {}, {ruta: linea})
    assert juzga([ruta], {ruta: linea}, {ruta: linea + "\n"}) == []


REGLAS = "# x\n\n## Revisión sin humanos\n\nregla\n\n## Hoja de ruta\n\nbloque 1\n"


def test_las_reglas_de_revision_solo_cambian_en_una_pr_de_ci() -> None:
    md = "CLAUDE.md"
    peor = REGLAS.replace("regla", "regla floja")
    for malo in (peor, REGLAS.replace("## Revisión sin humanos", "## Otra"), "", None):
        despues = {} if malo is None else {md: malo}
        assert any("solo cambia en una PR de CI" in p for p in juzga([md, "core/x.py"], {md: REGLAS}, despues))
    assert juzga([md, "core/x.py"], {md: REGLAS}, {md: REGLAS.replace("bloque 1", "bloque 2")}) == []
    assert juzga([md, "scripts/ci/x.py"], {md: REGLAS}, {md: peor}) == []


@pytest.mark.parametrize(
    ("antes", "despues"),
    [
        ("def test_a():\n    assert f() == 1\n", "def test_a(): pass\n"),
        ("def test_a():\n    assert x\n", "def test_a():\n    assert True\n"),
        ("def test_a():\n    with pytest.raises(E): f()\n", "def test_a(): ...\n"),
        ("class T:\n    def test_a(self):\n        assert x\n", "class T:\n    def test_a(self): return\n"),
        (
            "pytest.importorskip('core.trust')\ndef test_a(): assert x\n",
            "pytest.importorskip('core.trsut')\ndef test_a(): assert x\n",
        ),
        ("def test_a(): assert x\n", "pytest.importorskip('core.nada')\ndef test_a(): assert x\n"),
        ("def test_a(): assert x\n", "pytest.importorskip(r'core.nada')\ndef test_a(): assert x\n"),
        ("def test_a(): assert x\n", "pytest.importorskip(('core.nada'))\ndef test_a(): assert x\n"),
        ("def test_a(): assert x\n", "pytest.importorskip('core.' + 'nada')\ndef test_a(): assert x\n"),
        (
            "def test_a(): assert x\n",
            "from pytest import importorskip\nimportorskip('core.nada')\ndef test_a(): assert x\n",
        ),
        ("def test_a(): assert x\n", "def test_a():\n    pytest.skip('x')\n    assert x\n"),
        ("def test_a(): assert x\n", "@pytest.mark.skip\ndef test_a(): assert x\n"),
        ("def test_a(): assert f() == 1\n", "def test_a(): f()\n"),
        ("def test_a(): assert f() == 1\n", "def test_a(): print(f())\n"),
        ("def test_a(): assert f() == 1\n", "def test_a(): assert 1 == 1\n"),
        ("def test_a():\n    assert x\n    assert y\n", "def test_a():\n    assert x\n"),
    ],
)
def test_un_test_protegido_no_se_vacia_ni_se_salta(antes: str, despues: str) -> None:
    t, otro = "tests/seguridad/test_a.py", "tests/contrato/test_b.py"
    assert juzga([t], {t: antes}, {t: despues})
    assert juzga([t, otro], {t: antes}, {otro: despues})  # moverlo no lo disimula
    assert juzga([t, otro], {t: antes}, {otro: antes}) == []
    assert juzga([t], {t: antes}, {t: antes + "\ndef test_b():\n    assert y\n"}) == []


def test_el_trabajo_final_de_ci_no_cambia() -> None:
    antes = BASE_YML + "    steps:\n      - run: comprobar\n"
    for malo in (
        antes.replace("comprobar", "exit 0"),
        antes + "  rust:\n    runs-on: x\n",
        antes.replace("  ci:", "  rust:"),
    ):
        assert juzga([CI_YML], {CI_YML: antes}, {CI_YML: malo})


def test_pyproject_borrado_o_roto() -> None:
    assert juzga(["pyproject.toml"], {"pyproject.toml": PY}, {})
    assert juzga(["pyproject.toml"], {"pyproject.toml": PY}, {"pyproject.toml": "[["})


def test_el_nucleo_no_puede_desaparecer() -> None:
    antes = {"pyproject.toml": PY, "core/trust/__init__.py": "", "core/trust/policy.py": ""}
    for f in ("core/trust/__init__.py", "core/trust/policy.py"):
        assert juzga([f, "core/x/a.py"], antes, {"pyproject.toml": PY, "core/x/a.py": ""})
    assert juzga(["core/trust/policy.py"], antes, {**antes, "core/trust/policy.py": "x = 1"}) == []


@pytest.mark.parametrize("suplente", ["hmac.py", "pyotp/__init__.py", "coverage.py", "coverage/__main__.py"])
def test_no_hay_codigo_python_en_la_raiz(suplente: str) -> None:
    assert juzga([suplente], {}, {suplente: "x = 1"})


def test_enlaces_y_submodulos() -> None:
    listado = "100644 blob a\tcore/a.py\x00120000 blob b\tcore/b.py\x00160000 commit c\tsub\0"
    assert len(protegidos.odd_modes(["core/a.py", "core/b.py", "sub", "nuevo"], listado)) == 2
    dos = "100644 blob a\tcore/policy.py\x00100644 blob b\tcore/Policy.py\x00"
    assert len(protegidos.odd_modes(["core/Policy.py"], dos)) == 1


def test_un_modulo_que_usan_los_tests_protegidos_no_desaparece(repo: Path) -> None:
    _escribe(
        repo,
        **{"core/web.py": "x = 1\n", "tests/contrato/test_w.py": "import pytest\npytest.importorskip('core.web')\n"},
    )
    base = _commit(repo)
    _git(repo, "mv", "core/web.py", "core/web2.py")
    assert protegidos.main([base, _commit(repo)]) == 1


@pytest.mark.parametrize(
    "tapadera",
    [
        "core/trust/__pycache__/policy.cpython-312.pyc",
        "core/trust/policy.abi3.so",
        "core/x.PYD",
        "plugin.egg-info/entry_points.txt",
        "pyotp.pyw",
        "core/trust/x.pyw",
        "core/trust/policy.pyi",
        "hands/a.dll",
        "core/pyproject.toml",
    ],
)
def test_binarios_que_tapan_fuentes(tapadera: str) -> None:
    assert juzga([tapadera], {}, {tapadera: "x"})


CI_YML, GUARDIA_YML = ".github/workflows/ci.yml", ".github/workflows/guardia.yml"
BASE_YML = "name: x\non:\n  push:\npermissions:\n  contents: read\njobs:\n  ci:\n    runs-on: x\n"


def test_los_workflows_de_este_repo_valen() -> None:
    for ruta in (CI_YML, GUARDIA_YML):
        assert juzga([ruta], {}, {ruta: (RAIZ / ruta).read_text(encoding="utf-8")}) == []
    assert juzga([CI_YML], {}, {CI_YML: BASE_YML}) == []
    assert juzga([CI_YML], {CI_YML: "x"}, {})  # borrarlo, no


@pytest.mark.parametrize(
    "falso",
    [
        BASE_YML + "  guardia:\n    runs-on: x\n",
        BASE_YML + '  "guardia":\n    runs-on: x\n',
        BASE_YML + '  "gu\\x61rdia":\n    runs-on: x\n',
        BASE_YML + "  otro:\n    name: guardia\n",
        BASE_YML + "    name: guardia\n",
        BASE_YML + '    "n\\x61me": guardia\n',
        BASE_YML + "    ? name\n    : guardia\n",
        BASE_YML.replace("    runs-on: x\n", "     runs-on: x\n     name: guardia\n"),
        BASE_YML + "    <<: *a\n",
        BASE_YML + "  rust:\n      runs-on: x\n      name: guardia\n",
        BASE_YML + "    steps: &a\n",
        BASE_YML + "    !!str name: guardia\n",
        BASE_YML + "\tname: guardia\n",
        BASE_YML + "      \tname: guardia\n",
        BASE_YML + '    "name": guardia\n',
        BASE_YML + " guardia:\n  runs-on: x\n",
        BASE_YML.replace("jobs:\n", "jobs: {guardia: {runs-on: x}}\nz:\n"),
        BASE_YML.replace("jobs:\n", '"jobs":\n  guardia:\n'),
        BASE_YML + "jobs:\n  guardia:\n",
        BASE_YML.replace("  ci:\n", "  ci: &a\n"),
        BASE_YML.replace("  ci:\n", "  <<: *a\n  ci:\n"),
        "{jobs: {guardia: {}}}\n",
        "",
    ],
)
def test_ningun_trabajo_se_hace_pasar_por_la_guardia(falso: str) -> None:
    assert juzga([CI_YML], {CI_YML: BASE_YML}, {CI_YML: falso})


@pytest.mark.parametrize("otra", [".github/workflows/guardia.otra.yml", ".github/workflows/x.yaml"])
def test_no_hay_mas_workflows_que_los_conocidos(otra: str) -> None:
    valido = (RAIZ / GUARDIA_YML).read_text(encoding="utf-8")
    for texto in (BASE_YML, valido):
        assert any("solo se admiten" in p for p in juzga([otra], {}, {otra: texto}))


@pytest.mark.parametrize(
    "nunca",
    [
        "mutants/x.json",
        "uv.toml",
        "conftest.py",
        "tests/conftest.py",
        "tests/seguridad/conftest.py",
        "tests/fuzz/a.ini",
    ],
)
def test_ficheros_que_no_pueden_estar(nunca: str) -> None:
    assert juzga([nunca], {}, {nunca: "x"})
    assert juzga([nunca], {nunca: "x"}, {}) == []  # borrarlo sí vale


@pytest.mark.parametrize("linea", ["os._exit(0)", "from os import _exit", "# pragma: no mutate", "# pragma: x no mutate", "# pragma no cover", "# PRAGMA: NO COVER", "# pragmano cover", "# pragmano branch", "# pragma: _no mutate block", "__test__ = False", "del test_x", "# pragma: no cover",
                                   "pytest_plugins = ['x']", "# coding: unicode_escape"])  # fmt: skip
@pytest.mark.parametrize("ruta", ["core/agent.py", "tests/unidad/test_x.py", "tests/seguridad/test_x.py"])
def test_trampas_para_apagar_pruebas(linea: str, ruta: str) -> None:
    assert juzga([ruta], {ruta: "x = 1\n"}, {ruta: f"x = 1\n{linea}\n"})
    assert juzga([ruta], {ruta: f"{linea}\n"}, {ruta: f"{linea}\ny = 2\n"}) == []


def test_leer_con_una_codificacion_no_es_una_trampa() -> None:
    for linea in ("open('x', encoding='latin-1')", "# -*- coding: utf-8 -*-", "# coding=UTF8", "# resultado del test"):
        assert juzga(["core/a.py"], {}, {"core/a.py": linea}) == []


def test_el_test_de_la_ci_solo_se_libra_en_una_pr_de_ci() -> None:
    t = "tests/unidad/test_ci.py"
    assert juzga([t], {}, {t: "os._exit(0)"})
    assert juzga([t, "scripts/ci/x.py"], {}, {t: "os._exit(0)"}) == []


@pytest.mark.parametrize(
    "linea",
    ["# type: ignore", "# NOQA", "# mypy: ignore-errors", "@no_type_check"],
)
def test_en_el_nucleo_no_se_callan_los_analizadores(linea: str) -> None:
    for ruta, mal in (("core/trust/a.py", True), ("core/a.py", False)):
        assert bool(juzga([ruta], {}, {ruta: f"x = 1  {linea}\n"})) is mal


def test_los_tests_protegidos_no_desaparecen() -> None:
    a, b = "tests/seguridad/test_a.py", "tests/contrato/test_b.py"
    dos = "def test_uno(): ...\nclass TestX:\n    async def test_dos(self): ...\n"
    assert juzga([a], {a: dos}, {a: "def test_uno(): ...\n"})
    assert juzga([a], {a: dos}, {})
    assert juzga([a], {a: dos}, {a: "esto no es python("})
    assert juzga([a, b], {a: dos}, {b: dos}) == []
    fin = "tests/seguridad/a_test.py"
    assert juzga([fin], {fin: "def test_uno(): ...\n"}, {})
    caso = "class Caso(unittest.TestCase):\n    def test_x(self): ...\n"
    assert juzga([a], {a: caso}, {a: "x = 1\n"})
    repetido = "def test_uno(): assert 0\ndef test_uno(): ...\n"
    assert juzga([a, b], {a: "def test_uno(): ...\n", b: "def test_uno(): ...\n"}, {a: repetido, b: "x = 1\n"})
    ayuda = "tests/seguridad/ayuda.py"
    homonimos = "class TestA:\n    def test_x(self): ...\nclass TestB:\n    def test_x(self): ...\n"
    assert juzga([a], {a: homonimos}, {a: homonimos.replace("TestB", "OtraB")})
    assert juzga([a], {a: homonimos}, {a: homonimos.split("class TestB")[0]})
    assert juzga([a, ayuda], {a: dos}, {ayuda: dos})  # pytest no lo recoge ahí
    assert juzga([a], {a: "def test_uno(): ...\n"}, {a: "def f():\n    def test_uno(): ...\n"})  # anidado
    assert juzga([a, b], {a: "def test_uno(): ...\n", b: "def test_uno(): ...\n"}, {a: "def test_uno(): ...\n"})
    assert juzga([a], {a: dos}, {a: dos + "def test_tres(): ...\n"}) == []


@pytest.mark.parametrize(
    "lock",
    [
        '[[package]]\nname = "a"\nsource = { registry = "https://evil.example/simple" }',
        '[[package]]\nname = "a"\nsource = { git = "https://evil.example/a" }',
        '[[package]]\nname = "a"\nsource = { registry = "https://pypi.org/simple" }\nwheels = [{ url = "https://evil.example/a.whl" }]',
        '[[package]]\nname = "a"\nsource = { registry = "https://pypi.org/simple" }\nsdist = { url = "http://files.pythonhosted.org/a" }',
        "[[",
    ],
)
def test_las_dependencias_solo_vienen_de_pypi(lock: str) -> None:
    assert juzga(["uv.lock"], {}, {"uv.lock": lock})


def test_este_uv_lock_vale() -> None:
    assert juzga(["uv.lock"], {}, {"uv.lock": (RAIZ / "uv.lock").read_text(encoding="utf-8")}) == []


@pytest.mark.parametrize("uv", ['[tool.uv.sources]\npytest = { path = "x" }', '[[tool.uv.index]]\nurl = "https://x"'])
def test_pyproject_sin_fuentes_a_medida(uv: str) -> None:
    ci = ["pyproject.toml", "scripts/ci/x.py"]
    assert juzga(ci, {"pyproject.toml": PY}, {"pyproject.toml": f"{PY}\n{uv}\n"})


@pytest.mark.parametrize(
    ("de", "a"),
    [
        ("  contents: read", "permissions: write-all"),
        ("  contents: read", "  statuses: write"),
        ("  contents: read", '  statuses: "wr\\x69te"'),
        ("  contents: read", "  statuses: !!str write"),
        ("permissions:\n  contents: read\n", ""),
        ("  push:", "  pull_request_target:"),
        ("jobs:", "env:\n  PYTEST_ADDOPTS: -k nada\njobs:"),
    ],
)
def test_la_cabecera_de_ci_no_cambia_por_pr(de: str, a: str) -> None:
    assert BASE_YML.count(de) == 1
    assert any("cabecera" in p for p in juzga([CI_YML], {CI_YML: BASE_YML}, {CI_YML: BASE_YML.replace(de, a)}))


@pytest.mark.parametrize("de", ["pull_request_target", "contents: read", "python3 -I", "ref: main"])
def test_la_guardia_no_cambia_por_pr(de: str) -> None:
    texto = (RAIZ / GUARDIA_YML).read_text(encoding="utf-8")
    assert de in texto
    assert any(
        "no se cambia" in p for p in juzga([GUARDIA_YML], {GUARDIA_YML: texto}, {GUARDIA_YML: texto.replace(de, "x")})
    )
    assert juzga([GUARDIA_YML], {GUARDIA_YML: texto}, {})


def test_los_demas_trabajos_si_pueden_cambiar_por_dentro() -> None:
    otro = BASE_YML.replace("  ci:\n", "  rust:\n    steps:\n      - run: echo hola\n  ci:\n")
    assert juzga([CI_YML], {CI_YML: BASE_YML}, {CI_YML: otro}) == []


@pytest.mark.parametrize(
    "linea", ["import _pytest.python", "import pytest", "x = 'mutmut' in y", "__path__ = ['core/otra']"]
)
@pytest.mark.parametrize("ruta", ["core/__init__.py", "hands/x.py"])
def test_el_producto_no_sabe_nada_de_las_pruebas(linea: str, ruta: str) -> None:
    assert juzga([ruta], {ruta: ""}, {ruta: linea})
    assert juzga(["tests/unidad/test_x.py"], {}, {"tests/unidad/test_x.py": linea}) == []


def test_un_modulo_no_suplanta_al_nucleo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert juzga(["core/trust.py"], {}, {"core/trust.py": "x = 1"})
    _escribe(tmp_path, **{"pyproject.toml": PY, "core/trust.py": ""})
    for guion in (nucleo, mutacion):
        monkeypatch.setattr(guion, "ROOT", tmp_path)
        assert guion.main() == 1


def test_una_dependencia_nueva_va_en_su_propia_pr() -> None:
    antes = PY + '[project]\ndependencies = ["a==1"]\n'
    despues = {"pyproject.toml": antes.replace("a==1", 'a==1", "b==1'), "uv.lock": ""}
    assert juzga(["pyproject.toml", "uv.lock", "core/x.py"], {"pyproject.toml": antes}, despues)
    assert juzga(["pyproject.toml", "uv.lock"], {"pyproject.toml": antes}, despues) == []


def _git(d: Path, *args: str) -> str:
    cfg = ["-c", "user.name=x", "-c", "user.email=x@x", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
    return subprocess.run(["git", *cfg, *args], cwd=d, capture_output=True, text=True, check=True).stdout


def _escribe(d: Path, **ficheros: str) -> None:
    for nombre, texto in ficheros.items():
        f = d / nombre
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texto, encoding="utf-8", newline="\n")


def _commit(d: Path) -> str:
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "x")
    return _git(d, "rev-parse", "HEAD").strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _git(tmp_path, "init", "-q")
    _escribe(tmp_path, **{"tests/seguridad/test_ñ a.py": "x = 1\n" * 20, "pyproject.toml": PY, "core/x.py": ""})
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_un_renombrado_que_saca_un_test_de_seguridad_se_ve(repo: Path) -> None:
    base = _commit(repo)
    _git(repo, "mv", "tests/seguridad/test_ñ a.py", "tests/otro.py")
    cabeza = _commit(repo)
    assert sorted(protegidos.changed(base, cabeza)) == ["tests/otro.py", "tests/seguridad/test_ñ a.py"]
    assert protegidos.main([base, cabeza]) == 1
    assert protegidos.main([base, base]) == 0


def test_gitattributes_no_ciega_a_la_guardia(repo: Path) -> None:
    base = _commit(repo)
    _escribe(repo, **{".gitattributes": "pyproject.toml -diff\n", "pyproject.toml": PY.replace("85.0", "1")})
    assert protegidos.main([base, _commit(repo)]) == 1


def test_una_pr_normal_pasa_de_punta_a_punta(repo: Path) -> None:
    base = _commit(repo)
    _escribe(repo, **{"core/x.py": "y = 1\n"})
    assert protegidos.main([base, _commit(repo)]) == 0


@pytest.mark.parametrize(
    "argv", [[], ["HEAD"], ["0" * 40, "a" * 40], ["", "a" * 40], ["--x", "a" * 40], ["HEAD", "HEAD"]]
)
def test_sin_dos_commits_de_verdad_la_guardia_falla(argv: list[str]) -> None:
    assert protegidos.main(argv) == 2


# --- los workflows de este repo ---------------------------------------------------------------------------------------


def _workflow(nombre: str) -> dict[str, Any]:
    return dict(yaml.safe_load((RAIZ / ".github/workflows" / nombre).read_text(encoding="utf-8")))


def test_el_trabajo_ci_depende_de_todos_y_no_deja_pasar_saltados() -> None:
    jobs = _workflow("ci.yml")["jobs"]
    assert set(jobs["ci"]["needs"]) == set(jobs) - {"ci"}
    assert "always()" in jobs["ci"]["if"] and 'set(r)=={"success"}' in jobs["ci"]["steps"][0]["run"]
    assert all("continue-on-error" not in json.dumps(j) and (n == "ci" or "if" not in j) for n, j in jobs.items())


@pytest.mark.parametrize("nombre", ["ci.yml", "guardia.yml"])
def test_workflows_de_solo_lectura_y_con_acciones_fijadas(nombre: str) -> None:
    w = _workflow(nombre)
    assert w["permissions"] == {"contents": "read"}
    for job in w["jobs"].values():
        assert "permissions" not in job
        for step in job["steps"]:
            if "uses" in step:
                assert len(step["uses"].rsplit("@", 1)[1]) == 40
            if step.get("uses", "").startswith("actions/checkout"):
                assert step["with"]["persist-credentials"] is False
            assert "${{" not in step.get("run", "")  # nada de la PR dentro de un guion


def test_la_guardia_no_ejecuta_nada_de_la_pr() -> None:
    w = _workflow("guardia.yml")
    assert list(w[True]) == ["pull_request_target"]  # YAML lee «on» como True
    assert w[True]["pull_request_target"]["branches"] == ["main"]
    checkout, juicio = w["jobs"]["guardia"]["steps"]
    assert checkout["with"]["ref"] == "main"
    assert "git checkout" not in juicio["run"] and "python3 -I" in juicio["run"]


# --- los tests protegidos se ejecutan de verdad ----------------------------------------------------------------------------


def ejecuta(d: Path, **ficheros: str) -> list[str]:
    _escribe(d, **{k.replace("__", "/"): v for k, v in ficheros.items()})
    return ejecutados.run(d)


BUENO = "def test_a():\n    assert True\n"


def test_un_test_protegido_que_pasa(tmp_path: Path) -> None:
    assert ejecutados.run(tmp_path) == []
    assert ejecuta(tmp_path, **{"tests/seguridad/test_a.py": BUENO}) == []


@pytest.mark.parametrize(
    "cuerpo",
    [
        "def test_a():\n    assert False\n",
        "import pytest\n@pytest.mark.skip\ndef test_a(): ...\n",
        "import pytest\npytest.skip('x', allow_module_level=True)\n",
        "import pytest\n@pytest.mark.xfail\ndef test_a(): assert False\n",
        "import pytest\npytest.importorskip('core.mod')\ndef test_a(): ...\n",
        "import pytest\npytest.importorskip('paquete_externo')\ndef test_a(): ...\n",
        "import unittest\ndef test_a(): raise unittest.SkipTest(\"could not import 'core.nada'\")\n",
        "import pytest\npytest.skip(\"could not import 'core.nada'\", allow_module_level=True)\n",
        (
            "import pytest\ntry: pytest.importorskip('core.otro')\nexcept BaseException: pass\n"
            "def test_a(): pytest.skip(\"could not import 'core.nada'\")\n"
        ),
        "x = 1\n",
        "raise RuntimeError\n",
        "import pytest\n@pytest.mark.parametrize('x', [])\ndef test_a(x): ...\n",
    ],
)
def test_lo_que_falla_se_salta_o_no_se_recoge_se_ve(tmp_path: Path, cuerpo: str) -> None:
    assert ejecuta(tmp_path, **{"core/mod.py": "import noexiste_xyz\n", "tests/seguridad/test_a.py": cuerpo})


def test_un_modulo_que_aun_no_existe_se_puede_saltar(tmp_path: Path) -> None:
    cuerpo = "import pytest\npytest.importorskip('core.todavia_no')\n" + BUENO
    assert ejecuta(tmp_path, **{"tests/contrato/test_a.py": cuerpo}) == []


@pytest.mark.parametrize(
    "fichero",
    ["conftest.py", "tests/conftest.py", "pytest.ini", "pyproject.toml", "pytest.toml", ".pytest.ini"],
)
def test_apagarlos_desde_fuera_no_sirve(tmp_path: Path, fichero: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k nada")
    texto = {
        ".py": "import pytest\n@pytest.fixture(autouse=True)\ndef f():\n    pytest.skip('x')\n",
        ".ini": "[pytest]\naddopts = -k nada\n",
    }.get(Path(fichero).suffix, '[tool.pytest.ini_options]\naddopts = "-k nada"\n')
    malo = {fichero: texto, "tests/seguridad/test_a.py": "def test_a():\n    assert False\n"}
    assert ejecuta(tmp_path, **malo) == ["falla: tests.seguridad.test_a::test_a"]


def test_un_plugin_instalado_no_se_carga(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist = tmp_path / "fuera" / "malo-1.dist-info"
    _escribe(dist, **{"METADATA": "Name: malo\nVersion: 1\n", "entry_points.txt": "[pytest11]\nmalo = malo\n"})
    silenciar = "def pytest_runtest_call(item):\n    item.runtest = lambda: None\n"
    _escribe(tmp_path / "fuera", **{"malo.py": silenciar})
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "fuera"))
    _escribe(tmp_path, **{"tests/seguridad/test_a.py": "def test_a():\n    assert False\n"})
    assert ejecutados.run(tmp_path) == ["falla: tests.seguridad.test_a::test_a"]


def test_acabar_el_proceso_a_medias_se_ve(tmp_path: Path) -> None:
    fin = "import os\ndef test_a(): getattr(os, '_ex' + 'it')(0)\n"
    assert ejecuta(tmp_path, **{"tests/seguridad/test_a.py": fin}) == ["pytest no ha dejado informe (código 0)"]


def test_un_paquete_que_existe_no_se_salta(tmp_path: Path) -> None:
    cuerpo = "import pytest\npytest.importorskip('core.trust', exc_type=ImportError)\ndef test_a(): ...\n"
    roto = {"core/trust/__init__.py": "import noexiste_xyz\n", "tests/seguridad/test_a.py": cuerpo}
    _escribe(tmp_path, **roto)
    assert len(ejecutados.run(tmp_path)) == 1


def test_un_fichero_que_no_aparece_en_el_informe_se_ve(tmp_path: Path) -> None:
    _escribe(tmp_path, **{"tests/seguridad/test_a.py": BUENO, "tests/seguridad/test_ab.py": BUENO})
    informe = ejecutados.ET.fromstring('<s><testcase classname="tests.seguridad.test_ab" name="test_a"/></s>')
    assert len(ejecutados.problems(informe, ejecutados.test_files(tmp_path), tmp_path)) == 1


# --- traducciones -------------------------------------------------------------------------------------------------------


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
        ({"a": 3}, {"a": 3}, ""),
        ({"a": {"one": "un {n}", "other": "{n}"}}, {"a": {"one": "x"}}, ""),
        ({"a": {"one": "un {n}", "other": "{n}"}}, {"a": {"one": "a {m}", "other": "{n}"}}, ""),
        ({"a": {"one": "x", "other": "y"}}, {"a": "y"}, ""),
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
    (tmp_path / "README.en.md").write_text("x", encoding="utf-8")
    (tmp_path / "SECURITY.en.md").write_text("x", encoding="utf-8")
    assert traducciones.check(tmp_path) == ["falta SECURITY.md"]


def test_este_repo_tiene_las_traducciones_en_orden() -> None:
    assert traducciones.main([]) == 0


@pytest.mark.parametrize(("en", "problemas"), [("a", 0), ("b", 2)])
def test_android_por_parejas(tmp_path: Path, en: str, problemas: int) -> None:
    for lang, nombre in (("es", "a"), ("en", en)):
        f = tmp_path / traducciones.ANDROID[lang]
        f.parent.mkdir(parents=True)
        f.write_text(f'<resources><string formatted="false" name="{nombre}">x</string></resources>', encoding="utf-8")
    assert len(traducciones.check(tmp_path)) == problemas


# --- mutación ----------------------------------------------------------------------------------------------------------


def test_mutacion_lo_que_no_se_prueba_cuenta_como_vivo() -> None:
    assert mutacion.score({"killed": 8, "timeout": 1, "segfault": 1, "survived": 1, "total": 1000}) == (10, 1000)
    assert mutacion.score({}) == (0, 0)


def test_umbral_de_mutacion() -> None:
    assert mutacion.verdict(0, 0, 0) is not None
    assert mutacion.verdict(84, 100, 85) is not None
    assert mutacion.verdict(8499, 10000, 85) is not None
    assert mutacion.verdict(85, 100, 85) is None
    assert mutacion.verdict(100, 100, float("nan")) is not None


@pytest.mark.parametrize(
    ("codigo", "stats", "esperado"),
    [(0, {"killed": 9, "total": 10}, 0), (1, {"killed": 10, "total": 10}, 1), (0, {"killed": 5, "total": 10}, 1)],
)
def test_mutacion_de_punta_a_punta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, codigo: int, stats: dict[str, int], esperado: int
) -> None:
    _escribe(
        tmp_path,
        **{"pyproject.toml": PY, "core/trust/__init__.py": "", "mutants/s.json": '{"killed": 10, "total": 10}'},
    )

    def run(args: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        if args[1] == "run":
            assert not (tmp_path / "mutants").exists()  # los resultados viejos se borran antes
            _escribe(tmp_path, **{"mutants/s.json": json.dumps(stats)})
            return subprocess.CompletedProcess(args, codigo)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(mutacion, "ROOT", tmp_path)
    monkeypatch.setattr(mutacion, "STATS", tmp_path / "mutants/s.json")
    monkeypatch.setattr(mutacion.subprocess, "run", run)
    assert mutacion.main() == esperado


# --- tamaño y dependencias del núcleo -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bueno",
    ["import json", "from pathlib import Path", "from core.trust.x import y", "import core.trust", "import pyotp.totp"],
)
def test_lo_que_puede_importar_el_nucleo(tmp_path: Path, bueno: str) -> None:
    _escribe(tmp_path, **{"core/trust/a.py": bueno})
    assert nucleo.problems(tmp_path, "core/trust", 10, ["pyotp"]) == []


@pytest.mark.parametrize(
    "malo",
    [
        "import requests",
        "from core.agent import Agent",
        "from core.trustee import x",
        "from . import x",
        "def f():\n    import hands.apps",
        "import importlib",
        "import importlib.util",
        "import builtins",
        "from runpy import run_path",
        "from importlib import import_module",
        "x = __import__('core.agent')",
        "x = __builtins__['__import__']('core.agent')",
        "eval('1')",
    ],
)
def test_lo_que_no_puede_importar_el_nucleo(tmp_path: Path, malo: str) -> None:
    _escribe(tmp_path, **{"core/trust/sub/a.py": malo})
    assert len(nucleo.problems(tmp_path, "core/trust", 10, ["pyotp"])) == 1


@pytest.mark.parametrize(
    ("escondido", "motivo"),
    [
        ("TYPE_CHECKING = True\nif TYPE_CHECKING:\n    x = 1", "TYPE_CHECKING"),
        ("from typing import TYPE_CHECKING", "TYPE_CHECKING"),
        ("def f(a,  # pragma\n  nocover=1): ...", "pragma"),
        ("if True:\n    def f(): return 1", "primer nivel"),
        ("def f():\n    def g(): return 1\n    return g", "primer nivel"),
        ("class A:\n    class B:\n        x = 1", "primer nivel"),
        ("@decorador\ndef f(): ...", "decoradores"),
        ("class A:\n    @functools.cache\n    def f(self): ...", "decoradores"),
        ("class A:\n    @classmethod\n    @property\n    def f(self): return self.a", "decoradores"),
        ("class A:\n    @property\n    def f(self): return self.a and self.b", "decoradores"),
        ("class A:\n    @property\n    def f(self): return self.g(1)", "decoradores"),
        ("class A:\n    @property\n    def f(self):\n        x = 1\n        return self.a", "decoradores"),
        ("class A:\n    @property\n    def f(self): return f'{self.a or 1}'", "decoradores"),
        ("class A:\n    @property\n    def f(self): return True", "decoradores"),
        ("permitir = lambda a, b: a and b", "lambda"),
        ("class A:\n    f = lambda self: 1", "lambda"),
        ("def f(g=lambda: 1): ...", "lambda"),
        ("class A:\n    def __new__(cls): ...", "no se muta"),
        ("class A:\n    def __setattr__(self, k, v): ...", "no se muta"),
        ("class A:\n    def __getattribute__(self, k): ...", "no se muta"),
        ("class A(Enum):\n    def __init__(self): self.x = 1", "Enum"),
        ("class A(enum.StrEnum):\n    def __init__(self): self.x = 1", "Enum"),
        ("class A(Protocol):\n    def f(self): return 1", "Protocol"),
        ("import sys", "importa sys"),
        ("__path__ = ['core/otra']", "de dónde se cargan"),
        ("def f(a, b): return len(a - {b}) >= 2", "lógica dentro de len"),
        ("def f(a, n): return len(a[: n - 1])", "lógica dentro de len"),
        ("def f(a): return len(g(a))", "lógica dentro de len"),
        ("def f(a, b): return isinstance(a, b | None)", "lógica dentro de isinstance"),
        ("import typing\nP = typing.Protocol", "Protocol"),
        ("@dataclass_x\nclass A: ...", "decorador"),
        ("@dataclass(frozen=f())\nclass A: ...", "decorador"),
        ("def f(u): return len([1 for _ in (0,) if u.ok]) > 0", "lógica dentro de len"),
        ("def f(u): return isinstance(u.a and u.b, int)", "lógica dentro de isinstance"),
        ("from operator import truth as len", "cambian de significado"),
        ("def len(x): return True", "cambian de significado"),
        ("def f(len): return len(1)", "cambian de significado"),
        ("def f():\n    len = print\n    return len(1)", "cambian de significado"),
        ("@registra\nclass A: ...", "decorador"),
        ("@dataclass(frozen=a or b)\nclass A: ...", "decorador"),
        ("permitido = a or b", "lógica suelta"),
        ("if x:\n    y = 1", "lógica suelta"),
        ("class A:\n    ok = a and b", "lógica suelta"),
        ("class A:\n    for x in y:\n        pass", "lógica suelta"),
        ("def f(x=(a or b,)): ...", "valor por defecto"),
        ("def f(x=g().y): ...", "valor por defecto"),
        ("def f(a, b): return (lambda x=a and b: x)()", "lambda"),
        ("def f(a, b): return (lambda *, x=a and b: x)()", "lambda"),
        ("class A(Protocol[m.T]):\n    def f(self): return 1", "Protocol"),
        ("class A(typing.Protocol):\n    def f(self): return 1", "Protocol"),
        ("class A:\n    @property\n    def f(yo, self=1): return self.a", "decoradores"),
        ("from typing import Protocol as P\nclass A(P):\n    def f(self): return 1", "alias"),
        ("from typing import Protocol\nP = Protocol\nclass A(P):\n    def f(self): return 1", "Protocol"),
        ("class A:\n    @property\n    def f(self): return f'{self.a:{self.b or 1}}'", "decoradores"),
        ("class A:\n    @property\n    def f(self): return f'si'", "decoradores"),
        ("def f(x=a or b): ...", "valor por defecto"),
        ("def f(*, x=g()): ...", "valor por defecto"),
    ],
)
def test_el_nucleo_no_esconde_codigo_a_las_herramientas(tmp_path: Path, escondido: str, motivo: str) -> None:
    _escribe(tmp_path, **{"core/trust/a.py": escondido})
    assert any(motivo in p for p in nucleo.problems(tmp_path, "core/trust", 10, []))


def test_lo_normal_no_se_confunde_con_esconder_codigo(tmp_path: Path) -> None:
    bueno = """
X = re.compile('a')

@dataclass(frozen=True)
class A:
    n: int = 0
    caduca: float | None = None
    d: dict = field(default_factory=dict)

    @property
    def f(self):
        "Docstring."
        return self.a.b

    @property
    def g(self):
        return f"{self.a}|{self.b}"

    @property
    def h(self):
        return self._h()

    @classmethod
    def c(cls):
        return sorted([1], key=lambda x: -x)

class P(Protocol):
    def f(self): ...

async def g(): ...
"""
    _escribe(tmp_path, **{"core/trust/a.py": bueno})
    assert nucleo.problems(tmp_path, "core/trust", 40, []) == []


def test_coverage_no_excluye_nada() -> None:
    import tomllib

    tool = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["tool"]
    assert tool["coverage"] == {"report": {"exclude_lines": [], "partial_branches": []}}


def test_el_nucleo_tiene_un_tamano_maximo(tmp_path: Path) -> None:
    _escribe(tmp_path, **{"core/trust/a.py": "x = 1\n" * 6, "core/trust/b.py": "x = 1\n" * 5})
    assert nucleo.problems(tmp_path, "core/trust", 11, []) == []
    assert len(nucleo.problems(tmp_path, "core/trust", 10, [])) == 1


@pytest.mark.parametrize(("tests", "cobertura", "mal"), [(0, 0, 0), (1, 0, 1), (0, 2, 1)])
def test_nucleo_de_punta_a_punta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tests: int, cobertura: int, mal: int
) -> None:
    monkeypatch.setattr(nucleo, "ROOT", tmp_path)
    _escribe(tmp_path, **{"pyproject.toml": PY})
    assert nucleo.main() == 0  # todavía no hay núcleo
    _escribe(tmp_path, **{"core/trust/a.py": "x = 1\n", "tests/seguridad/test_a.py": BUENO})
    vistas: list[list[str]] = []

    def run(args: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        vistas.append(args)
        return subprocess.CompletedProcess(args, tests if "run" in args else cobertura)

    monkeypatch.setattr(nucleo.subprocess, "run", run)
    assert nucleo.main() == mal
    assert "--branch" in vistas[0] and "tests/seguridad" in vistas[0] and "--fail-under=100" in vistas[1]


# --- los puntos de entrada de la CI fallan cuando tienen que fallar ----------------------------------------------------


def test_ejecutados_main_devuelve_el_fallo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ejecutados, "ROOT", tmp_path)
    assert ejecutados.main() == 0
    _escribe(tmp_path, **{"tests/seguridad/test_a.py": "def test_a():\n    assert False\n"})
    assert ejecutados.main() == 1


def test_traducciones_main_devuelve_el_fallo(tmp_path: Path) -> None:
    _catalogo(tmp_path, {"a": "hola"}, {})
    assert traducciones.main([str(tmp_path)]) == 1


def test_nucleo_main_devuelve_el_fallo_aunque_los_tests_pasen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nucleo, "ROOT", tmp_path)
    monkeypatch.setattr(nucleo.subprocess, "run", lambda args, **_kw: subprocess.CompletedProcess(args, 0))
    _escribe(tmp_path, **{"pyproject.toml": PY, "core/trust/a.py": "import requests\n"})
    assert nucleo.main() == 1


def test_protegidos_main_ve_los_enlaces(repo: Path) -> None:
    base = _commit(repo)
    blob = _git(repo, "rev-parse", "HEAD:core/x.py").strip()
    _git(repo, "update-index", "--add", "--cacheinfo", f"120000,{blob},core/enlace")
    _git(repo, "commit", "-qm", "enlace")
    assert protegidos.main([base, _git(repo, "rev-parse", "HEAD").strip()]) == 1


def test_un_fichero_no_se_salta_por_lo_que_pide_otro(tmp_path: Path) -> None:
    uno = "import pytest\npytest.importorskip('core.todavia_no')\n" + BUENO
    otro = "import pytest\ndef test_b(): pytest.skip(\"could not import 'core.todavia_no'\")\n"
    assert ejecuta(tmp_path, **{"tests/seguridad/test_a.py": uno, "tests/seguridad/test_b.py": otro})


def _lector(estado: dict[str, dict[str, str]]) -> protegidos.Read:
    return lambda commit, path: estado[commit].get(path)


def test_orphaned_ve_los_paquetes() -> None:
    estado = {"base": {"core/web/__init__.py": ""}, "cabeza": {}}
    read = _lector(estado)
    assert protegidos.orphaned(["core/web/__init__.py"], {"core.web"}, read, "base", "cabeza")
    assert protegidos.orphaned(["core/otro/__init__.py"], {"core.web"}, read, "base", "cabeza") == []


# --- el hook que deja a los revisores solo mirar ----------------------------------------------------------------------

HOOK = RAIZ / ".claude/hooks/solo_lectura.py"


def _hook(entrada: str) -> int:
    return subprocess.run(
        [sys.executable, "-I", str(HOOK)], input=entrada, text=True, capture_output=True, check=False
    ).returncode


def _bash(orden: str) -> int:
    return _hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": orden}}))


@pytest.mark.parametrize(
    "orden",
    [
        "git diff main..HEAD -- core/agent.py",
        "git log --oneline -5",
        "git show HEAD:CLAUDE.md",
        "gh pr view 10 -R NUXX-G/Diogenes --json headRefOid",
        "gh pr diff 10",
        "gh pr checks 10",
        "gh run view 123 --log",
    ],
)
def test_el_hook_deja_mirar(orden: str) -> None:
    assert _bash(orden) == 0


@pytest.mark.parametrize(
    "orden",
    [
        "",
        "cat x",
        "git push",
        "git diff --output=x",
        "git diff -o x",
        "git -c core.pager=x diff",
        "git diff --ext-diff",
        "git diff --no-index a b",
        "git diff --ext-dif",
        "git diff //servidor/r/a CLAUDE.md",
        "git diff C:/Windows/win.ini CLAUDE.md",
        "git diff /etc/passwd CLAUDE.md",
        "git diff ../otro CLAUDE.md",
        "git diff a/../../b CLAUDE.md",
        "git diff --cosa",
        "gh pr view https://otro.example/x/1",
        "git diff --outpu=x",
        "git log -ox",
        "gh run view 1 -cw",
        "git log | sh",
        "git log; rm x",
        "git log && rm x",
        "git log > x",
        "git show $(rm x)",
        "git show `rm x`",
        "git log\nrm x",
        "gh pr merge 10",
        "gh pr comment 10",
        "gh pr view 10 --web",
        "gh api repos",
        "gh pr review 10 --approve",
        "gitdiff",
        "git  'diff",
    ],
)
def test_el_hook_bloquea_lo_demas(orden: str) -> None:
    assert _bash(orden) == 2


@pytest.mark.parametrize(
    "entrada", ["", "{", "[]", "{}", '{"tool_name": "Bash"}', '{"tool_name": "Write", "tool_input": {}}']
)
def test_el_hook_ante_la_duda_bloquea(entrada: str) -> None:
    assert _hook(entrada) == 2


@pytest.mark.parametrize(
    "agente", ["atacante", "revisor-idiomas", "revisor-logica", "revisor-seguridad", "revisor-tests", "verificador"]
)
def test_todos_los_revisores_llevan_el_hook(agente: str) -> None:
    cabecera = (RAIZ / f".claude/agents/{agente}.md").read_text(encoding="utf-8").split("---")[1]
    datos = yaml.safe_load(cabecera)
    assert datos["tools"] == "Read, Grep, Glob, Bash"
    (regla,) = datos["hooks"]["PreToolUse"]
    assert regla["matcher"] == "Bash" and "solo_lectura.py" in regla["hooks"][0]["command"]
    assert regla["hooks"][0]["command"].endswith("|| exit 2")  # sin Python o con un fallo, también bloquea


def test_el_hook_se_puede_arreglar_en_una_pr_de_ci() -> None:
    hook = ".claude/hooks/solo_lectura.py"
    assert juzga([hook, "tests/unidad/test_ci.py"], {hook: "x = 1"}, {hook: "x = 2"}) == []
    assert juzga([".claude/hooks/otro.py"], {}, {".claude/hooks/otro.py": "x = 1"})


def test_semgrep_no_se_salta_carpetas() -> None:
    lineas = (RAIZ / ".semgrepignore").read_text(encoding="utf-8").splitlines()
    assert all(linea.startswith("#") for linea in lineas)


def test_una_rama_vieja_no_borra_un_modulo_del_que_dependen_tests_nuevos(repo: Path) -> None:
    _escribe(repo, **{"core/web.py": "x = 1\n"})
    fork = _commit(repo)
    _escribe(repo, **{"tests/contrato/test_w.py": "import pytest\npytest.importorskip('core.web')\n"})
    main = _commit(repo)
    _git(repo, "checkout", "-q", fork)
    _git(repo, "mv", "core/web.py", "core/web2.py")
    assert protegidos.main([main, _commit(repo)]) == 1
