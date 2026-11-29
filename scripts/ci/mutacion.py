"""Pruebas de mutación (mutmut) en el núcleo de confianza: si se cambia el código, algún test tiene que romperse.

Falla si sobreviven más mutantes de los que permite `[tool.diogenes.mutacion]` en pyproject.toml, o si mutmut no llega a
probar ninguno. `minimo` es el tanto por ciento de mutantes que hay que matar y solo puede subir.

    python scripts/ci/mutacion.py
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
STATS = ROOT / "mutants" / "mutmut-cicd-stats.json"


def score(stats: dict[str, Any]) -> tuple[int, int]:
    """(muertos, total). Solo cuentan como muertos los que algún test detecta (también si se cuelga o revienta); todo lo
    demás, incluido lo que mutmut no llegó a probar, cuenta en el total como superviviente."""
    return sum(int(stats.get(k, 0)) for k in ("killed", "timeout", "segfault")), int(stats.get("total", 0))


def verdict(dead: int, total: int, minimum: float) -> str | None:
    """Por qué no vale, o None."""
    if not (math.isfinite(minimum) and 0 <= minimum <= 100):
        return f"el mínimo no vale: {minimum}"
    if total == 0:
        return "mutmut no ha probado ningún mutante"
    percent = 100 * dead / total
    if percent < minimum:
        return f"mueren {dead} de {total} mutantes ({percent:.2f} %); el mínimo es {minimum} %"
    return None


def main() -> int:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["diogenes"]["mutacion"]
    if any((ROOT / f"{p}.py").exists() for p in config["nucleo"]):
        print("un módulo suplantaría al núcleo")
        return 1
    if not any((ROOT / p).exists() for p in config["nucleo"]):
        print("Aún no hay núcleo de confianza (llega con feat/confianza).")
        return 0
    shutil.rmtree(ROOT / "mutants", ignore_errors=True)  # nada de resultados de otra ejecución
    run = subprocess.run(["mutmut", "run"], cwd=ROOT, check=False)
    subprocess.run(["mutmut", "export-cicd-stats"], cwd=ROOT, check=True)
    dead, total = score(json.loads(STATS.read_text(encoding="utf-8")))
    print(f"mutmut (código {run.returncode}): {dead}/{total} mutantes muertos")
    problem = verdict(dead, total, float(config["minimo"]))
    if run.returncode != 0:
        problem = f"mutmut no ha terminado bien (código {run.returncode})"
    if problem:
        print(problem)
        subprocess.run(["mutmut", "results"], cwd=ROOT, check=False)
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
