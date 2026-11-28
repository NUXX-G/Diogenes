"""El núcleo de seguridad es pequeño, aislado y está cubierto entero.

Comprueba lo que exige `[tool.diogenes.mutacion]` en pyproject.toml: menos de `max_lineas` líneas, que solo importe la
biblioteca estándar, a sí mismo y las `dependencias` listadas, y `cobertura` % de líneas y ramas con sus propios tests.

    python scripts/ci/nucleo.py
"""

from __future__ import annotations

import ast
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
# Biblioteca estándar, pero sirve para cargar cualquier cosa sin que se vea en un import.
DYNAMIC = ("importlib", "builtins", "runpy", "pkgutil", "zipimport", "imp", "ctypes", "marshal", "pickle")
TESTS = ("tests/seguridad", "tests/contrato", "tests/unidad/trust")


def config(root: Path) -> dict[str, Any]:
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(data["tool"]["diogenes"]["mutacion"])


def imports(source: str) -> set[str]:
    """Los módulos que importa, enteros. Un import relativo o dinámico sale como «.» o con su nombre."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add("." if node.level else node.module or "")
        elif isinstance(node, ast.Name) and node.id in (
            "__import__",
            "__builtins__",
            "eval",
            "exec",
            "compile",
            "globals",
        ):
            found.add(node.id)
    return found


def problems(root: Path, core: str, max_lines: int, allowed: list[str]) -> list[str]:
    files = sorted((root / core).rglob("*.py"))
    total = sum(len(f.read_text(encoding="utf-8").splitlines()) for f in files)
    found = [f"{core} tiene {total} líneas; el máximo es {max_lines}"] if total > max_lines else []
    package = core.replace("/", ".")
    for file in files:
        for module in sorted(imports(file.read_text(encoding="utf-8"))):
            own = module == package or module.startswith(f"{package}.")
            standard = module.split(".")[0] in sys.stdlib_module_names and module.split(".")[0] not in DYNAMIC
            if not own and not standard and module.split(".")[0] not in allowed:
                found.append(f"{file.relative_to(root).as_posix()} importa {module}")
    return found


def main() -> int:
    settings = config(ROOT)
    cores = [c for c in settings["nucleo"] if (ROOT / c).exists()]
    if not cores:
        print("Aún no hay núcleo de confianza (llega con feat/confianza).")
        return 0
    found = [p for c in cores for p in problems(ROOT, c, settings["max_lineas"], settings["dependencias"])]
    print("\n".join(found) or "Núcleo: tamaño y dependencias en orden.")
    tests = [t for t in TESTS if any((ROOT / t).rglob("test_*.py"))]
    # -P: la raíz del repo no entra en sys.path antes que los paquetes de verdad
    cover = [sys.executable, "-P", "-m", "coverage"]
    rcfile = "--rcfile=pyproject.toml"
    ran = subprocess.run(
        [*cover, "run", rcfile, "--branch", f"--source={','.join(cores)}", "-m", "pytest", "-q", *tests],
        cwd=ROOT,
        check=False,
    )
    report = subprocess.run(
        [*cover, "report", rcfile, "--show-missing", "--skip-covered", f"--fail-under={settings['cobertura']}"],
        cwd=ROOT,
        check=False,
    )
    return 1 if found or ran.returncode or report.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
