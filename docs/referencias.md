# Referencias y personaje

## Referencias

Solo repos oficiales, clonados fuera del repo y solo para leer: no se ejecuta nada suyo. Licencia permisiva: se puede adaptar, y lo traducido va a `THIRD_PARTY_NOTICES.md`. Sin licencia, no comercial o copyleft incompatible: solo ideas. Nunca se adopta su modelo de seguridad tal cual.

| Proyecto | Repo oficial | Licencia | Qué tomamos | Bloque | Estado |
|---|---|---|---|---|---|
| OpenClaw | github.com/openclaw/openclaw | MIT | Canales, habilidades, emparejamiento, sesiones; sus ataques publicados, a tests | 2, 13, 14, 22 | Leído; ataques recogidos |
| NanoClaw (NanoCo) | github.com/nanocoai/nanoclaw | MIT | Lo no montado no existe; abrir rutas por descriptor sin seguir enlaces; credenciales fuera del agente | 2, 4, 17 | Seguridad leída |
| IronClaw (NEAR AI) | github.com/nearai/ironclaw | Apache-2.0 | Credenciales que inyecta el anfitrión tras validar el destino (y cada redirección); entorno de procesos en lista blanca; entradas acotadas antes de transformarlas | 2, 22 | Seguridad leída |
| ZeroClaw | github.com/zeroclaw-labs/zeroclaw | Apache-2.0 | Recibo HMAC por herramienta → auditoría con firma; sandbox del SO | 2, 7, 13 | Seguridad leída |
| Hermes Agent (Nous Research) | github.com/NousResearch/hermes-agent | MIT | Decir qué capa es frontera y cuál solo ayuda; versiones de recetas | 2, 15 | Seguridad leída |
| Moltis | github.com/moltis-org/moltis | MIT | Passkeys para la web; confianza por procedencia y reaprobación si cambia un plugin | 5, 9, 13 | Seguridad leída |
| OpenFang | github.com/RightNow-AI/openfang | Apache-2.0 | Permisos por capacidad, cadena de hash en la auditoría | 11, 18 | Índice leído |
| nanobot (HKUDS) | github.com/HKUDS/nanobot | MIT | Guardas contra SSRF en un solo sitio; proveedores locales | 4 | Seguridad leída |
| PicoClaw (Sipeed) | github.com/sipeed/picoclaw | MIT | Huella mínima (Raspberry Pi) | 13 | Pendiente |
| Agent Zero | github.com/agent0ai/agent-zero | MIT (GitHub no la reconoce) | Espacio aislado para agentes CLI | 4 | Pendiente |
| CaMeL (Google DeepMind) | arXiv 2503.18813; github.com/google-research/camel-prompt-injection | por comprobar | Procedencia **y lectores** por valor; el lector solo devuelve su esquema más «me falta información»; sin mensajes libres hacia el planificador; los errores que dependen de datos se ocultan | 2 | Artículo leído |

Descartado: de OpenClaw, la confianza en localhost y las autoaprobaciones; de Hermes, que la aprobación no sea frontera (aquí lo es, porque está en código y fuera del modelo); de ZeroClaw, el recibo con clave efímera que ve el modelo y la autonomía «Full»; de OpenFang y Moltis, los escáneres de inyección como defensa (aquí, solo capa extra). Limitación heredada de CaMeL: los canales laterales (qué herramienta se llama, si hay error, cuánto tarda) no se cierran del todo.

## Personaje (opcional, bloques 20 y 21)

Inspiración: un compañero de escritorio que reacciona a lo que hace el agente. Para Diogenes, sin copiar a ningún personaje existente, con estética propia (el filósofo cínico de la tinaja, la lámpara):

- Flota en una esquina. Muestra un rótulo con la acción actual (`ABRE Spotify`, `BUSCA "mochis"`) y cuenta los segundos cuando el modelo tarda.
- Cuando necesita confirmación, va junto al ratón y señala la pregunta.
- Cuando falla algo, muestra la línea de error que importa.
- Cuando termina, hace una pequeña celebración y resume (`4 acciones · 12 s`).
- Personalidad del prompt: cínico, seco y con humor, fiel al Diógenes histórico. Nunca servil.

Todo el overlay es opcional y se desactiva desde la bandeja del sistema.
