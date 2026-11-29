# El núcleo de seguridad, explicado

Todo lo que decide si Diogenes hace algo está en `core/trust`. Es pequeño para que lo puedas leer entero en una tarde, aunque no seas experto. Esta guía es el recorrido. [English version](nucleo.en.md).

> La revisión de este código es automática (agentes y CI). No sustituye a un experto humano en seguridad.

## La idea en una frase

Al modelo de lenguaje se le puede engañar; al código, no. Por eso el modelo solo **propone** y el núcleo **decide**, mirando quién lo pide, de dónde sale cada dato y qué se va a hacer.

## Sigue una acción de principio a fin

Pides: «manda un correo a Ana diciendo que llego tarde».

1. **`identity.py` — ¿quién habla?** El canal (la consola, la web, Telegram…) te autentica y crea un `Origin`: canal, usuario y nodo. Nada de lo que diga un mensaje cambia eso. Aquí está también de quién es cada cosa (una cuenta, un PC) y con quién se comparte.
2. **`provenance.py` — ¿de dónde sale cada dato?** Lo de fuera (un correo, una web) no llega al modelo: se guarda y el modelo recibe una etiqueta, `@correo1`. Si luego usa esa etiqueta como destinatario, el núcleo sabe que el destinatario lo puso otra persona. Si el modelo ha visto algo de fuera, solo se fía de lo que tú escribiste tal cual.
3. **`policy.py` — ¿qué nivel tiene?** LIBRE, DIRECTO, CONFIRMA o PROHIBIDO, según una tabla (`configuracion/politicas.json`) con un suelo en código que la tabla no puede bajar. Lo desconocido es CONFIRMA. Un dato externo en un argumento delicado, un destinatario nuevo o un adjunto suben el nivel. Nada lo baja.
4. **`inspect.py` — ¿huele mal?** Reconoce rutas con claves, órdenes que se esconden y secretos, también codificados. Es una red: solo puede subir el nivel.
5. **`lock.py` y `limits.py` — ¿toca?** Si has bloqueado, o si algo se repite demasiado, se para.
6. **`approvals.py` y `factors.py` — ¿de verdad eres tú?** Lo de CONFIRMA crea un token de un solo uso atado a esa acción exacta. Hace falta tu segundo factor: una passkey (cuyo reto es el hash de la acción) o tu código TOTP más un Sí. El de otro usuario no vale.
7. **`guardian.py` — la puerta.** Junta todo lo anterior. Si la respuesta es sí, da un recibo de un solo uso que caduca en un minuto, y `perform` es la única forma de ejecutar: sin recibo, o con el de otra acción, no pasa nada.
8. **`audit.py` — ¿qué quedó escrito?** Una línea por decisión, encadenada y firmada. Si alguien cambia, borra o recorta el registro, se nota. No guarda textos ni secretos.

`secrets.py` solo dice qué forma tiene el sitio donde se guardan las claves.

## Qué comprobar si lo revisas

- Que no hay forma de llamar a una herramienta sin `perform`.
- Que cada `except` acaba en «no».
- Que nada baja un nivel: busca `max(` en `policy.py`.
- Que un token, un código, una firma y un recibo valen una sola vez.
- Que todo lleva el usuario, y que siempre es el de la conversación.

## Qué no puede hacer

- Contra un programa malicioso que ya corre con tu misma cuenta de Windows o Linux no hay defensa completa.
- `inspect.py` no reconoce todas las órdenes peligrosas posibles: por eso los comandos piden segundo factor siempre.
- Los canales laterales (qué herramienta se llama, cuánto tarda, si falla) no se cierran del todo.
