"""Guardia de las PR: qué no puede cambiar una PR y qué no puede mezclar. Solo lee el diff como datos, no ejecuta nada.

Lo lanza `.github/workflows/guardia.yml` con `pull_request_target`, es decir, con el guion y el workflow de `main`: una PR
no puede aflojar al juez que la evalúa. Hay tres clases de PR y no se mezclan:

- de tests protegidos: `tests/seguridad/`, `tests/contrato/`, `tests/fuzz/` y la configuración de pytest;
- de CI: `.github/`, `scripts/ci/`, `.claude/agents/` y poco más;
- de implementación: todo lo demás.

Además, en ninguna PR puede bajar la exigencia de `pyproject.toml` (mutación, cobertura, núcleo, excepciones de bandit), ni desaparecer un test
protegido, ni entrar una dependencia que no venga de PyPI.

    python -I protegidos.py <base> <cabeza>
"""

from __future__ import annotations

import ast
import math
import re
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Callable
from typing import Any

PROTECTED = ("tests/seguridad/", "tests/contrato/", "tests/fuzz/")
# Configuración de pytest fuera de los directorios protegidos: puede apagarlos, así que cuenta como protegida.
PYTEST_FILES = re.compile(
    r"(^|/)(conftest\.py|\.?pytest\.(ini|toml)|tox\.ini|setup\.cfg|sitecustomize\.py|usercustomize\.py|[^/]+\.pth)$"
    r"|^tests/__init__\.py$|^(_?pytest|hypothesis)(/|\.py$)"
)
CI = re.compile(
    # Cualquier fichero oculto (.coveragerc, .bandit, .semgrepignore…) puede configurar una herramienta de la CI.
    r"^scripts/ci/|(^|/)\.(?!env\.example$|gitignore$|python-version$)"
    r"|(^|/)(ruff\.toml|mypy\.ini|clippy\.toml|coverage\.toml)$"
)
# Lo que una PR de CI puede llevar además de la CI.
CI_COMPANIONS = re.compile(r"^(tests/unidad/test_ci[^/]*\.py|CLAUDE\.md|pyproject\.toml|uv\.lock|\.gitignore)$")
# Nunca se versionan: resultados de mutación falsos, otra configuración de uv o un conftest que altere toda la sesión.
NEVER = re.compile(
    r"^(mutants/|\.hypothesis/|uv\.toml$)|(^|/)(conftest\.py|__pycache__/.*|[^/]+\.(egg-info|dist-info)/.*|pyproject\.toml/.*)$|^.+/pyproject\.toml$"
    r"|^tests/(seguridad|contrato|fuzz)/.*\.(ini|toml|cfg)$|\.(pyc|pyo|pyi|pyw|so|pyd|dll|dylib|pth)$"
)
# El código Python vive en estas carpetas: un `hmac.py` o un `pyotp/` en la raíz suplantaría al de verdad.
HOMES = ("core/", "hands/", "scripts/", "tests/", "modelos/", "android/", "docker/")
# Formas de terminar o apagar las pruebas desde el propio código: ningún fichero puede ganar ninguna.
TRIPWIRES = re.compile(
    r"os\s*\._exit|\b_exit\b|pragma[^\n]*?no\s*(?:mutate|cover|branch)|"
    r"pytest_plugins|__test__|\bdel\s+test|^[ \t\f]*#.*?coding[:=]\s*(?!utf-?8)",
    re.MULTILINE | re.IGNORECASE,
)
# Y en el núcleo tampoco supresiones de los analizadores.
# El producto no sabe nada de las herramientas de prueba, y nadie redirige de dónde se cargan los módulos.
PRODUCT_TRIPWIRES = re.compile(
    r"\b_?pytest\b|\bunittest\b|\bhypothesis\b|\bmutmut\b|\bcoverage\b|__path__|meta_path|path_hooks"
)
CORE_TRIPWIRES = re.compile(r"nosec|nosem|type:\s*ignore|noqa|mypy:|no_type_check|ruff:|fmt:\s*off", re.IGNORECASE)
# Los únicos workflows y, en ci.yml, los únicos trabajos. Se exige la forma de bloque más simple de YAML, sin alias,
# escapes ni mapas en línea: así un trabajo no puede hacerse pasar por la guardia.
WORKFLOWS = (".github/workflows/ci.yml", ".github/workflows/guardia.yml")
# Lo que puede llevar un trabajo. Sin `name`: su nombre es su clave. Todo lo demás va con seis espacios o más.
JOB_KEYS = frozenset({"runs-on", "timeout-minutes", "strategy", "env", "steps", "needs", "if"})
JOBS = frozenset({"python", "analisis", "mutacion", "fuzzing", "rust", "android", "ci"})
# Secciones de pyproject que deciden qué se prueba: solo cambian en una PR de CI o de tests.
FROZEN = (
    ("dependency-groups",),
    ("project", "dependencies"),
    ("project", "optional-dependencies"),
    ("project", "entry-points"),
    ("tool", "pytest"),
    ("tool", "mutmut"),
    ("tool", "coverage"),
    ("tool", "mypy"),
    ("tool", "bandit"),
    ("tool", "ruff"),
)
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
            value = float(new.get(key, 0))
            if not (math.isfinite(value) and 0 <= value <= 100 and value >= float(old.get(key, 0))):
                problems.append(f"baja {key} de mutación: {old.get(key)} → {new.get(key)}")
        if missing := set(old.get("nucleo", [])) - set(new.get("nucleo", [])):
            problems.append(f"saca del núcleo: {sorted(missing)}")
        if set(new.get("dependencias", [])) - set(old.get("dependencias", [])):
            problems.append("añade dependencias al núcleo")
        if "max_lineas" in old and int(new.get("max_lineas", 10**9)) > int(old["max_lineas"]):
            problems.append("sube el tamaño máximo del núcleo")
    for key in ("skips", "exclude_dirs", "exclude"):
        old_list, new_list = (set(_section(d, ("tool", "bandit")).get(key, [])) for d in (before, after))
        if new_list - old_list:
            problems.append(f"bandit deja de mirar: {sorted(new_list - old_list)}")
    if implementation:
        problems += [
            f"una PR de implementación cambia [{'.'.join(path)}]"
            for path in FROZEN
            if _section(before, path) != _section(after, path)
        ]
    return problems


def tests_in(path: str, source: str | None) -> Counter[str]:
    """Los tests que pytest recoge de un fichero: `test_*.py`, funciones `test_*` sueltas o dentro de clases `Test*`."""
    if source is None or not re.match(r"(test_.*|.*_test)\.py$", path.rsplit("/", 1)[-1]):
        return Counter()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return Counter()
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    found: set[str] = set()  # dos tests con el mismo nombre en el mismo sitio son uno: gana el último
    for node in tree.body:
        collected = isinstance(node, ast.ClassDef) and (node.name.startswith("Test") or node.bases)
        inside = node.body if isinstance(node, ast.ClassDef) and collected else [node]
        prefix = f"{node.name}." if isinstance(node, ast.ClassDef) else ""
        found.update({prefix + n.name for n in inside if isinstance(n, functions) and n.name.startswith("test")})
    return Counter(found)


def lost_tests(paths: list[str], read: Read, base: str, head: str) -> list[str]:
    """Un test protegido puede cambiar de fichero o reescribirse, pero no desaparecer."""
    touched = [p for p in paths if p.casefold().startswith(PROTECTED)]
    before: Counter[str] = sum((tests_in(p, read(base, p)) for p in touched), Counter())
    after: Counter[str] = sum((tests_in(p, read(head, p)) for p in touched), Counter())
    return [f"desaparece el test protegido {name}" for name in sorted(before - after)]


def tripped(paths: list[str], read: Read, base: str, head: str, core: list[str]) -> list[str]:
    problems = []
    for path in paths:
        if not path.endswith(".py"):
            continue
        # Estos dos hablan de las trampas por su oficio, pero solo se libran en una PR de CI.
        if path in ("scripts/ci/protegidos.py", "tests/unidad/test_ci.py") and any(kind(p) == "ci" for p in paths):
            continue
        before, after = read(base, path) or "", read(head, path) or ""
        product = [PRODUCT_TRIPWIRES] if path.startswith(("core/", "hands/")) else []
        patterns = [TRIPWIRES, *product, *([CORE_TRIPWIRES] if path.startswith(tuple(f"{c}/" for c in core)) else [])]
        for pattern in patterns:
            if len(pattern.findall(after)) > len(pattern.findall(before)):
                found = pattern.findall(after)[-1]
                problems.append(f"{path} añade «{found}», que puede apagar pruebas o análisis")
    return problems


def dependencies(lock: str | None, project: dict[str, Any]) -> list[str]:
    """Todo sale de PyPI: ni índices propios ni fuentes a medida, ni en pyproject ni en el bloqueo."""
    uv = _section(project, ("tool", "uv"))
    problems = [f"pyproject usa [tool.uv] {k}" for k in uv if k != "package"]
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


def core_of(project: str | None) -> list[str]:
    """El núcleo según la base (lo que diga la PR no cuenta)."""
    try:
        listed = _section(tomllib.loads(project or ""), ("tool", "diogenes", "mutacion")).get("nucleo", [])
    except tomllib.TOMLDecodeError:
        listed = []
    return list(listed) or ["core/trust"]


def odd_modes(paths: list[str], listing: str) -> list[str]:
    """Enlaces simbólicos y submódulos: lo que se revisa no sería lo que se ejecuta."""
    modes = {line.split("\t", 1)[1]: line.split(" ", 1)[0] for line in listing.split("\0") if "\t" in line}
    found = [f"{p} es un enlace o un submódulo" for p in paths if modes.get(p) in ("120000", "160000")]
    same = Counter(p.casefold() for p in modes)
    return found + [f"{p} choca con otro que solo cambia en mayúsculas" for p in paths if same[p.casefold()] > 1]


def orphaned(paths: list[str], modules: set[str], read: Read, base: str, head: str) -> list[str]:
    """Un módulo del que dependen los tests protegidos no desaparece: se saltarían como si aún no existiera."""
    found = []
    for module in sorted(modules):
        path = module.replace(".", "/")
        for file in (f"{path}.py", f"{path}/__init__.py"):
            if file in paths and read(base, file) is not None and read(head, file) is None:
                found.append(f"desaparece {file}, que usan los tests protegidos")
    return found


def modules_of(commit: str) -> set[str]:
    """Los módulos que los tests protegidos de ese commit piden con `importorskip`."""
    pattern = r"importorskip\(\s*[\"']([\w.]+)"
    names = [n for d in PROTECTED for n in git("ls-tree", "-r", "-z", "--name-only", commit, "--", d).split("\0") if n]
    return {m for n in names if n.endswith(".py") for m in re.findall(pattern, show(commit, n) or "")}


def workflow_problems(path: str, before: str | None, text: str | None) -> list[str]:
    """`guardia.yml` y la cabecera de `ci.yml` (cuándo corre, permisos, entorno) no cambian por PR: para eso el dueño
    tiene que levantar la protección a mano. De los trabajos se exige una forma fija."""
    if path not in WORKFLOWS:
        return [] if text is None else [f"{path}: solo se admiten {', '.join(WORKFLOWS)}"]
    if text is None:
        return [f"{path} desaparece"]
    if path == WORKFLOWS[1] and before is not None and before != text:
        return [f"{path} no se cambia por PR"]
    lines = text.splitlines()
    if lines.count("jobs:") != 1 or any(re.match(r"[^\s#]", line) for line in lines[lines.index("jobs:") + 1 :]):
        return [f"{path} no tiene la forma esperada"]
    start = lines.index("jobs:")
    if before is not None and before.splitlines()[: start + 1] != lines[: start + 1]:
        return [f"la cabecera de {path} no se cambia por PR"]
    expected = JOBS if path == WORKFLOWS[0] else frozenset({"guardia"})
    found = []
    inside = False  # ¿cuelga de una clave admitida del trabajo?
    for line in lines[start + 1 :]:
        body = line.lstrip(" ")
        depth = len(line) - len(body)
        if not body or body.startswith("#"):
            continue
        job = depth == 2 and body in {f"{name}:" for name in expected}
        key = depth == 4 and body.split(":", 1)[0] in JOB_KEYS and "&" not in body and "*" not in body
        if not (job or key or (depth >= 6 and inside and "\t" not in line)):
            found.append(f"{path}: línea de trabajo no admitida: {body[:40]}")
        inside = key or (inside and not job)
    return found


def judge(paths: list[str], read: Read, base: str, head: str) -> list[str]:
    """Los problemas de la PR. Lista vacía: vale."""
    problems = [m] if (m := mixture(paths)) else []
    problems += [
        f"{p} no puede estar en el repo" for p in paths if NEVER.search(p.casefold()) and read(head, p) is not None
    ]
    problems += [
        f"{p}: el código Python va en {', '.join(HOMES)}"
        for p in paths
        if p.endswith(".py") and not p.startswith(HOMES) and read(head, p) is not None
    ]
    problems += lost_tests(paths, read, base, head)
    core = core_of(read(base, "pyproject.toml"))
    inside = [p for p in paths if p.startswith(tuple(f"{c}/" for c in core)) and p.endswith(".py")]
    problems += [f"desaparece del núcleo {p}" for p in inside if read(base, p) is not None and read(head, p) is None]
    if "pyproject.toml" in paths:
        before, after = read(base, "pyproject.toml"), read(head, "pyproject.toml")
        if after is None:
            return [*problems, "pyproject.toml desaparece"]
        try:
            old, new = tomllib.loads(before or ""), tomllib.loads(after)
        except tomllib.TOMLDecodeError as exc:
            return [*problems, f"pyproject.toml no se puede leer: {exc}"]
            # Una PR que solo lleva acompañantes de CI (pyproject, uv.lock…) es de dependencias y se mira aparte.
        alone = all(CI_COMPANIONS.search(p) for p in paths)
        implementation = not alone and not any(kind(p) in ("ci", "tests") for p in paths)
        problems += weaker(old, new, implementation=implementation)
        problems += dependencies(None, new)
    problems += tripped(paths, read, base, head, core)
    if "uv.lock" in paths:
        problems += dependencies(read(head, "uv.lock"), {})
    for path in paths:
        if path.startswith(".github/"):
            problems += workflow_problems(path, read(base, path), read(head, path))
    problems += [f"{c}.py suplantaría al núcleo" for c in core if read(head, f"{c}.py") is not None]
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not all(re.fullmatch(r"[0-9a-f]{40}", a) and set(a) != {"0"} for a in argv):
        print("Uso: protegidos.py <sha de la base> <sha de la cabeza>")
        return 2
    base, head = argv
    paths = changed(base, head)
    fork = git("merge-base", base, head).strip()
    problems = judge(paths, show, fork, head)
    problems += orphaned(paths, modules_of(fork), show, fork, head)
    problems += odd_modes(paths, git("ls-tree", "-r", "-z", head))
    print("\n".join(problems) or f"Guardia: en orden ({len(paths)} ficheros).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
