"""Control de traducciones: lo que pasa por los catálogos existe en español y en inglés.

Comprueba los catálogos (`core/i18n/es.json` y `en.json`), los recursos de la app Android y la pareja de documentos.
Falla si falta una cadena, sobra, está vacía, tiene otros huecos, o si el código usa una clave que no existe.

    python scripts/ci/traducciones.py [raíz]
"""

from __future__ import annotations

import ast
import json
import re
import string
import sys
from pathlib import Path
from typing import Any

LANGS = ("es", "en")
CATALOGS = "core/i18n/{lang}.json"
ANDROID = {"es": "android/app/src/main/res/values/strings.xml", "en": "android/app/src/main/res/values-en/strings.xml"}
# Documentos que van por parejas. La inglesa solo se exige si existe la española.
DOCS = (
    ("README.md", "README.en.md"),
    ("SECURITY.md", "SECURITY.en.md"),
    ("docs/guia.md", "docs/guide.en.md"),
    ("docs/modelo-de-amenazas.md", "docs/threat-model.en.md"),
    ("personalidad.md", "personality.en.md"),
)
TRANSLATORS = frozenset({"t", "tr"})  # t("clave", ...) y tr(idioma, "clave", ...)
PLURALS = frozenset({"one", "other"})


def holes(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def forms(value: Any) -> dict[str, str] | None:
    """Una cadena o un plural {"one": ..., "other": ...}. None si no es ninguna de las dos cosas."""
    if isinstance(value, str):
        return {"other": value}
    if isinstance(value, dict) and set(value) == PLURALS and all(isinstance(v, str) for v in value.values()):
        return value
    return None


def compare(es: dict[str, Any], en: dict[str, Any]) -> list[str]:
    problems = [f"falta en inglés: {k}" for k in sorted(es.keys() - en.keys())]
    problems += [f"falta en español: {k}" for k in sorted(en.keys() - es.keys())]
    for key in sorted(es.keys() & en.keys()):
        a, b = forms(es[key]), forms(en[key])
        if a is None or b is None:
            problems.append(f"{key}: ni cadena ni plural {{one, other}}")
            continue
        if any(not v.strip() for v in (*a.values(), *b.values())):
            problems.append(f"{key}: vacía")
        try:
            if a.keys() != b.keys():
                problems.append(f"{key}: plural en un idioma y cadena en el otro")
            elif any(holes(a[form]) != holes(b[form]) for form in a):
                problems.append(f"{key}: los huecos no son los mismos")
        except ValueError as exc:
            problems.append(f"{key}: huecos mal escritos ({exc})")
    return problems


def used_keys(source: str) -> set[str]:
    """Las claves literales que pide el código: t("x.y") y tr(lang, "x.y")."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        if name not in TRANSLATORS:
            continue
        arg = node.args[1 if name == "tr" else 0] if len(node.args) > (name == "tr") else None
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            found.add(arg.value)
    return found


def check(root: Path) -> list[str]:
    problems: list[str] = []
    catalogs = {lang: root / CATALOGS.format(lang=lang) for lang in LANGS}
    if any(p.exists() for p in catalogs.values()):
        if missing := [str(p.relative_to(root)) for p in catalogs.values() if not p.exists()]:
            return [f"falta el catálogo {m}" for m in missing]
        data = {lang: json.loads(p.read_text(encoding="utf-8")) for lang, p in catalogs.items()}
        problems += compare(data["es"], data["en"])
        known = data["es"].keys() & data["en"].keys()
        for file in sorted((root / "core").rglob("*.py")) + sorted((root / "hands").rglob("*.py")):
            for key in sorted(used_keys(file.read_text(encoding="utf-8")) - known):
                problems.append(f"{file.relative_to(root)}: usa la clave inexistente {key}")
    android = {lang: root / p for lang, p in ANDROID.items()}
    if any(p.exists() for p in android.values()):
        names = {
            lang: set(re.findall(r'<(?:string|plurals)\s[^>]*?name="([^"]+)"', p.read_text(encoding="utf-8")))
            if p.exists()
            else set()
            for lang, p in android.items()
        }
        problems += [f"Android, falta en inglés: {n}" for n in sorted(names["es"] - names["en"])]
        problems += [f"Android, falta en español: {n}" for n in sorted(names["en"] - names["es"])]
    for es, en in DOCS:
        if (root / en).exists() and not (root / es).exists():
            problems.append(f"falta {es}")
        # README.en.md llega con feat/i18n: hasta que hay catálogos, no se exige
        if (root / es).exists() and not (root / en).exists() and catalogs["es"].exists():
            problems.append(f"falta {en}")
    return problems


def main(argv: list[str]) -> int:
    problems = check(Path(argv[0]) if argv else Path(__file__).resolve().parents[2])
    print("\n".join(problems) or "Traducciones: en orden.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
