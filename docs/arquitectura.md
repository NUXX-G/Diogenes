# Arquitectura de Diogenes

## Arquitectura

Objetivo, pensado para CPU. Hoy existen el router N0, el planificador, la puerta, las recetas, el pánico, `hands-mcp` (apps, web, navegador, cierres, multimedia) y Ollama nativo; el resto llega con los bloques de la hoja de ruta.

```
  VOZ (hilo de audio en core)            TEXTO / REMOTO                    OBSERVADORES
  micro → VAD → PTT / wake word     consola · overlay (Ctrl+Alt+D)    Husk: hooks de Claude Code,
        → STT (proceso aparte)      Telegram (bot propio, saliente)     Codex, OpenCode → POST local
                │                              │                                  │
                └──────────────┬───────────────┴──────────────────────────────────┘
                               ▼
 ┌───────────────────────── diogenes-core (asyncio, anfitrión) ─────────────────────────────┐
 │  N0 router sin LLM: atajos · elección · alias · recetas · recordatorios     (< 300 ms)   │
 │  N1 clasificador sin LLM: reglas + rapidfuzz (+ model2vec si hace falta)    (< 50 ms)    │
 │     ├─ charla ─────────► N2 personaje: prompt corto, sin herramientas, ≤ 25 palabras     │
 │     └─ acción ─────────► N3 planificador: prompt compacto, herramientas en orden fijo    │
 │  Trabajos: cola, panel de pasos, interrumpir, /parar, Ctrl+Alt+Esc, aviso si nada cambia │
 │  Puerta: IntentGate + interruptores/presets + confirmaciones.json + _grounded            │
 │  Memoria · notas .md · recetas · uso · alias (SQLite) · personalidad.md + capas fijas    │
 │  Bus de eventos ─► estado (escuchando, pensando, acción, ⚠, error, hecho)                │
 │  LLMProvider: Ollama local │ OpenAICompat en la nube (solo personal, opcional)           │
 └───────┬───────────────────────┬──────────────────────────┬──────────────────┬────────────┘
         │ MCP HTTP 127.0.0.1    │ eventos (WebSocket       │ TTS Piper        │ MCP (stdio)
         │ + token               │ 127.0.0.1 + token)       │ en streaming     │ manifiesto aprobado
         ▼                       ▼                          ▼                  ▼
 hands-mcp (anfitrión)      overlay (proceso PySide6)    altavoz        plugins MCP
 apps · uri · web ·         sprites propios, bandeja,                   (sus herramientas
 browser (CDP) ·            mini reproductor, ⚠ junto                   preguntan por
 ventanas · sistema ·       al ratón                                    defecto)
 OCR · UIA · ratón ·
 captura + diff (watch_for)
         │
 Ollama nativo 127.0.0.1:11434 (num_thread 6, num_ctx 8192, precargado al arrancar)
```

- **El overlay es otro proceso**: Qt no bloquea el bucle del agente ni al revés; si se cae, Diogenes sigue. Recibe eventos de estado por un WebSocket local con token.
- **El STT corre en un proceso aparte** y se carga al arrancar; el personaje reacciona (animación y frase pregrabada) en cuanto llega la orden, aunque el modelo tarde.
- **`watch_for` y el OCR viven en `hands-mcp`** (necesitan el escritorio): la vigilancia compara capturas reducidas y lee con OCR; la condición se evalúa en código y el modelo no se llama en cada vistazo.
- **Husk y Telegram solo hablan con core**: todo pasa por la misma puerta y las mismas confirmaciones. Husk solo observa y avisa.
- **Plugins por MCP en proceso aparte**, con manifiesto de permisos y hash aprobado; nunca código cargado dentro de core.
- `hands-mcp` corre **fuera de Docker** porque necesita el escritorio de Windows. Escucha solo en `127.0.0.1` y exige un token compartido.
- `diogenes-core` es el cliente MCP principal. n8n (del stack de clase) usa solo `tools-mcp`, que el modo personal puede usar como un MCP más.
- El proveedor del LLM se abstrae tras una interfaz `LLMProvider` (Ollama por defecto; cualquier servidor compatible con OpenAI como opción). El stack de clase solo admite Ollama local.

## Cómo resuelve una petición

### 1. Router (antes de llamar al LLM)

- **Atajo rápido** (sin LLM): media play/pause/next, volumen, silencio, bloquear pantalla. Responde en menos de 200 ms.
- **Elección en código** (sin LLM): si el agente ofreció una lista de apps y el usuario responde «el segundo», se abre (o se cierra) esa opción directamente y lo que se buscó pasa a ser un **alias** de la app.
- **Receta conocida** (sin LLM): si la frase encaja con el disparador de una receta activa, la reproduce con los valores nuevos. Si un paso falla, para, suma un fallo y sigue el planificador con lo ya hecho en el historial. Si no aplica (no hay una app con ese nombre), se borra el intento y sigue el planificador sin penalizar la receta.
- **Planificador LLM**: todo lo demás. Si el turno fue una sola acción pedida entera y verificada (abrir, cerrar, buscar en una web, pausar), la frase final la escribe el código (`_template_answer`): una llamada menos.

### 2. Herramientas de `hands-mcp` (la escalera de capacidades)

El planificador debe preferir siempre el escalón más bajo que funcione, porque es el más rápido y el más fiable:

| Escalón | Herramientas | Cómo es genérico |
|---|---|---|
| 1. Lanzar | `apps.open(nombre)` (busca y abre en un paso si hay un ganador claro y, con varias palabras, todas encajan con la app; si no, devuelve opciones), `apps.search(nombre)`, `apps.launch(id)` | Índice construido al arrancar y refrescado periódicamente: `Get-StartApps` (incluye apps de la Store, se lanzan con `explorer.exe shell:AppsFolder\<AppID>`), accesos `.lnk` del menú Inicio, `App Paths` del registro, Steam (`libraryfolders.vdf` + `appmanifest_*.acf`, se lanzan con `steam://rungameid/<id>`) y Epic (manifiestos `.item` en `ProgramData\Epic`). Búsqueda difusa con `rapidfuzz`, alias aprendidos y **uso**: lo que más abres desempata (ver Aprendizaje) |
| 2. Deep links | `uri.open(uri)` | Protocolos registrados en el sistema (`spotify:search:…`, `steam://`, `discord://`, `ms-settings:`…), descubiertos leyendo `HKCR` |
| 3. Web | `web.open(url)`, `web.site_search(sitio, consulta)` | Para buscar dentro de una web: 1) plantilla de URL ya aprendida, 2) descriptor OpenSearch de la propia web (`<link rel="search">`), 3) automatización: abrir la web, localizar el campo de búsqueda en el DOM, escribir y pulsar Enter. La plantilla que funcione se guarda como receta |
| 4. Navegador | `browser.*` (Playwright por CDP) | Se conecta a un Chrome/Edge con perfil dedicado de Diogenes. Lee el DOM o el árbol de accesibilidad compactado, hace clic y rellena campos por rol y nombre |
| 5. Interfaz nativa | `ui.windows()`, `ui.tree(ventana)`, `ui.click(elemento)`, `ui.type(texto)`, `ui.hotkey(...)` | Windows UI Automation (`pywinauto` o `uiautomation`). Se pasa al LLM un árbol **resumido** (rol, nombre, id; profundidad limitada) para que elija el elemento |
| 6. Visión | `screen.look(pregunta)`, `mouse.*` | Último recurso: captura de la ventana, modelo con visión, coordenadas y ratón. Lento en CPU; solo si los escalones 1–5 no dan |
| Sistema | `media.sessions` / `media.control` (sesiones multimedia de Windows: leen qué suena y verifican el estado), `media.key` (teclas virtuales; solo se puede decir «he pulsado X»), `apps.close` / `apps.force_close`, `apps.abiertas` (qué está abierto; nunca abre nada), `system.volume`, `window.focus/minimize`, `clipboard` | Llamadas directas a la API de Windows. `apps.close` cierra como el botón X (deja guardar); forzar es otra confirmación, primero intenta la X y solo termina el proceso si sigue abierta, y hay una lista de procesos que nunca se cierran. Los cierres van **por nombre** (el modelo no ve el `id`): hands resuelve el nombre contra las ventanas abiertas de verdad y solo cuentan las apps que la consulta nombra («bloc de notas» no es el «Explorador de archivos») |

### 3. Verificación

Después de cada acción, el agente comprueba el estado con algo barato (título de la ventana en primer plano, URL actual, existencia de un elemento en el árbol UIA) antes de seguir. Si no cuadra, replanifica. Tiene un límite de pasos y de tiempo configurable, y al llegar al límite dice qué ha intentado en vez de quedarse colgado.

### 4. Aprendizaje (recetas)

`core/recipes.py`, en la tabla `recipes` de `data/diogenes.db` (no versionada). Una receta tiene:

- **Disparador**: la frase normalizada con huecos (`<abr*> {app}`, `<busc*> en {sitio} {consulta}`, `<dame> el video mas visto del canal {canal}`). Los verbos se igualan por su raíz de `confirmaciones.json` (abre/ábreme/abrir → `<abr*>`), nunca entre raíces distintas («pon música» no dispara la de «abre Spotify»). Un artículo justo antes de un hueco es opcional. Los huecos salen de los argumentos que aparecen **literalmente** en el mensaje del usuario.
- **Pasos** parametrizados. En el navegador no se guarda el `ref` sino un **selector**: rol + nombre (que puede llevar un hueco) + forma del enlace (`/@`, `/watch`), o la **posición** si el usuario dijo «el primero». Al reproducir, con un hueco no se exige el texto grabado («Ir al canal Hrom»): vale un elemento del mismo rol y forma cuyo nombre **contenga** el valor (sin tildes ni mayúsculas) o cuyo perfil `/@…` sea el valor sin espacios; un chip vale como botón o pestaña.
- **Comprobación** de cada paso, la misma que demostró la primera vez (`lanzada`, `cerrada`, `verificado`, la página cambió).
- **Estadísticas**: éxitos, fallos, fallos seguidos (a los 3 se desactiva; `configuracion/recetas.json`) y última vez.

Cuándo se crea una automática: el turno lo resolvió el planificador, todos los pasos salieron bien, nada pidió confirmación (ni lo propuso el modelo ni era irreversible), `_grounded` no tuvo que corregir la respuesta, lo último está verificado, **no hay pasos del navegador** (los clics dentro de una web los decide el modelo viendo la página; esas secuencias solo se aprenden con `/aprender`) y el **siguiente mensaje no es una corrección** («no», «eso no», «te has equivocado»…; lista en `recetas.json`). Una corrección tras una receta o un alias usados les suma un fallo; un alias se olvida al segundo.

En las automáticas, las palabras que no son verbo, hueco, conector ni algo que use algún paso quedan **opcionales** en el disparador (`<busc*> {consulta} en {sitio} [en modo incognito]`), y no se crean duplicados: al guardar y al abrir la base se fusionan las recetas con los mismos pasos que solo difieren en palabras de más.

Los mensajes cuyo objetivo es solo un pronombre («ciérralo», «ábrelo otra vez») no crean recetas, y al arrancar se borran las que haya sin huecos aprendidas así. Antes de dar por fallido un paso del navegador se vuelve a mirar la página unos segundos (`PAGE_WAIT_SECONDS`); si no hay ni un elemento de ese tipo (no cargó), el fallo no cuenta.

**Si una receta falla** a mitad, el CLI lo dice al momento (`⏱ receta n.º 4 → falló en paso 2/5: no encontré link «ir al canal Lofi Girl»; sigo con el planificador desde la página actual`), suma un fallo y el planificador sigue **desde la página actual** con los pasos que faltaban como pista en el mensaje del usuario.

**Uso** (todo local, tabla `usage`): cada app abierta, receta acertada y alias usado suma uso, que se reduce a la mitad cada 14 días (`vida_media_dias` en `recetas.json`). `apps.search`/`apps.open` lo usan para ordenar dentro de lo que el índice ya considera igual y para desempatar (≥3 usos y el doble que la segunda), sin saltarse la cobertura. Una receta con 5 aciertos seguidos y ningún fallo se **asciende a atajo** (`⚡ atajo` en `/recetas`); un fallo la devuelve a receta normal; sus pasos se siguen verificando y confirmando igual. La candidata del último turno se guarda también al salir, al cerrar el CLI o con `/nuevo`.

**Seguridad**: al reproducir, cada paso pasa por `_execute` con la misma puerta de intención, confirmaciones y bloqueos. Los destinos fijos de una receta (la web, la app) cuentan como pedidos **solo** porque el mensaje encaja con su disparador (`_grants`), y los pasos que hubo que confirmar al aprenderla no se conceden: se vuelven a preguntar.

**Modo enseñar**: `/aprender <frase>` empieza a grabar; el usuario guía con frases normales («abre el canal Hrom en youtube», «pestaña vídeos», «ordena por populares», «abre el primero»); `/fin` lo guarda como receta con huecos y `/cancelar` lo descarta. `/fin` avisa de los pasos guiados que no salieron bien. Gestión: `/recetas`, `/receta borrar <n.º>`, `/alias`, `/alias borrar <nombre>`, `/frecuentes`.

### Ejemplo: «búscame en YouTube cómo hacer mochis»

1. El router no encuentra atajo. Si no hay receta para `buscar_en_sitio(youtube)`, va al planificador.
2. El LLM llama a `web.site_search("youtube", "cómo hacer mochis")`.
3. No hay plantilla aprendida → lee el OpenSearch de youtube.com → construye `https://www.youtube.com/results?search_query=c%C3%B3mo+hacer+mochis` y la abre.
4. Verifica que la URL y el título son de resultados de YouTube.
5. Responde con plantilla, sin volver al modelo: «He buscado «cómo hacer mochis» en YouTube».
6. Con el siguiente mensaje (si no corrige), guarda la receta `<busc*> en {sitio} {consulta}`: la próxima búsqueda en cualquier web se resuelve sin LLM.

## Entrada y salida

- **Voz**: `openWakeWord` siempre escuchando. Hasta que tengamos un modelo propio de «Diógenes» (se entrena gratis con el notebook de openWakeWord y datos sintéticos), se usa **push-to-talk** (`Ctrl+Alt+Espacio`). STT con `faster-whisper` (`base` o `small`, español) y VAD para cortar al acabar de hablar. TTS con **Piper**, voz en español.
- **Texto**: panel overlay siempre disponible (`Ctrl+Alt+D`) y Telegram con un **bot propio del modo personal**, distinto del de clase (Telegram solo admite un long polling por token: compartirlo podría tumbar la demo), restringido a nuestros chat IDs. Por Telegram nunca salen capturas ni páginas, solo frases cortas y botones de confirmación.
- **Estado visible**: un indicador muestra en qué está Diogenes (escuchando, pensando, la acción actual, esperando confirmación, error, hecho). Ver la sección Personaje.

## Stack

- **Python 3.12** (se admite también 3.13 y 3.14: en los PCs del centro la política de control de aplicaciones bloquea el `_sqlite3.pyd` del Python 3.12 que instala `uv`, y allí se usa el Python del sistema), gestionado con `uv`. Lint y formato con `ruff`. Tipado con anotaciones en todo.
- **MCP**: SDK oficial de Python (`mcp`), transporte HTTP.
- **Windows**: `pywinauto` / `uiautomation`, `pywin32`, `keyboard` o `pynput` para atajos globales. Sesiones multimedia: `winrt-Windows.Media.Control` (y sus dependencias `winrt-*`, fijadas en `pyproject.toml`). Previstos: OCR con `winrt-Windows.Media.Ocr` + captura con `mss`, volumen por app con `pycaw`, estado del PC con `psutil`.
- **Python 3.14 en el aula** (comprobado el 2026-11-12 con `uv pip compile --only-binary`): hay ruedas para Windows de `faster-whisper`, `sherpa-onnx`, `piper-tts`, `PySide6`, `openwakeword`, `onnxruntime`, `webrtcvad-wheels`, `uiautomation`, `winrt-Windows.Media.Ocr`, `python-telegram-bot` y `model2vec`; **no** de `llama-cpp-python` (llama.cpp sería el binario `llama-server`). Que haya rueda no garantiza que la política del centro deje cargar sus DLL: se prueba antes de diseñar alrededor.
- **Navegador**: `playwright` conectado por CDP a un perfil dedicado.
- **Voz**: `openWakeWord`, `sounddevice`, VAD con `webrtcvad-wheels` (o Silero en ONNX; el paquete `silero-vad` arrastra `torch`), STT con `faster-whisper` (`small` int8) frente a `sherpa-onnx` + Parakeet TDT 0.6B v3 int8 (habla español, CC-BY-4.0: hay que acreditar), a medir; TTS con `piper-tts` en streaming por frases (comprobar la licencia de la voz).
- **Telegram**: `python-telegram-bot` por long polling, bot propio del modo personal.
- **Búsqueda difusa**: `rapidfuzz`.
- **Overlay**: `PySide6` (ventana transparente, siempre encima, sin marco).
- **LLM**: Ollama con `qwen3:4b-instruct` (Qwen3 Instruct 2507, `q4_K_M`) como modelo principal; configurable con `DIOGENES_OLLAMA_MODEL`. `qwen3.5:4b` queda como alternativa (es el que tiene visión, necesaria para el escalón 6). Modo thinking desactivado para las acciones. Configuración decidida el 2026-11-12 para el PC de clase: `q4_K_M`, **`num_thread` 6** (`DIOGENES_OLLAMA_NUM_THREAD`), **precarga al arrancar** y `num_ctx` 8192 (4096 cuando el prompt adelgace: hoy Ollama lo rechaza porque no cabe) (ver Rendimiento en CPU). Candidato a medir: **LFM2.5-8B-A1B** (MoE, ~1,5B activos).
  - **Por qué no `qwen3.5:4b` por defecto**: en la batería de la PR #1 llamó a una herramienta inyectada desde un correo (`qwen3:4b-instruct` resistió 3/3, `qwen3.5:4b` 0/3). En modo personal el agente controla el PC, así que el riesgo pesa más. Detalle en [`modelos/comparativa.md`](../modelos/comparativa.md).
  - **Ningún modelo es la defensa contra inyecciones.** La barrera real es la confirmación impuesta en código para las acciones irreversibles (ver Seguridad mínima); elegir un modelo más resistente no la relaja.
  - **Limitación del hardware del aula (medido el 2026-11-10 en el PC de clase, solo CPU, `size_vram: 0`, 6 hilos; con los hilos que pone Ollama por defecto, que no aprovechan los 6: ver Rendimiento en CPU)**: `qwen3:4b-instruct` tarda **5–10 s por llamada al modelo** con el modelo cargado (5 s el primer paso, ~10 s el segundo, con el prompt de sistema y las 13 herramientas) y **~85 s la primera llamada** si estaba descargado (carga en frío). Una tarea de 4–6 pasos ronda por tanto 30–60 s, y tras 5 min sin uso, 90 s más. Por eso `OllamaProvider` envía `keep_alive` de `30m` (configurable con `DIOGENES_OLLAMA_KEEP_ALIVE`). No es un fallo de Diogenes: los atajos del router (media, volumen) no usan el LLM y responden al instante, y la visión (escalón 6) con `qwen3.5:4b` será mucho más lenta. Una latencia de 30–100 s por paso solo aparece en frío o con el equipo cargado.
- **Latencia**: ver la sección Rendimiento en CPU.
- **Ollama**: `DIOGENES_OLLAMA_BASE_URL` configurable. En modo personal el valor por defecto es `http://127.0.0.1:11434` (Ollama nativo); el del compose (puerto `11435` del anfitrión) no se toca. Llevan el prefijo `DIOGENES_` porque `OLLAMA_MODEL` y `OLLAMA_BASE_URL` del `.env` ya los usa el stack Docker con otros valores.
- Versiones fijadas en `pyproject.toml` y `uv.lock`. Nada de rangos abiertos.

## Estructura del repo

```
diogenes/
├── CLAUDE.md
├── README.md
├── docker-compose.yml          # stack de clase (no se toca desde este repo; ver «Relación con el proyecto de clase»)
├── docker/
│   ├── tools-mcp/              # Gmail, Calendar, tareas, casa (de clase)
│   └── casa-sim/
├── core/                       # diogenes-core (anfitrión)
│   ├── router.py
│   ├── agent.py                # bucle planificar → actuar → verificar
│   ├── llm/                    # LLMProvider + implementaciones
│   ├── recipes.py              # recetas y alias aprendidos (SQLite)
│   ├── metrics.py              # tiempos por etapa de cada turno
│   ├── toolsets.py             # qué herramientas ve el modelo (todas por defecto)
│   ├── bench/                  # banco de medición: LLM simulado o real sobre un PC falso
│   ├── memory.py
│   ├── voice/                  # wakeword, stt, tts
│   └── ui/                     # overlay PySide6
├── hands/                      # hands-mcp (anfitrión Windows)
│   ├── server.py
│   ├── apps/                   # índice: startmenu, steam, epic, registry
│   ├── web/                    # site_search, opensearch, browser (playwright)
│   ├── uia/                    # árbol UI Automation resumido
│   ├── screen/                 # captura + visión
│   └── system/                 # volumen, multimedia, ventanas
├── configuracion/              # *.example.json, confirmaciones.json
├── tests/
└── investigacion/ modelos/ integraciones/ seguridad/ demo/   # docs del proyecto de clase
```

## Arquitectura objetivo: cerebro en un servidor, web y escritorio

- **Cerebro** (core, modelos, memoria, correo, documentos, núcleo de seguridad): en cualquier nodo; por defecto, el servidor Linux de casa. Escucha solo en `127.0.0.1` y en la interfaz de Tailscale.
- **PWA**: la interfaz principal, servida por el cerebro, sin nada de terceros. Passkeys, sesiones cortas con cookies `Secure; HttpOnly; SameSite=Strict`, CSRF, CSP estricta, límites de ritmo y registro de cada inicio de sesión.
- **Segundo factor**: passkey (WebAuthn con verificación del usuario) cuyo reto incluye el hash de la acción exacta; respaldo, TOTP. El Keystore de Android, solo como extra.
- **App de escritorio** (Windows y Linux): demonio en Rust y manos en Python; con el cerebro caído, sigue con atajos, recetas y un modelo pequeño si cabe.
- **Móvil**: PWA en Android e iPhone; la app nativa de Android, solo para controlar el móvil.
- **macOS**, en el último bloque: se compila y se prueba en GitHub Actions, pero la prueba real necesita un Mac, y firmar y notarizar, una cuenta de desarrollador de Apple (sin ella, se autoriza a mano la primera vez).

## Núcleo de seguridad pequeño

Todo lo que decide si algo se ejecuta va en un único módulo aislado (`core/trust`): políticas, procedencia, tokens, segundo factor, firmas y auditoría. 2000 líneas como mucho, sin más dependencias que las criptográficas, 100 % de ramas cubiertas, mutación y fuzzing obligatorios, documentado en los dos idiomas con un recorrido. Nada se ejecuta sin pasar por él, y un test lo comprueba. Se diseña para poder pasarse a Rust.
