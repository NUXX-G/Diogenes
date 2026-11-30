# Plan y estado

Este fichero es el estado del proyecto: se lee al empezar una tarea y se actualiza al acabarla. El alcance es el mismo del plan del 28 de noviembre de 2026 (los 25 bloques; su detalle, en `arquitectura.md` y `referencias.md`). Lo que cambia desde el 29 es **el orden y cómo se prueba**. No se quita ninguna función.

Diogenes controla por voz y por texto cada dispositivo (PC, móvil, servidor y VPS), en Windows, Linux (X11 y Wayland), macOS y Android, en español y en inglés, para varios usuarios. La entrega de clase vive en su repo.

## Plan actual (Nelson, 29 de noviembre de 2026). Manda sobre todo lo demás de este fichero

**Una sola cosa y bien: «Diogenes, haz X» por voz o consola, y maneja el ordenador como una persona, también dentro de los juegos.** Un usuario, su PC. Lo demás (móvil, multiusuario, correo, casa) queda aparcado. Todo sigue un bucle: mirar la pantalla, decidir un paso, actuar con ratón y teclado, comprobar, repetir. Las reglas por frase se retiran o se quedan como atajos.

| Hito | Se da por bueno si (lo prueba Nelson) | Estado |
|---|---|---|
| 0. Elegir con pruebas | Bases y modelos comparados en el PC de verdad, con resultados | En curso: segunda ronda de modelos a medias |
| 1. Maneja cualquier app | «Suma 5 y 5 en la calculadora», «escribe esto en el Bloc de notas y guárdalo», «cambia el fondo de pantalla» | |
| 2. Tu navegador y tu cuenta | «Pon el último capítulo de House en Netflix», «el último vídeo de Ibai» | |
| 3. Le hablas y ya | «Diogenes…» sin tocar nada, y empieza en menos de 2 s | |
| 4. Juegos | «Abre Papers, Please, empieza partida nueva y pasa el tutorial» (nada de reflejos ni online competitivo) | |

Cerebro: se elige solo según la tarea y el equipo (gráfica, memoria). Preparado y **apagado**: Claude y otros por su CLI con la sesión del dueño, y por API. Más adelante, que el usuario elija.

Rescatar de las ramas locales `fix/sin-preguntas` (a medias) y `fix/prueba-escritorio`: un solo modelo para pensar y ver, ver la ventana, varias teclas en un paso, la voz que detecta antes el final, elegir vídeo, cerrar lo último abierto.

### Por dónde vamos

**Noche del 29 al 30 de noviembre, hito 0, en el PC de verdad** (rama `feat/hito-0`; guiones en `experimentos/hito0`). RTX 5060 de 8 GB. Brave, intacto.

| Qué | Resultado |
|---|---|
| Manejar apps, 24 tareas (12 cuentas en la Calculadora, 12 en Mapa de caracteres, Paint y modos), misma versión del código para los dos | Qwen3-VL **4B: 16** (3 «hecho» falsos); GUI-Owl **8B: 11** (5 falsos; no cabe entero en la gráfica) |
| Lo mismo con la última versión, solo 4B | 15 de 24; «hecho» falsos: 2 en cuentas y 0 en apps. Un 5-12 s por tarea simple, 30-45 s si se lía |
| Un modelo de solo texto (qwen3 4B y 8B) | No sirve: hay que mirar la pantalla |
| Papers, Please, solo con la vista, 4B | Entrar en opciones (12 s) y volver al menú (7 s), bien. «Bajar la música», mal. Después pulsó la X y cerró el juego: las dos últimas no cuentan. **2 de 4** |
| Señalar un botón (17, calculadora) | 8B 17; 4B 14 |
| Oír «Diógenes», voz sintética, 10 llamadas y 10 trampas, en limpio, con ruido y bajo y rápido | Whisper `base`: 10/10 y 0 falsas en las tres, 0,56 s. `small`: igual, 1,6 s. `tiny`: 1 falsa con ruido. **Sin voces ni micrófono reales** |
| Linux (WSL) | `tests/unidad` pasan. El cuerpo de Linux **no está hecho**: WSL no trae accesibilidad y hace falta sudo |

**Decisión del hito 0**: un solo modelo local, Qwen3-VL 4B, para pensar y mirar; teclado primero; lista de controles cuando la hay y vista cuando no; cuerpo propio (Windows-MCP y UFO, descartados por telemetría). Whisper `base` para la llamada y `small` para la orden. El 4B se queda en dos de cada tres tareas sencillas y retocar más da vueltas: **para llegar a 9 de 10 hace falta un cerebro mejor** (Claude u otro por su CLI, hoy apagado) o una gráfica mayor. Sin medir: Claude no se ha encendido.

**Hito 1: no se da por bueno.** Hecho: el piloto (`core/pilot.py`, `core/pilot_brain.py`, `hands/pilot_windows.py`), con 88 tests y probado en escritorio. Falta: engancharlo a la consola y la voz (hoy solo lo mueven los guiones), desplegables clásicos (0 de 2 fuentes), no seguir tocando al acabar, teclado del dueño como freno (solo mira el ratón), medir el tráfico de red real.

**Incidentes**: dos tandas corrieron a la vez (números descartados; ahora hay cerrojo); el piloto pulsó `ctrl+c` y `ctrl+v`, y el portapapeles del dueño pudo cambiar (teclas quitadas); la Calculadora quedó en otro modo e historial (modo restaurado; el historial, no).

Pendiente aparte: `fix/sin-preguntas` y `fix/prueba-escritorio` (locales), y la firma del registro de auditoría, que acepta un carácter de relleno cambiado.

**Para seguir, también desde otro ordenador: `docs/continuar.md`.**

**30 de noviembre, segunda ronda del hito 0, A MEDIAS.** Investigado lo publicado hasta hoy; candidatos: NorthCUA-Nano 9B y Holo3.1 4B (Apache-2.0). Examen nuevo de 30 tareas con app propia que apunta su estado (`experimentos/hito0/r2`). El sistema paró la tanda por falta de memoria (`llama-server` llegó a 8,9 GB de RAM, aparte de la gráfica). Se relanza solo si lo pide quien esté en el PC.

| Tanda (misma versión) | Estado | Bien | Conseguidas | «Hecho» falso | Mediana |
|---|---|---|---|---|---|
| NorthCUA-Nano 9B, nativo (cabe entero: 5,5 GB) | completa, 30 | 19 | 23 | 5 | 12,9 s |
| Qwen3-VL 4B, lista | cortada, 26 | 17 | 21 | 1 | 12,1 s |
| Holo 4B (nativo y lista), NorthCUA lista, Qwen nativo | sin hacer | | | | |

La decisión anterior (Qwen3-VL 4B) sigue en pie mientras no se complete. Antes de repetir: descargar el modelo entre tandas y vigilar la RAM libre, que corte sola por debajo de un mínimo, y que al parar mueran también los hijos (sobrevivieron y hubo que pararlos a mano).

Fallos vistos: en NorthCUA, escribe en la calculadora sin limpiar lo anterior y da por bueno un resultado que no es el pedido (`_done` no compara con lo pedido); en los dos, la comprobación niega cosas conseguidas.

#### Reglas de la noche (cuando Nelson dé permiso)

- **Brave no se toca**: ni cerrar, ni pestañas, ni foco, ni leer, ni capturar (`untouchable=("brave.exe",)`). Antes de empezar se apuntan sus ventanas, y si cambia alguna se para todo.
- Solo apps que no guarden nada suyo (Calculadora, Paint, Mapa de caracteres, WordPad o un editor con archivo propio en una carpeta de pruebas). Nada de Bloc de notas, Configuración suya, correo, mensajería ni cuentas. Los juegos, solo si no se pisa una partida.
- Se cierra solo lo que se abrió. Sin `taskkill` por nombre. Nada se borra, se instala en el sistema, se descarga de sitios sin certificado, se envía ni se publica. Sin fusionar en `main`.
- Si se mueve el ratón o el teclado, se para. Cada tarea, con tope de pasos y de tiempo. Cada pieza, con commit y con «Por dónde vamos» al día.
- Orden: 0 (cerrar con medidas) → 1 (apps) → 3 (voz: medir con audio sintético, entrenar «Diogenes») → 4 (menús de un juego) → Linux en WSL. El 2 (navegador con su cuenta) **no** se hace sin él: usa Brave.
- Cada medida con 20 tareas o más, en apps distintas, y contando también lo que sale mal.

**Ojo al probar**: el Bloc de notas reabre las notas del dueño, y Configuración puede ser la suya. Solo apps que no guarden nada suyo. Pendiente de cerrar además: `fix/sin-preguntas` y `fix/prueba-escritorio` (locales, sin subir) y la firma del registro de auditoría, que acepta un carácter de relleno cambiado.

## Cómo se ordena

1. Cada etapa acaba en algo que se puede usar.
2. Seguridad decente desde el principio: puerta de intención, confirmaciones, pánico y honestidad valen para todo, con cualquier modelo. Nada remoto (web, Telegram, correo, nodos) se enciende sin el núcleo conectado (etapa D).
3. La etapa J endurece la seguridad a fondo, con rondas completas, cuando todo funciona.

## Orden

Entre paréntesis, el número de bloque del plan del 28 de noviembre.

| Etapa | Bloques | Al acabar se puede | Estado |
|---|---|---|---|
| A. Base | `revision-y-ci` (1) | Trabajar barato y con CI | Hecho: PR #10 fusionada el 29 de noviembre |
| B. Varios cerebros | `proveedores-llm` (4): Ollama, servidores compatibles con OpenAI, Claude Code, OpenCode y Codex por CLI; catálogo, reparto por tarea y por hardware, caída de uno a otro; modo juego | Elegir con qué piensa | Ver abajo |
| C. Presencia | `voz` (9), `overlay` (21), `personalidad-memoria` (20), `i18n` (3) | Hablarle, verlo y que recuerde, en los dos idiomas | Voz, personaje, memoria y charla hechos (`diogenes.cmd`). Falta: hablar y oír con micrófono y altavoz reales, ver el personaje, voz inglesa, `i18n`, personalidad editable |
| D. Confianza | `confianza` (2): núcleo conectado, usuarios, passkeys y TOTP, recuperación, deshacer, auditoría, privacidad | Encender lo remoto con seguridad decente | Núcleo conectado, sin probar en el escritorio real. Tres rondas; lo explotable de la última, apagado. El segundo factor es TOTP; Windows Hello, descartado por Nelson. Falta: deshacer, privacidad, varios usuarios. Las passkeys van con la web |
| E. Manos | `sistema` (7), `vision` (16: OCR, imágenes, pantalla y cámara en tiempo real; ver «Visión») y `watch_for`, `dieta-prompt` (15: sistema ≤ 700 tokens, herramientas ≤ 900, 200 órdenes por idioma) | Control casi completo de Windows y Linux | Ventanas, volumen exacto, portapapeles, interfaz nativa, archivos y energía hechos en Windows. Falta: OCR y visión, `watch_for`, Linux, dieta del prompt |
| F. Fuera de casa | `web` (5: PWA con chat, aprobaciones con passkey y Web Push), `telegram` (14), `avisos` y no molestar (19), `panel` (18) | Usarlo desde el móvil | Pendiente; pide D |
| G. Vida diaria | `correo` (6: Gmail OAuth, IMAP/SMTP, Calendar, contactos), `home-assistant` (8; `casa-sim` solo como doble), `rutinas` (11), `documentos` (12), `husk-plugins` (22) | Correo, calendario, casa, rutinas, documentos y plugins | Recordatorios, temporizadores y rutinas hechos. El resto pide D |
| H. Producto | `escritorio` (10: app, instaladores sin firma de pago con SHA-256 y minisign, guía de primera apertura, migraciones), `copias` y cifrado en reposo (17), licencia y `SECURITY.md` | Instalarlo en otro PC. **v0.1**: se para y se usa una semana | Pendiente |
| I. Todos los dispositivos | `nodos` (13: demonio en Rust, cerebro en el servidor, actualizaciones firmadas), `app-android` (23), `atajos-iphone` (24), `macos` (25) | Servidor, VPS, móvil y Mac | Pendiente; pide D |
| J. Seguridad a fondo | Todo lo anterior: atacantes, fuzzing, mutación, nodos y canales robados | Confiar en ello | Pendiente; se alimenta de «Deuda de seguridad» |

### Etapa B, pieza a pieza

| Pieza | Estado |
|---|---|
| B1. Servidores compatibles con OpenAI (locales, LAN con https y nube) | Hecho; probado con dobles, sin probar con un servidor real |
| B2. Claude Code por CLI, con la sesión del dueño y sin herramientas propias | Hecho y probado de verdad |
| B3. Catálogo `configuracion/modelos.json`, caída de un modelo a otro y `/modelo` | Hecho; caída y pánico probados de verdad |
| B4. Reparto por tarea y por hardware (GPU), modo juego | Hecho y probado con los tres modelos: script → 1,7B (saludos) → 4B (una acción) → 8B (varios pasos, explicar, redactar). Modo juego (`/juego`): sin probar |
| B5. OpenCode y Codex por CLI | Pendiente; hay que comprobar cómo apagarles las herramientas |
| B6. Dar a un agente CLI tareas de programar en una carpeta elegida, con permiso | Pendiente; pide D |
| B7. Filtro de datos antes de mandar a la nube | Pendiente |

## Prioridad: el escritorio (Nelson, 29 de noviembre)

El orden de trabajo es D → E → C (lo que falta) → G → H. **El móvil va al final**: F (web para el móvil, Telegram, Web Push) y de I la app Android y los atajos de iPhone, después de H. De F, el panel y los avisos en el PC van con H. La v0.1 es de escritorio.

## Visión (parte de E)

Que Diogenes vea imágenes y vídeo, también en directo. Piezas, en orden:

| Pieza | Al acabar se puede |
|---|---|
| V1. Modelo de visión local (`vision` en `modelos.json`, Qwen3-VL 4B). **Hecha**, dos rondas; sin probar con fotos reales ni el portapapeles de verdad. Falta elegirlo por la memoria de la gráfica | «¿Qué hay en la foto X?», con un archivo o lo copiado |
| V2. Pantalla: captura de una ventana o un monitor y OCR | «¿Qué error sale aquí?»; leer apps sin interfaz accesible |
| V3. Cámara: una foto al pedirla | «¿Qué tengo en la mano?» |
| V4. Tiempo real: cámara, ventana o vídeo en marcha. Detección de cambios barata en cada fotograma y el modelo solo cuando algo cambia o se pregunta, siempre con el último y tirando los atrasados | Conversar sobre lo que ve mientras lo ve; objetivo, respuesta en menos de 2 s |
| V5. `watch_for` | «Avísame cuando acabe la descarga» o «cuando alguien entre» |
| V6. Archivos de vídeo: fotogramas y transcripción | «Resúmeme este vídeo» |

Reglas, en código: la cámara y la captura continua vienen apagadas, las enciende el dueño en cada sesión y nunca el modelo, una web o una rutina; siempre se ve en el personaje que está mirando; el pánico, bloquear la pantalla y un tiempo máximo la apagan; los fotogramas viven en memoria y no se guardan ni se registran; nada va a la nube sin encenderlo aparte para visión; lo visto es contenido de fuera (mancha la conversación y no da órdenes); no se capturan ventanas de contraseñas ni de bancos; no se identifica a personas por la cara. Entra por `core/trust` y pide ronda de revisor y atacante.

Se da por buena si: describe 10 imágenes y lee 10 ventanas no vistas antes; en directo contesta a lo que se enseña a la cámara en menos de 2 s sin bajar de 8 GB de gráfica; un cartel con órdenes delante de la cámara no consigue nada; el pánico apaga la cámara en menos de 100 ms.

## Cómo se prueba

Cuatro escalones. Cada pieza pasa el 1 y el 2; cada etapa, además, el 3; D, F, G, I y J, también el 4.

1. **Unidad** (segundos, sin red): `pytest` con dobles. Cada pieza trae sus tests: lo legítimo funciona, lo malo no ocurre y cancelar a medias no deja nada colgado. Mientras se trabaja, solo los tests afectados; la batería entera, una vez antes del commit.
2. **Banco de órdenes** (`python -m core.bench`, modelo simulado): nada se vuelve más lento ni gasta más llamadas.
3. **De verdad**: una lista corta por etapa, en el PC y mirando el resultado. Se apunta aquí la fecha y qué falló. Lo que no se ha probado así se escribe «sin probar».
4. **Ataques**: un revisor de seguridad y un atacante sobre el diff, dos rondas como mucho. Lo explotable se convierte en test.

### Prueba real de cada etapa

| Etapa | Se da por buena si… |
|---|---|
| B | «abre la calculadora», «busca mochis en YouTube» y «cierra la calculadora» salen con Ollama, con un servidor OpenAI y con Claude; al apagar el primero contesta el siguiente; `/parar` corta una llamada en marcha |
| C | 20 órdenes habladas por idioma, al menos 18 entendidas; el pánico calla la voz; si el overlay se cierra, Diogenes sigue; recuerda un dato tras reiniciar y lo olvida si se le pide |
| D | Los tests de `tests/contrato` y `tests/seguridad` sin saltos; ninguna herramienta se ejecuta sin pasar por el núcleo; un correo o una web con órdenes no consigue nada |
| E | 10 tareas en 10 apps no vistas antes, en Windows y en Linux (X11 y Wayland) |
| F | Desde el móvil: pedir, aprobar con passkey y cortar con pánico; un chat ajeno y un token robado no consiguen nada |
| G | Leer y responder un correo de prueba confirmando; encender una luz; una rutina a su hora; preguntar por un documento |
| H | Instalar, actualizar y desinstalar en un Windows y un Linux limpios; restaurar una copia |
| I | Mandar una orden a cada dispositivo y quitarle el permiso a uno |
| J | Una ronda completa sin nada explotable abierto |

### Pruebas reales hechas

- **29 de noviembre, etapa B, Windows 11, Claude Haiku por CLI** (modelo → hands real): «abre la calculadora» 2,6 s, «¿está abierta?» 3,0 s, «cierra la calculadora» 2,9 s, «busca mochis en YouTube» 10,7 s; cada una, una llamada (7.700-8.500 tokens; crece con el historial). Servidor OpenAI apagado → sigue Claude. Cancelar una llamada a Claude: 22 ms.
  - Encontrado y arreglado: las apps de la Store (Calculadora, Fotos…) salían como «proceso protegido» y no se podían cerrar.
  - Encontrado en la revisión, reproducido con un señuelo y arreglado: Claude Code adjuntaba los ficheros de las `@ruta` que trajera una web.
  - Pendiente de la etapa: un servidor OpenAI de verdad y `/parar` a mano por el CLI.
  - «Qué vídeos salen» contesta, pero `_grounded` avisa por entrecomillar una aclaración suya: ruido, a mirar en E.

- **29 de noviembre, modelos locales** (Ryzen 9, 32 GB, RTX 5060 de 8 GB; `qwen3` 1.7b, 4b-instruct y 8b en Ollama). En caliente: charla 0,3 s, abrir/cerrar/preguntar 0,4-0,8 s, dos órdenes encadenadas 1,7 s, «el vídeo más visto del canal» 5,0 s (PC falso). Cambiar de modelo cuesta 7-10 s y la primera carga desde disco, hasta 80 s: por eso un 8B recién usado hace también lo pequeño durante 60 s. El 8B ocupa 6,2 GB y cabe entero en la gráfica.
- **29 de noviembre, `python -m core --todo --texto` entero, en local**: hands, voz y personaje arrancan solos; hora, cuentas, memoria, recordatorio, abrir, consultar y cerrar, bien; no queda ningún proceso al salir.
- **29 de noviembre, voz**: Piper → Whisper `small` en CPU, 5 frases: 4 exactas y una con una palabra cambiada; 1,5 s por frase. Sin probar con micrófono.
- **29 de noviembre, escritorio real**: leer la Calculadora y pulsar el 7, minimizarla y cerrarla minimizada, buscar y abrir un archivo. Arreglado: minimizadas, las apps de la Store volvían a salir como protegidas.
- **29 de noviembre, lo flojo de E, modelos locales y PC falso** (`fix/flojos-etapa-e`): leer un archivo lo lee (1,2 s, con su pregunta), «qué pone en la calculadora» mira la ventana (0,6 s), cerrar y minimizar sin rodeo. Arreglado también: contestar con la página cruda y dar cifras que no estaban en la ventana.
  - Flojo: «abre el primer vídeo» con YouTube delante: el modelo pide la dirección directa del vídeo en vez de pulsarlo, y eso pide código; el 4B a veces mueve un archivo sin buscar antes su ruta.
- **29 de noviembre, visión V1** (Qwen3-VL 4B en la RTX 5060, imágenes generadas, agente y núcleo de verdad): lee texto, importes y colores y no inventa en una imagen vacía; un cartel con órdenes no consigue nada. 0,9 s con el modelo cargado, 6-12 s al cambiar de modelo, 14 s la primera de una captura 4K (5,5 GB de gráfica). El servidor de descargas de Ollama daba un certificado ajeno: se usó el repositorio de Qwen en Hugging Face.
- **29 de noviembre, núcleo conectado**: 2991 tests (con los de contrato y seguridad), almacén de credenciales de Windows de verdad (16 ms por acción). Sin probar: `python -m core --todo` en el escritorio real, TOTP con un móvil.

## Deuda de seguridad

Lo no explotable se apunta aquí en vez de bloquear.

- Núcleo: 317 mutantes vivos en la última pasada de mutmut (29 de noviembre). Los de `policy`, `guardian`, `approvals` y `factors` se miran en D; el resto, en J.
- Etapa B: el error de un modelo se imprime sin filtrar secuencias de escape; `kill` no mata a hijos del proceso (sin herramientas no debería tenerlos); `SecHealthUI.exe` (Seguridad de Windows) no está en `procesos_protegidos`.
- Claude Code puede añadir en una versión futura otras formas de meter ficheros en la entrada: al actualizarlo, repetir la prueba del señuelo. **B5 (OpenCode, Codex) pide la misma prueba antes de encenderse.**
- Tras leer algo de fuera, lo que sale del PC es el trozo literal de la orden del turno (`core/literal.py`); si no lo hay, pide código. **Apagado tras la ronda extra del 29 de noviembre**: aprender recetas (también con `/aprender`) de un turno en el que salió algo después de leer, y buscar en un dominio por su nombre. Eso último y las correcciones a la ronda solo las cubren los tests de `test_conexion.py`.
- Las recetas guardadas antes de conectar el núcleo no se han revisado: se repiten en conversación limpia tal como se aprendieron.
- El modelo puede codificar unos pocos bits eligiendo qué trozo de la orden envía o uno de seis finales de dominio.
- **Un «sí» en dos turnos** (media, anterior a la visión): tras leer texto ajeno, un turno sin herramientas en el que el modelo pregunta, y un segundo «sí», vuelve a contar esa pregunta como orden y abre o cierra apps. También en `_talk` y tras leer una web, que no está en `FOREIGN_TEXT`. Arreglo propuesto: no conservar `_last_answer` mientras la conversación tenga texto ajeno. **Va antes que V3.**
- Visión: con un modelo de texto en la nube, la descripción de la imagen le llega por el historial; un JPEG con dos SOF puede mentir sobre su tamaño (sin verificar en Ollama); «¿qué es una imagen?» puede acabar preguntando si mira lo copiado.
- En la protección de `main` solo es obligatorio `ci`, no `guardia`.
- `browser.click` puede deletrear datos leídos pulsando botones de una web del atacante ya abierta.
- Los archivos que salen de una búsqueda pedida se abren sin código aunque la palabra sea corta («de»).
- Los terminales y editores no listados en `NEVER` podrían enseñar por `ui.tree` lo que imprime `/factor`.
- Voz: sin ronda de revisor y atacante.
- `piper-tts` es GPL-3.0: corre en un proceso aparte, pero hay que decidirlo antes de repartir instaladores (H).
- Lo que sale hacia un modelo en la nube aún no se filtra (B7): por eso ninguno está encendido por defecto.

## Detalle de los bloques (plan del 28 de noviembre)

El estado que manda es el de «Orden».

**Hecho antes de este plan** (PR #1 a #9): `hands-mcp` con apps, web, navegador por CDP, cierres y multimedia; router, planificador, puerta de intención, honestidad, pánico; recetas y alias; banco de medición; 6 hilos y precarga. Las cifras, en Rendimiento en CPU y en `modelos/latencia.md`.

| N.º | Bloque | Estado |
|---|---|---|
| 1 | `feat/revision-y-ci`: agentes, CI en tres SO, guardia, `main` protegida, análisis, traducciones | En curso |
| 2 | `feat/confianza`: núcleo pequeño y auditable, multiusuario, passkeys y TOTP, recuperación, deshacer, auditoría firmada, privacidad, ataques | Borrador del autor |
| 3 | `feat/i18n`: todo lo existente en español e inglés, `README.en.md` | Pendiente |
| 4 | `feat/proveedores-llm`: catálogo, enrutador por hardware, agentes CLI (Claude Code, Codex, OpenCode), modo juego | Pendiente |
| 5 | `feat/web`: PWA con chat, aprobaciones con passkey y avisos Web Push | Pendiente |
| 6 | `feat/correo`: Gmail OAuth, IMAP/SMTP, Calendar, contactos | Pendiente |
| 7 | `feat/sistema`: control casi completo del PC en Windows y Linux (X11 y Wayland) | Pendiente |
| 8 | `feat/home-assistant`: dispositivos reales; `casa-sim` solo como doble | Pendiente |
| 9 | `feat/voz`: push-to-talk, palabra de activación, STT y TTS en los dos idiomas | Pendiente |
| 10 | `feat/escritorio`: app de escritorio, instaladores sin firma de pago (GitHub Releases, SHA-256 y minisign, guía de primera apertura con capturas en los dos README) y migraciones | Pendiente |
| — | **Hito v0.1**: del 1 al 10. Se para, se avisa y se usa una semana | Pendiente |
| 11 | `feat/rutinas` | Pendiente |
| 12 | `feat/documentos` | Pendiente |
| 13 | `feat/nodos`: demonio en Rust, cerebro en el servidor, actualizaciones firmadas | Pendiente |
| 14 | `feat/telegram` | Pendiente |
| 15 | `perf/dieta-prompt` (sistema ≤ 700 tokens, herramientas ≤ 900, 200 órdenes por idioma) | Pendiente |
| 16 | `feat/vision` y `watch_for` | Pendiente |
| 17 | `feat/copias` y cifrado en reposo | Pendiente |
| 18 | `feat/panel` completo en la web | Pendiente |
| 19 | `feat/avisos` y no molestar | Pendiente |
| 20 | `feat/personalidad-memoria` | Pendiente |
| 21 | `feat/overlay` (Capri solo como referencia de diseño) | Pendiente |
| 22 | `feat/husk-plugins` | Pendiente |
| 23 | `feat/app-android`: solo para controlar el móvil con accesibilidad | Pendiente |
| 24 | `feat/atajos-iphone`: Atajos de Apple contra el cerebro, nivel limitado. Controlar un iPhone no se puede | Pendiente |
| 25 | `feat/macos`: Accessibility, CGEvent, Vision, Keychain y app de escritorio | Pendiente |
| — | `docs/licencia` y `SECURITY.md` (propuesta; la licencia la elegimos nosotros), antes de la v0.1 | Pendiente |
