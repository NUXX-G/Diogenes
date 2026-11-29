"""Lo que un script contesta mejor que cualquier modelo: hora, fecha, cuentas, batería y disco."""

from __future__ import annotations

import ast
import operator
import re
import shutil
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from hands.apps.models import normalize

DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MONTHS = (
    ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
)  # fmt: skip

_PREFIX = r"(?:oye )?(?:diogenes )?(?:dime )?"
_HOUR = re.compile(_PREFIX + r"(?:que hora es|la hora|que hora tienes|what time is it)(?: diogenes)?")
_DATE = re.compile(_PREFIX + r"(?:que dia es(?: hoy)?|que fecha es(?: hoy)?|a que (?:dia )?estamos|what day is it)")
_BATTERY = re.compile(_PREFIX + r"(?:cuanta bateria (?:tengo|queda|me queda)|como va la bateria|la bateria)")
_DISK = re.compile(_PREFIX + r"(?:cuanto (?:espacio|disco) (?:tengo|queda|me queda)(?: libre)?(?: en (?:el )?disco)?)")
_SUM = re.compile(r"^(?:oye |diogenes,? )*(?:cu[aá]nto (?:es|son|da)|calcula|what is)\s+(.+?)\s*\??$", re.IGNORECASE)
_PERCENT = re.compile(r"([\d.,]+)\s*(?:%|por ciento)\s*(?:de|of)\s*([\d.,]+)", re.IGNORECASE)
_WORDS = (
    (r"\bmultiplicado por\b|\bpor\b|\btimes\b|[x×](?=\s*[\d(])", "*"),
    (r"\bdividido (?:entre|por)\b|\bentre\b|\bdivided by\b|÷", "/"),
    (r"\bm[aá]s\b|\bplus\b", "+"),
    (r"\bmenos\b|\bminus\b", "-"),
    (r"\belevado a\b|\^", "**"),
)
_OPS: dict[type, Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}


def _value(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return -_value(node.operand) if isinstance(node.op, ast.USub) else _value(node.operand)
    if isinstance(node, ast.BinOp):
        a, b = _value(node.left), _value(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(a) > 1e6 or abs(b) > 64:
                raise ValueError("demasiado grande")
            return a**b
        return _OPS[type(node.op)](a, b)
    raise ValueError("no es una cuenta")


def calculate(text: str) -> str | None:
    """El resultado de una cuenta escrita o dicha, o None si no lo es."""
    expr = _PERCENT.sub(r"(\1/100*\2)", text.lower())
    for pattern, symbol in _WORDS:
        expr = re.sub(pattern, symbol, expr)
    expr = re.sub(r"(?<=\d),(?=\d)", ".", expr).strip()
    if len(expr) > 100 or not re.fullmatch(r"[\d\s.+\-*/%()]+", expr) or not re.search(r"\d\s*[-+*/%(]", expr):
        return None
    try:
        result = _value(ast.parse(expr, mode="eval").body)
        if isinstance(result, complex):
            return None
        shown = f"{result:.10g}" if abs(result) < 1e15 else f"{result:.6g}"
    except ZeroDivisionError:
        return "Entre cero no se divide, ni siquiera yo."
    except (ValueError, KeyError, SyntaxError, OverflowError, RecursionError):
        return None
    return f"{shown.replace('.', ',')}."


def _battery() -> str:
    if sys.platform != "win32":
        return "No sé leer la batería en este sistema."
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [
            ("ac", ctypes.c_byte),
            ("flag", ctypes.c_ubyte),
            ("percent", ctypes.c_ubyte),
            ("saver", ctypes.c_byte),
            ("left", ctypes.c_ulong),
            ("full", ctypes.c_ulong),
        ]

    status = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)) or status.percent > 100:
        return "Este equipo no tiene batería o no la enseña."
    return f"Queda un {status.percent} % de batería{', enchufado' if status.ac == 1 else ''}."


def answer(line: str, now: Callable[[], datetime] = datetime.now) -> str | None:
    """La respuesta, o None si la frase entera no es una de estas preguntas."""
    words = normalize(line)
    moment = now()
    if _HOUR.fullmatch(words):
        return f"Son las {moment:%H:%M}."
    if _DATE.fullmatch(words):
        return f"Es {DAYS[moment.weekday()]}, {moment.day} de {MONTHS[moment.month - 1]} de {moment.year}."
    if _BATTERY.fullmatch(words):
        return _battery()
    if _DISK.fullmatch(words):
        disk = shutil.disk_usage(Path.home())
        return f"Quedan {disk.free / 1e9:.0f} GB libres de {disk.total / 1e9:.0f} GB."
    found = _SUM.match(line.strip(" ¿?¡!"))
    return calculate(found.group(1)) if found else None
