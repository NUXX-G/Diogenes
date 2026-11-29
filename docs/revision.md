# Revisión y CI en detalle

> Lo que manda sobre rondas, umbral y agentes es «Revisión sin humanos» de [`CLAUDE.md`](../CLAUDE.md). Aquí está qué hace la CI y qué impide la guardia.

- **CI** (`.github/workflows/ci.yml`): ruff y pytest en Windows, Ubuntu y macOS con Python 3.12 y 3.14; mypy, bandit, semgrep, pip-audit y traducciones; mutmut en el núcleo; fuzzing con Hypothesis; cargo clippy/test/audit y Gradle cuando existan. `main` está protegida: solo entra por PR con el trabajo `ci` en verde, también para administradores.
- **Guardia** (`.github/workflows/guardia.yml` + `scripts/ci/protegidos.py`): corre con `pull_request_target`, o sea, con el workflow y el guion de `main`, y solo lee la PR como datos. Una PR es de tests protegidos, de CI, de dependencias (`pyproject.toml` y `uv.lock`, nada más) o de implementación, nunca una mezcla. Ninguna puede:
  - tocar `docker/` ni `docker-compose.yml`;
  - cambiar el juez (`.github/` y `scripts/ci/`) ni `[tool.*]` de `pyproject.toml`: eso solo lo hace un dueño levantando la protección a mano;
  - meter instrucciones para agentes fuera de `CLAUDE.md` y `.claude/agents/` (otro `CLAUDE.md`, `AGENTS.md`…);
  - bajar `minimo` o `cobertura`, subir `max_lineas`, añadir dependencias al núcleo o sacarle algo;
  - cambiar, mover ni borrar un fichero protegido que ya esté en `main`: solo se añaden. Si uno está mal, lo corrige un dueño levantando la protección;
  - meter `conftest.py`, `os._exit`, binarios, enlaces, dependencias de fuera de PyPI o, en `core/` y `hands/`, supresiones de bandit o semgrep;
  - cambiar esta sección, si no es una PR de CI.
- **Para fusionar**: cada veredicto cita el SHA revisado y se fusiona con `--match-head-commit <sha>`. Desde la fusión del bloque 1, `main` exige `ci` y `guardia`.
- **Riesgos aceptados por Nelson el 29 de noviembre de 2026** (solo estos tres; cualquier otro hallazgo cuenta):
  1. Cualquiera con permiso de escritura puede publicar un check llamado `ci` o `guardia` desde otra rama. Se cierra con una GitHub App propia cuyo check sea el obligatorio.
  2. El código de una PR corre en el mismo proceso que sus tests y puede falsear lo que informan. Se reduce con los revisores; no se cierra del todo.
  3. La mutación y la cobertura miden los tests y no son una barrera: `nucleo.py` rechaza las formas que hemos encontrado de esquivarlas, pero no demuestra que no haya más.
- **Ojo con `gh`**: este clon tiene dos remotos y `gh` elige por defecto el de clase. Siempre `-R NUXX-G/Diogenes` y `git push personal`. Nada se sube a `clase`. El repo personal es público: ni datos personales ni nombres de equipos en commits, tests o PR.
