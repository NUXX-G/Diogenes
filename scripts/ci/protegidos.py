"""Tests protegidos: tests/seguridad/ y tests/contrato/ solo cambian en PR propias del escritor de tests.

Una PR es de tests (y entonces no puede traer nada más) o de implementación (y entonces no puede tocarlos). Las pruebas
de apoyo (`tests/conftest.py`, la configuración de pytest o de mutación) cambian lo que esos tests significan: una PR de
implementación que las toca tampoco puede apagar los protegidos (saltarlos, filtrarlos o vaciarlos).

    python scripts/ci/protegidos.py <base> <cabeza>
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable

PROTECTED = ("tests/seguridad/", "tests/contrato/")
# Formas de apagar tests desde fuera de los directorios protegidos.
SILENCERS = re.compile(
    r"collect_ignore|collect_ignore_glob|pytest_ignore_collect|pytest_collection_modifyitems|pytest_runtest_setup|"
    r"pytest_runtest_protocol|pytest_pyfunc_call|pytest_generate_tests|--ignore|--deselect|"
    r"(?:--noconftest)|(?:-k\s+[\"'])|norecursedirs|testpaths|python_files|python_functions|python_classes"
)
SUPPORT = re.compile(r"(^|/)(conftest\.py|pytest\.ini|tox\.ini|setup\.cfg|pyproject\.toml)$")


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", check=True)
    return done.stdout


def changed(base: str, head: str, run: Callable[..., str] = git) -> list[str]:
    """Todas las rutas tocadas, incluidas las dos puntas de un renombrado."""
    out = run("diff", "--name-status", "--no-renames", "-z", f"{base}...{head}")
    parts = out.split("\0")
    return [parts[i + 1] for i in range(0, len(parts) - 1, 2)]


def is_protected(path: str) -> bool:
    return path.casefold().startswith(PROTECTED)


def judge(paths: list[str], diff_of: Callable[[str], str]) -> list[str]:
    """Los problemas de la PR. Lista vacía: vale."""
    protected = [p for p in paths if is_protected(p)]
    others = [p for p in paths if not is_protected(p)]
    problems = []
    if protected and others:
        problems.append(
            "La PR mezcla tests protegidos con otras cosas. Los tests de seguridad y de contrato van en su propia PR:\n"
            + "\n".join(f"  - {p}" for p in protected[:10])
            + "\ny fuera de ellos toca:\n"
            + "\n".join(f"  - {p}" for p in others[:10])
        )
    if not protected:
        for path in others:
            if not SUPPORT.search(path):
                continue
            added = [line for line in diff_of(path).splitlines() if line.startswith("+") and not line.startswith("+++")]
            if bad := [line for line in added if SILENCERS.search(line)]:
                problems.append(f"{path} puede apagar tests protegidos: {bad[0][:120]}")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[0] or set(argv[0]) == {"0"}:
        print("No hay base con la que comparar.")
        return 0 if len(argv) == 2 else 2
    base, head = argv
    problems = judge(changed(base, head), lambda path: git("diff", f"{base}...{head}", "--", path))
    print("\n".join(problems) or "Tests protegidos: en orden.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
