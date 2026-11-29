"""Cuánto modelo necesita una petición. Se decide en código y sin modelo, en menos de un milisegundo.

- PEQUENO (1-2B): saludar, agradecer, un chiste. Sin herramientas y con un prompt mínimo.
- MEDIO (4B): una acción suelta.
- GRANDE (8B): varios pasos, moverse por una web, explicar o redactar; y lo que al mediano se le atraganta.

Ante la duda, una acción: la charla no tiene herramientas, y una orden tratada como charla no se cumpliría.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.intent import IntentGate
from hands.apps.models import normalize

PEQUENO, MEDIO, GRANDE = "pequeno", "medio", "grande"
LEVELS = (PEQUENO, MEDIO, GRANDE)
ESCALATE_STEPS = 3  # con tantos pasos en un turno ya no es una acción suelta

_SMALL_TALK = re.compile(
    r"(?:(?:oye |eh )?(?:diogenes )?(?:hola|buenas|buenos dias|buenas tardes|buenas noches|hey|que tal|como estas|"
    r"como te va|que pasa|gracias|muchas gracias|mil gracias|adios|hasta luego|hasta manana|quien eres|como te llamas|"
    r"que puedes hacer|que sabes hacer|cuentame un chiste|dime un chiste|un chiste|di algo|genial|perfecto|vale gracias|"
    r"eres (?:un )?\w+|te quiero|me aburro|hello|hi|good morning|good night|thanks|thank you|who are you|how are you|"
    r"tell me a joke|what can you do)(?: diogenes)?\s*)+"
)
_TALK = re.compile(
    r"(?:oye |diogenes )*(?:que es|que son|que significa|que fue|quien es|quien fue|quienes fueron|por que|como funciona|"
    r"como se hace|como se dice|cual es la diferencia|explica\w*|cuentame|hablame|dime (?:un|una|por que|como)|redacta\w*|"
    r"escribeme|escribe (?:un|una)|inventa\w*|traduce\w*|resume\w*|dame ideas|que opinas|que me recomiendas|"
    r"what is|what are|who is|who was|why|how does|explain|tell me about|write me|write a|translate|summarize)\b.*"
)
# Hablan de algo que hay que mirar o tocar en el PC: no es charla.
_POINTS_AT_PC = re.compile(
    r"\b(?:esta|este|esto|esa|ese|eso|aqui|ahi|pantalla|pagina|ventana|pestana|web|abierto|abierta|abiertos|abiertas|"
    r"sonando|suena|portapapeles|archivo|archivos|carpeta|descargas|escritorio|this|screen|page|window|playing|"
    r"clipboard|file|folder|resultado|resultados|video|videos|producto|productos|articulo|canal|precio|result)\b|\ben (?:el|la|mi) \w+\b"
)
_HARD = re.compile(
    r"\b(?:mas (?:visto|vista|barato|barata|reciente|nuevo|nueva|caro|popular|valorado|votado)|ultimo|ultima|mejor|"
    r"primer|primero|primera|compara\w*|ordena\w*|filtra\w*|rellena\w*|canal|pestana|boton|clic|click|pulsa\w*|"
    r"cheapest|latest|most|best|compare|sort|fill)\b"
)


@dataclass(frozen=True)
class Need:
    level: str
    talk: bool = False  # no necesita herramientas


def classify(text: str, gate: IntentGate, *, media: bool = False) -> Need:
    words = normalize(text)
    if _SMALL_TALK.fullmatch(words):
        return Need(PEQUENO, talk=True)
    looks_at_pc = media or gate.asking_state(text) or _POINTS_AT_PC.search(words)
    if _TALK.fullmatch(words) and not looks_at_pc and gate.site_request(text) is None:
        return Need(GRANDE, talk=True)
    # con una web abierta, solo lo que se refiere a ella necesita al grande: cambiar de modelo cuesta 6-10 s
    about_page = gate.in_web and not media and (_POINTS_AT_PC.search(words) or len(words.split()) <= 2)
    plain = re.match(
        r"(?:abre|abreme|cierra|cierralo|minimiza|maximiza|pon|ponme|busca|buscame|apaga|sube|baja)\b", words
    )
    if (about_page and not plain) or gate.is_compound(text) or _HARD.search(words) and not gate.video_request(text):
        return Need(GRANDE)
    return Need(MEDIO)


CHAT_PROMPT = """Eres Diogenes, un asistente que vive en el ordenador del usuario: cínico, seco y con humor, como el \
filósofo de la tinaja, pero útil y nunca servil. Contesta en el idioma del usuario y en pocas palabras salvo que te \
pidan extenderte. Ahora solo estás hablando: no has abierto, cerrado, buscado ni comprobado nada, y no digas lo \
contrario. Puedes abrir y cerrar apps, buscar en webs, controlar la música y las ventanas, recordar cosas y avisar a una \
hora si te lo piden. Si no sabes algo, dilo."""
