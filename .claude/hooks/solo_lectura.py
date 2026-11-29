"""Hook PreToolUse de los revisores: Bash solo para mirar. Lo que no está en la lista, se bloquea (salida 2).

Lista blanca de órdenes enteras, sin tuberías, redirecciones, sustituciones ni encadenados: ninguna de ellas escribe.
"""

from __future__ import annotations

import json
import re
import shlex
import sys

ALLOWED = (
    ("git", "diff"), ("git", "log"), ("git", "show"),
    ("gh", "pr", "view"), ("gh", "pr", "diff"), ("gh", "pr", "checks"), ("gh", "run", "view"),
)  # fmt: skip
FORBIDDEN = re.compile(r"[;&|<>`$\n\r\\(){}*?!~#]")
# Opciones que escriben o ejecutan otra cosa aunque la orden sea de mirar.
SAFE_OPTIONS = frozenset(
    {"--oneline", "--stat", "--name-only", "--name-status", "--no-color", "--json", "--jq", "-R", "--repo", "--log", "--job",
     "--log-failed", "--cached", "--format", "--author", "--grep", "--", "--patch", "-p", "--no-merges", "--first-parent"}
)  # fmt: skip
# Rutas de fuera del repo: con ellas, git compara ficheros cualesquiera, también de otra máquina (\\\\servidor).
OUTSIDE = re.compile(r"^/|^[A-Za-z]:|//|(^|/)\.\.(/|$)")


def allowed(command: str) -> bool:
    if FORBIDDEN.search(command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    for word in words:
        option = word.split("=", 1)[0]
        if word.startswith("-") and option not in SAFE_OPTIONS and not re.fullmatch(r"-\d{1,4}", word):
            return False
        if OUTSIDE.search(word):
            return False
    return any(tuple(words[: len(prefix)]) == prefix for prefix in ALLOWED)


def main() -> int:
    try:
        call = json.load(sys.stdin)
        ok = call["tool_name"] == "Bash" and allowed(call["tool_input"]["command"])
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        print("Bloqueado: los revisores solo pueden usar git diff/log/show y gh pr view/diff/checks, gh run view, "
              "una orden sola, sin tuberías ni redirecciones.", file=sys.stderr)  # fmt: skip
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
