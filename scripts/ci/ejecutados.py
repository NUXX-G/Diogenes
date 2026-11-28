"""Comprueba que los tests protegidos se ejecutan de verdad: se recogen, pasan y no se salta ninguno.

Los lanza con una configuración propia (sin los `conftest.py` de fuera de sus directorios ni las opciones del repo) y mira
el resultado test a test. El único salto permitido es `importorskip` de un módulo que todavía no existe en el repo.

    python scripts/ci/ejecutados.py
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from defusedxml import ElementTree as ET  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[2]
DIRS = ("tests/seguridad", "tests/contrato", "tests/fuzz")
MISSING = re.compile(r"could not import '([\w.]+)'")
CONFIG = "[pytest]\nasyncio_mode = auto\nasyncio_default_fixture_loop_scope = function\npythonpath = '{root}'\n"


def test_files(root: Path) -> list[Path]:
    return sorted(
        f for d in DIRS for f in (root / d).rglob("*.py") if f.name.startswith("test_") or f.name.endswith("_test.py")
    )


def declared(file: Path) -> set[str]:
    """Los módulos que ese fichero de test pide con `importorskip("...")`: los únicos por los que se puede saltar."""
    calls = [n for n in ast.walk(ast.parse(file.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)]
    names = [c.args[0] for c in calls if c.args and ast.unparse(c.func) == "pytest.importorskip"]
    return {n.value for n in names if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def exists(module: str, root: Path) -> bool:
    path = root.joinpath(*module.split("."))
    return path.with_suffix(".py").is_file() or path.is_dir()


def problems(report: Any, files: list[Path], root: Path) -> list[str]:
    found: list[str] = []
    allowed = {".".join(f.relative_to(root).with_suffix("").parts): declared(f) for f in files}
    seen: set[str] = set()
    for case in report.iter("testcase"):
        name = f"{case.get('classname')}::{case.get('name')}"
        seen |= {str(case.get("classname")), str(case.get("name"))}
        if case.find("failure") is not None or case.find("error") is not None:
            found.append(f"falla: {name}")
        if (skip := case.find("skipped")) is not None:
            module = MISSING.search(f"{skip.get('message')} {skip.text}")
            ours = module is not None and module.group(1).startswith(("core.", "hands."))
            places = (str(case.get("classname")), str(case.get("name")))
            asked = any(module and module.group(1) in names for f, names in allowed.items() if f in places)
            if module is None or not ours or not asked or exists(module.group(1), root):
                found.append(f"se salta: {name} ({skip.get('message')})")
    for file in files:
        dotted = ".".join(file.relative_to(root).with_suffix("").parts)
        if not any(s == dotted or s.startswith(dotted + ".") for s in seen):
            found.append(f"no se ha ejecutado nada de {file.relative_to(root)}")
    return found


def run(root: Path) -> list[str]:
    files = test_files(root)
    if not files:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        config, report = Path(tmp) / "pytest.ini", Path(tmp) / "informe.xml"
        config.write_text(CONFIG.format(root=root.as_posix()), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"  # un plugin instalado podría falsear el resultado
        done = subprocess.run(
            [
                *(sys.executable, "-P", "-m", "pytest", "-q", "-c", str(config), f"--rootdir={root.as_posix()}"),
                *("--noconftest", "-p", "no:cacheprovider", "-p", "pytest_asyncio.plugin", "--strict-markers"),
                *("-o", "xfail_strict=true", "--runxfail", f"--junitxml={report}", *map(str, files)),
            ],
            cwd=root,
            env=env,
            check=False,
        )
        if not report.is_file():
            return [f"pytest no ha dejado informe (código {done.returncode})"]
        found = problems(ET.parse(report).getroot(), files, root)
        # 0: todo pasa; 5: no hay tests (todo se saltó al importar, y ya se ha mirado por qué)
        return found or ([] if done.returncode in (0, 5) else [f"pytest acabó con código {done.returncode}"])


def main() -> int:
    found = run(ROOT)
    print(
        "\n".join(found)
        or f"Tests protegidos: {len(test_files(ROOT))} ficheros en orden (solo se saltan los de módulos por hacer)."
    )
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
