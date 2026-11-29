"""El núcleo de seguridad es pequeño, aislado y está cubierto entero.

Comprueba lo que exige `[tool.diogenes.mutacion]` en pyproject.toml: `max_lineas` líneas como mucho, que solo importe la
biblioteca estándar, a sí mismo y las `dependencias` listadas, y `cobertura` % de líneas y ramas con sus propios tests.

    python scripts/ci/nucleo.py
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
# Biblioteca estándar, pero sirve para cargar cualquier cosa sin que se vea en un import.
DYNAMIC = frozenset(
    {
        "importlib",
        "builtins",
        "runpy",
        "pkgutil",
        "zipimport",
        "imp",
        "ctypes",
        "_pickle",
        "_ctypes",
        "_imp",
        "_frozen_importlib",
        "shelve",
        "marshal",
        "pickle",
        "sys",
        "code",
        "codeop",
        "pydoc",
        "inspect",
        "gc",
    }
)
# mutmut no muta las funciones decoradas (salvo con uno de estos dos, solo) ni estos métodos especiales.
DECORATORS: tuple[list[str], ...] = (["classmethod"], ["staticmethod"], [])
UNMUTATED = frozenset({"__new__", "__setattr__", "__getattribute__", "__getattr__", "_generate_next_value_"})
SPECIAL = frozenset({"typing", "typing_extensions", "enum", "abc"})
BUILTINS = frozenset({"len", "isinstance"})
LOGIC = (
    ast.BoolOp,
    ast.BinOp,
    ast.Compare,
    ast.IfExp,
    ast.Lambda,
    ast.NamedExpr,
    ast.Not,
    ast.comprehension,
    ast.Await,
)
SIMPLE = (ast.Constant, ast.Name, ast.Attribute, ast.Tuple, ast.expr_context)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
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


def is_plain(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Una propiedad sin lógica: solo devuelve un atributo, una llamada a un método propio sin argumentos o una f-string
    de atributos. Lo que decide algo va en un método, donde mutmut lo ve."""
    body = [n for n in node.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    if ast.unparse(node.args) != "self" or len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    value = body[0].value
    if isinstance(value, ast.Call) and not value.args and not value.keywords:
        value = value.func
    pieces: list[ast.expr | None] = [value]
    if isinstance(value, ast.JoinedStr):
        holes = [v for v in value.values if isinstance(v, ast.FormattedValue)]
        pieces = [None if v.format_spec is not None else v.value for v in holes] or [None]
    return all(piece is not None and re.fullmatch(r"self(\.\w+)+", ast.unparse(piece)) for piece in pieces)


def hidden(source: str) -> list[str]:
    """Código que coverage o mutmut no miran: lo que excluyen por defecto, funciones dentro de otra cosa o decoradas,
    lambdas sueltas y métodos especiales."""
    tree = ast.parse(source)
    found = [word for word in ("TYPE_CHECKING", "pragma") if word.casefold() in source.casefold()]
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    bodies = [tree.body, *(c.body for c in classes)]
    direct = [n for body in bodies for n in body if isinstance(n, FUNCTIONS)]
    inside = {id(x) for f in direct for statement in f.body for x in ast.walk(statement)}
    as_base = {id(b) for c in classes for base in c.bases for b in (base, getattr(base, "value", None))}
    for node in ast.walk(tree):
        if isinstance(node, ast.Lambda) and (node.args.defaults or node.args.kw_defaults):
            found.append("lambda con valores por defecto")
        if isinstance(node, ast.Lambda) and id(node) not in inside:
            found.append("lambda fuera de una función")
        if isinstance(node, ast.ClassDef) and node not in classes:
            found.append(f"{node.name} no está en el primer nivel")
        if isinstance(node, ast.ImportFrom) and node.module in SPECIAL and any(x.asname for x in node.names):
            found.append(f"alias en un import de {node.module}")
        used = getattr(node, "id", getattr(node, "attr", None))
        if isinstance(node, (ast.Name, ast.Attribute)) and used == "Protocol" and id(node) not in as_base:
            found.append("Protocol fuera de las bases de una clase")
        if not isinstance(node, FUNCTIONS):
            continue
        defaults = [d for d in [*node.args.defaults, *node.args.kw_defaults] if d is not None]
        if not all(isinstance(x, SIMPLE) for d in defaults for x in ast.walk(d)):
            found.append(f"{node.name} tiene lógica en un valor por defecto")
        names = [ast.unparse(d) for d in node.decorator_list]
        if node not in direct:
            found.append(f"{node.name} no está en el primer nivel")
        if node.name in UNMUTATED:
            found.append(f"{node.name} no se muta")
        if names not in DECORATORS and not (names == ["property"] and is_plain(node)):
            found.append(f"{node.name} lleva decoradores: {names}")
    found += unmutated_places(tree, classes)
    for holder in classes:
        bases = {ast.unparse(b).split("[")[0].split(".")[-1] for b in holder.bases}
        methods = [n for n in holder.body if isinstance(n, FUNCTIONS)]
        if "Protocol" in bases and any(ast.unparse(s) != "..." for m in methods for s in m.body):
            found.append(f"{holder.name} es un Protocol con código")
        if any(b.endswith(("Enum", "Flag")) for b in bases) and any(m.name == "__init__" for m in methods):
            found.append(f"{holder.name} es un Enum con __init__")
    return found


def is_simple(call: ast.Call) -> bool:
    """Solo nombres, atributos, constantes y tuplas como argumentos: lista blanca, porque dentro no se muta nada."""
    return not call.keywords and all(isinstance(x, SIMPLE) for arg in call.args for x in ast.walk(arg))


def has_logic(node: ast.AST) -> bool:
    return any(isinstance(x, LOGIC) for x in ast.walk(node))


def unmutated_places(tree: ast.Module, classes: list[ast.ClassDef]) -> list[str]:
    """Lo demás que mutmut 3.9 se salta: argumentos de `len` e `isinstance`, decoradores de clase y lo que está suelto en
    el módulo o en el cuerpo de una clase."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node.func) in BUILTINS and not is_simple(node):
            found.append(f"lógica dentro de {ast.unparse(node.func)}()")
        names = [getattr(node, k, None) for k in ("name", "asname", "arg", "attr")] if hasattr(node, "lineno") else []
        stored = isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in BUILTINS
        if stored or BUILTINS & {n for n in names if isinstance(n, str)}:
            found.append("len o isinstance cambian de significado")
    for holder in classes:
        for decorator in holder.decorator_list:
            if not re.fullmatch(r"dataclass(\((\w+=(True|False)(, )?)*\))?", ast.unparse(decorator)):
                found.append(f"{holder.name} lleva el decorador {ast.unparse(decorator)}")
    for statement in [s for body in (tree.body, *(c.body for c in classes)) for s in body]:
        if isinstance(statement, (*FUNCTIONS, ast.ClassDef, ast.Import, ast.ImportFrom)):
            continue
        simple = isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Pass))
        value = getattr(statement, "value", None)
        if "__path__" in ast.unparse(statement):
            found.append("cambia de dónde se cargan los módulos")
        if not simple or (value is not None and has_logic(value)):
            found.append(f"lógica suelta en la línea {statement.lineno}")
    return found


def problems(root: Path, core: str, max_lines: int, allowed: list[str]) -> list[str]:
    files = sorted((root / core).rglob("*.py"))
    total = sum(len(f.read_text(encoding="utf-8").splitlines()) for f in files)
    found = [f"{core} tiene {total} líneas; el máximo es {max_lines}"] if total > max_lines else []
    package = core.replace("/", ".")
    for file in files:
        where = file.relative_to(root).as_posix()
        found += [f"{where}: {what}" for what in hidden(file.read_text(encoding="utf-8"))]
        for module in sorted(imports(file.read_text(encoding="utf-8"))):
            own = module == package or module.startswith(f"{package}.")
            standard = module.split(".")[0] in sys.stdlib_module_names and module.split(".")[0] not in DYNAMIC
            if not own and not standard and module.split(".")[0] not in allowed:
                found.append(f"{where} importa {module}")
    return found


def main() -> int:
    settings = config(ROOT)
    if wrong := [c for c in settings["nucleo"] if (ROOT / f"{c}.py").exists()]:
        print(f"{wrong[0]}.py suplantaría al núcleo")
        return 1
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
