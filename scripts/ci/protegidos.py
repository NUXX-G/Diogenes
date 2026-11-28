"""Guardia de las PR: qué no puede cambiar una PR y qué no puede mezclar. Solo lee el diff como datos, no ejecuta nada.

Lo lanza `.github/workflows/guardia.yml` con `pull_request_target`, es decir, con el guion y el workflow de `main`: una PR
no puede aflojar al juez que la evalúa. Hay tres clases de PR y no se mezclan:

- de tests protegidos: `tests/seguridad/`, `tests/contrato/`, `tests/fuzz/` y la configuración de pytest;
- de CI: `.github/`, `scripts/ci/`, `.claude/agents/` y poco más;
- de implementación: todo lo demás.

Además, en ninguna PR puede bajar la exigencia de `pyproject.toml` (mutación, cobertura, núcleo, mypy, bandit), ni desaparecer un test
protegido, ni entrar una dependencia que no venga de PyPI.

    python -I protegidos.py <base> <cabeza>
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from typing import Any

PROTECTED = ("tests/seguridad/", "tests/contrato/", "tests/fuzz/")
# Configuración de pytest fuera de los directorios protegidos: puede apagarlos, así que cuenta como protegida.
PYTEST_FILES = re.compile(
    r"(^|/)(conftest\.py|\.?pytest\.(ini|toml)|tox\.ini|setup\.cfg|sitecustomize\.py|usercustomize\.py|[^/]+\.pth)$"
    r"|^tests/__init__\.py$|^(_?pytest|hypothesis)(/|\.py$)"
)
CI = re.compile(
    r"^(\.github/|scripts/ci/|\.claude/|\.semgrepignore$|\.gitattributes$|\.gitmodules$|\.?ruff\.toml$|\.?mypy\.ini$|\.bandit$|\.pre-commit-config)"
)
# Lo que una PR de CI puede llevar además de la CI.
CI_COMPANIONS = re.compile(r"^(tests/unidad/test_ci[^/]*\.py|CLAUDE\.md|pyproject\.toml|uv\.lock|\.gitignore)$")
# Nunca se versionan: resultados de mutación falsos, otra configuración de uv o un conftest que altere toda la sesión.
NEVER = re.compile(
    r"^(mutants/|\.hypothesis/|uv\.toml$)|(^|/)conftest\.py$|^tests/(seguridad|contrato|fuzz)/.*\.(ini|toml|cfg)$"
)
# Formas de terminar o apagar las pruebas desde el propio código: ningún fichero puede ganar ninguna.
TRIPWIRES = re.compile(
    r"os\s*\._exit|\b_exit\b|pragma:\s*no\s*(?:mutate|cover)|pytest_plugins|^[ \t\f]*#.*?coding[:=]\s*(?!utf-?8)",
    re.MULTILINE,
)
# Y en el núcleo tampoco supresiones de los analizadores.
CORE_TRIPWIRES = re.compile(r"nosec|nosemgrep|type:\s*ignore|noqa")
FORBIDDEN_NAMES = re.compile(r"^\s*(?:name\s*:\s*)?[\"']?guardia[\"']?\s*(?::|$)", re.IGNORECASE | re.MULTILINE)
# Secciones de pyproject que deciden qué se prueba: solo cambian en una PR de CI o de tests.
FROZEN = (("tool", "pytest"), ("tool", "mutmut"), ("tool", "coverage"), ("tool", "mypy"), ("tool", "bandit"))
Read = Callable[[str, str], str | None]  # (commit, ruta) → contenido, o None si no existe


def git(*args: str) -> str:
    done = subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    )
    return done.stdout


def show(commit: str, path: str) -> str | None:
    if path not in git("ls-tree", "-z", "--name-only", commit, "--", path).split("\0"):
        return None
    return git("cat-file", "blob", f"{commit}:{path}")


def changed(base: str, head: str, run: Callable[..., str] = git) -> list[str]:
    """Todas las rutas tocadas, incluidas las dos puntas de un renombrado."""
    out = run("diff", "--name-status", "--no-renames", "--no-ext-diff", "-z", f"{base}...{head}")
    parts = out.split("\0")
    return [parts[i + 1] for i in range(0, len(parts) - 1, 2)]


def kind(path: str) -> str:
    flat = path.casefold()
    if flat.startswith(PROTECTED) or PYTEST_FILES.search(flat):
        return "tests"
    return "ci" if CI.search(flat) else "implementación"


def mixture(paths: list[str]) -> str | None:
    kinds = {p: kind(p) for p in paths}
    if "ci" in kinds.values():
        kinds = {p: "ci" if CI_COMPANIONS.search(p) else k for p, k in kinds.items()}
    if len(set(kinds.values())) <= 1:
        return None
    lines = [f"  - {p} ({k})" for p, k in sorted(kinds.items(), key=lambda x: x[1])]
    return "La PR mezcla cosas que van en PR separadas (tests protegidos, CI, implementación):\n" + "\n".join(
        lines[:40]
    )


def _section(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    for key in path:
        data = data.get(key) or {}
    return data


def weaker(before: dict[str, Any], after: dict[str, Any], *, implementation: bool) -> list[str]:
    """Qué exigencias de pyproject baja la PR."""
    problems = []
    old, new = (_section(d, ("tool", "diogenes", "mutacion")) for d in (before, after))
    if old:
        for key in ("minimo", "cobertura"):
            if float(new.get(key, 0)) < float(old.get(key, 0)):
                problems.append(f"baja {key} de mutación: {old.get(key)} → {new.get(key)}")
        if missing := set(old.get("nucleo", [])) - set(new.get("nucleo", [])):
            problems.append(f"saca del núcleo: {sorted(missing)}")
        if "max_lineas" in old and int(new.get("max_lineas", 10**9)) > int(old["max_lineas"]):
            problems.append("sube el tamaño máximo del núcleo")
    old_skips, new_skips = (set(_section(d, ("tool", "bandit")).get("skips", [])) for d in (before, after))
    if old_skips and new_skips - old_skips:
        problems.append(f"bandit deja de mirar: {sorted(new_skips - old_skips)}")
    if implementation:
        problems += [
            f"una PR de implementación cambia [{'.'.join(path)}]"
            for path in FROZEN
            if _section(before, path) != _section(after, path) and _section(before, path)
        ]
    return problems


def tests_in(source: str | None) -> set[str]:
    """Los tests de un fichero: nombres de funciones y métodos `test_*`."""
    if source is None:
        return set()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set()
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    return {n.name for n in ast.walk(tree) if isinstance(n, functions) and n.name.startswith("test")}


def lost_tests(paths: list[str], read: Read, base: str, head: str) -> list[str]:
    """Un test protegido puede cambiar de fichero o reescribirse, pero no desaparecer."""
    touched = [p for p in paths if p.casefold().startswith(PROTECTED) and p.endswith(".py")]
    before: set[str] = set().union(*(tests_in(read(base, p)) for p in touched))
    after: set[str] = set().union(*(tests_in(read(head, p)) for p in touched))
    return [f"desaparece el test protegido {name}" for name in sorted(before - after)]


def tripped(paths: list[str], read: Read, base: str, head: str, core: list[str]) -> list[str]:
    problems = []
    for path in paths:
        if not path.endswith(".py") or path in ("scripts/ci/protegidos.py", "tests/unidad/test_ci.py"):
            continue
        before, after = read(base, path) or "", read(head, path) or ""
        patterns = [TRIPWIRES, *([CORE_TRIPWIRES] if path.startswith(tuple(f"{c}/" for c in core)) else [])]
        for pattern in patterns:
            if len(pattern.findall(after)) > len(pattern.findall(before)):
                found = pattern.findall(after)[-1]
                problems.append(f"{path} añade «{found}», que puede apagar pruebas o análisis")
    return problems


def dependencies(lock: str | None, project: dict[str, Any]) -> list[str]:
    """Todo sale de PyPI: ni índices propios ni fuentes a medida, ni en pyproject ni en el bloqueo."""
    uv = _section(project, ("tool", "uv"))
    problems = [f"pyproject usa [tool.uv] {k}" for k in ("sources", "index", "index-url", "extra-index-url") if k in uv]
    if lock is not None:
        try:
            packages = tomllib.loads(lock).get("package", [])
        except tomllib.TOMLDecodeError as exc:
            return [*problems, f"uv.lock no se puede leer: {exc}"]
        for package in packages:
            if package.get("source") not in ({"registry": "https://pypi.org/simple"}, {"virtual": "."}):
                problems.append(f"uv.lock: {package.get('name')} no viene de PyPI")
            for file in [package.get("sdist") or {}, *package.get("wheels", [])]:
                if file and not str(file.get("url", "")).startswith("https://files.pythonhosted.org/"):
                    problems.append(f"uv.lock: {package.get('name')} se descarga de otro sitio")
    return problems


def judge(paths: list[str], read: Read, base: str, head: str) -> list[str]:
    """Los problemas de la PR. Lista vacía: vale."""
    problems = [m] if (m := mixture(paths)) else []
    problems += [f"{p} no puede estar en el repo" for p in paths if NEVER.search(p) and read(head, p) is not None]
    problems += lost_tests(paths, read, base, head)
    core = ["core/trust"]
    if "pyproject.toml" in paths:
        before, after = read(base, "pyproject.toml"), read(head, "pyproject.toml")
        if after is None:
            return [*problems, "pyproject.toml desaparece"]
        try:
            old, new = tomllib.loads(before or ""), tomllib.loads(after)
        except tomllib.TOMLDecodeError as exc:
            return [*problems, f"pyproject.toml no se puede leer: {exc}"]
        implementation = not any(kind(p) in ("ci", "tests") for p in paths)
        problems += weaker(old, new, implementation=implementation)
        core = _section(old, ("tool", "diogenes", "mutacion")).get("nucleo", core)
        problems += dependencies(None, new)
        for path in _section(old, ("tool", "diogenes", "mutacion")).get("nucleo", []):
            if read(base, f"{path}/__init__.py") is not None and read(head, f"{path}/__init__.py") is None:
                problems.append(f"el núcleo {path} desaparece")
    problems += tripped(paths, read, base, head, core)
    if "uv.lock" in paths:
        problems += dependencies(read(head, "uv.lock"), {})
    for path in paths:
        if not path.startswith(".github/workflows/"):
            continue
        before, after = read(base, path), read(head, path)
        if before is not None and after is None:
            problems.append(f"{path} desaparece")
        name = path.rsplit("/", 1)[-1].split(".")[0]
        if name != "guardia" and FORBIDDEN_NAMES.search(after or ""):
            problems.append(f"{path} usa el nombre reservado «guardia»")
        if re.search(r":\s*write\b|write-all", after or ""):
            problems.append(f"{path} pide permisos de escritura")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not all(re.fullmatch(r"[0-9a-f]{40}", a) and set(a) != {"0"} for a in argv):
        print("Uso: protegidos.py <sha de la base> <sha de la cabeza>")
        return 2
    base, head = argv
    paths = changed(base, head)
    problems = judge(paths, show, git("merge-base", base, head).strip(), head)
    print("\n".join(problems) or f"Guardia: en orden ({len(paths)} ficheros).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
