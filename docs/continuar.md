# Continuar desde otro ordenador

Estado a 30 de noviembre de 2026, 3:10. Hito 0 **sin cerrar**. Manda `docs/plan.md` («Plan actual» y «Por dónde vamos»); esto dice cómo retomarlo.

## Qué hay y dónde

| Rama (en `NUXX-G/Diogenes`) | Qué es |
|---|---|
| `feat/hito-0` | **Aquí se sigue.** El piloto, el plan y los guiones (`experimentos/hito0`). Sin PR y sin revisar |
| `fix/sin-preguntas` | Por rescatar: menos preguntas, un solo modelo, varias teclas, ver la ventana. A medias: 5 tests por ajustar, sin revisar. Contiene a la siguiente |
| `fix/prueba-escritorio` | Por rescatar: elegir vídeo, cerrar lo último abierto, voz. Dos rondas de revisión |

El piloto: `core/pilot.py` (bucle y reglas), `core/pilot_brain.py` (lista de controles), `core/pilot_native.py` (formato de los modelos entrenados para manejar PC), `hands/pilot_windows.py` (ver, ratón, teclado, cerrojo de pantalla). Tests: `tests/unidad/test_piloto.py`. Aún no está enganchado a la consola ni a la voz.

## Arrancar en otro PC

```bash
git clone -b feat/hito-0 https://github.com/NUXX-G/Diogenes.git && cd Diogenes
export UV_PROJECT_ENVIRONMENT=.venv314 PYTHONUTF8=1
uv sync                        # en el PC de clase: --python 'C:\Python314\python.exe'
.venv314/Scripts/python -m pytest -q
```

Modelos, en Ollama (0.40.18 aquí). `experimentos/hito0/r2/baja.sh` reintenta si la descarga se cuelga, que pasa:

| Modelo | Disco | Gráfica (contexto 8192) | `ollama list` |
|---|---|---|---|
| `hf.co/Qwen/Qwen3-VL-4B-Instruct-GGUF:Q4_K_M` | 3,0 GB | 4,3 GB | `adecd8a0d554` |
| `hf.co/mradermacher/NorthCUA-Nano-GGUF:Q4_K_S` | 6,0 GB | 5,5 GB (total usado, 7,3 de 8) | `05cf25f11e04` |
| `hf.co/mradermacher/Holo-3.1-4B-GGUF:Q4_K_M` | 3,4 GB | 3,4 GB | `ee9947a1897a` |

Los números salen de una RTX 5060 portátil de 8 GB con 31 GB de RAM: en otro equipo no son comparables y hay que repetir todas las tandas allí.

## El examen

30 tareas en `experimentos/hito0/r2/examen.py`; la app de prueba (`taller.cs`) apunta su estado en un archivo, y ese es el corrector. Desde la raíz, en Git Bash:

```bash
(cd experimentos/hito0/r2 && bash compila.sh)                 # genera taller.exe
.venv314/Scripts/python experimentos/hito0/noche.py apunta    # ventanas de Brave; si cambian, se para
.venv314/Scripts/python -W ignore experimentos/hito0/r2/examen.py <modelo> <lista|nativo> [tareas]
bash experimentos/hito0/r2/todo.sh "modelo|formato|fichero" … # varias seguidas
```

**Mueve el ratón y el teclado de verdad** y solo en la pantalla `\\.\DISPLAY1` (`SCREEN`, en `examen.py`): en otro PC, comprobar cuál es. Se lanza solo si quien está en ese PC lo permite en ese momento; un permiso dado en otra sesión u otro equipo no vale.

## Resultados (código `c674b43`)

| Tanda | Hechas | Bien | Conseguidas | «Hecho» falso | Mediana |
|---|---|---|---|---|---|
| NorthCUA-Nano 9B, nativo | 30 de 30 | 19 | 23 | 5 | 12,9 s |
| Qwen3-VL 4B, lista | 26 de 30, cortada | 17 | 21 | 1 | 12,1 s |
| Holo 4B nativo · Holo 4B lista · NorthCUA lista · Qwen nativo | sin hacer | | | | |

Detalle, tarea a tarea: `north_nativo.txt` y `qwen_lista.txt`. «Conseguidas» cuenta las logradas aunque el piloto no lo reconociera.

Para leerlos bien:
- El sistema paró la tanda por falta de RAM: `llama-server` llegó a 8,9 GB y quedaban 2,6 libres. Las últimas de Qwen se hicieron con poca memoria y alguna, después del aviso, porque los procesos hijos siguieron vivos.
- **No es un examen limpio**: se vieron 10 tareas con Qwen (0, 1, 4, 7, 14, 15, 16, 22, 28, 29) y 3 con los nuevos (0, 4, 23), y se arregló el cuerpo y la app de prueba, antes de congelar el código. Todas están ya gastadas para elegir.
- Las notas publicadas (NorthCUA 78,9 % en OSWorld-Verified) son del modelo sin comprimir, en Linux, y su ficha avisa de que no están ligadas al archivo exacto.

## Qué falta para cerrar el hito 0, en orden

1. Guiones: cortar solos si la RAM libre baja de 4 GB y matar también a los hijos al parar (hoy sobreviven: se buscan por `examen.py`/`todo.sh` y se paran solo esos).
2. Comprobación (`Pilot._done`, `OllamaBrain.check`): niega cosas conseguidas (7, 10, 21) y da por buenas otras que no lo son (NorthCUA: 6, 14, 22, 24, 26; Qwen: 9). No compara el resultado con lo pedido.
3. En el formato nativo se escribe sin limpiar lo anterior (calculadora: 22, 24).
4. Examen nuevo de 30 tareas, sin mirarlas antes de congelar el código, y las seis tandas con él.
5. Elegir modelo, ponerlo en `choose()` (hoy no conoce NorthCUA ni Holo) y en el plan, batería entera y ronda de revisión. La decisión vigente, provisional, es Qwen3-VL 4B.

Si NorthCUA no convence, quedan MAI-Gym 9B y UI-Venus-2 9B (Apache-2.0). Descartados: Qwen-UI-Agent 4B (sin pesos publicados), los de 27-35B (no caben en 8 GB), Fara1.5 (solo navegador; mirar en el hito 2). Claude, por CLI o API, preparado y apagado: no se ha medido.

## Lo que pidió Nelson y sigue valiendo

Está en `CLAUDE.md` y en «Reglas de la noche» del plan. Además, en su PC: la pantalla del portátil (3K) no se toca, solo la 2K; no se cierran pestañas de Brave; nada de telemetría; mejorar el cerebro sin gastar mucho más hardware.

## No se ha hecho

- Comprobar el tráfico de red real. La telemetría conocida está apagada (`core/privacy.py`), pero no se ha vigilado en marcha.
- Cuerpo de Linux, llamada «Diogenes» entrenada, voz con micrófono real.
- Un clic señalado donde no hay ningún control solo pasa por las reglas con el texto que dio el modelo. Va a deuda de seguridad.
- `owner_active` solo mira el ratón, no el teclado.
- `bucle.py` (modo `juego`) guarda la captura en disco: no usarlo así; borrarla siempre.
