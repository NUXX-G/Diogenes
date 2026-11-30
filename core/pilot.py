"""El piloto: consigue un objetivo en el ordenador como lo haría una persona. Mira, decide UN paso, lo da, comprueba y repite.

No sabe de ninguna app ni de ningún sistema: `Body` es el cuerpo (Windows, Linux o un doble) y `Brain` el modelo que decide.
El modelo propone; qué se puede hacer lo decide este código (`Rules`), igual con cualquier modelo.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Protocol

from hands.apps.models import normalize

KINDS = (
    "pulsa",
    "elige",
    "escribe",
    "tecla",
    "baja",
    "sube",
    "espera",
    "abre",
    "mira",
    "hecho",
    "imposible",
    "pregunta",
)
MAX_STEPS, MAX_SECONDS = 40, 600.0
MAX_BATCH = 8
STUCK, GIVE_UP = 2, 6  # sin cambios seguidos: se avisa y se cambia de método; después se deja
# Siempre preguntan, estén donde estén. Pagar y las contraseñas no se preguntan: no se hacen.
ASK = (
    *(
        "borrar",
        "eliminar",
        "delete",
        "remove",
        "vaciar",
        "formatear",
        "desinstalar",
        "uninstall",
        "instalar",
        "install",
    ),
    *("enviar", "send", "publicar", "post", "publish", "tuitear", "responder", "reply", "descargar", "download"),
    *(
        "restablecer",
        "reset",
        "sobrescribir",
        "overwrite",
        "no guardar",
        "don t save",
        "descartar",
        "discard",
        "cerrar sesion",
    ),
    *("apagar", "reiniciar", "shut down", "restart"),
)
NEVER = (
    "pagar",
    "comprar",
    "tramitar pedido",
    "pay",
    "buy",
    "checkout",
    "place order",
    "confirmar pago",
    "suscribirse",
    "donar",
)
STATES = ("marcado", "seleccionado", "desplegado")
ROLES = (
    "button",
    "textbox",
    "link",
    "menuitem",
    "tab",
    "option",
    "checkbox",
    "radio",
    "combobox",
    "treeitem",
    "slider",
    "text",
    "control",
    "textos",
)
KEYS_ASK = frozenset({"alt+f4", "delete", "shift+delete", "ctrl+w", "ctrl+shift+w", "ctrl+enter"})
KEYS_NEVER = frozenset({"win+r", "win+x", "ctrl+alt+delete", "win+l"})


@dataclass(frozen=True)
class Control:
    id: int
    name: str
    role: str = "button"
    value: str = ""
    secret: bool = False
    state: str = ""  # marcado, sin marcar, seleccionado, desplegado, con el foco…
    box: tuple[float, float, float, float] | None = None  # izquierda, arriba, derecha, abajo; 0..1 de la ventana


@dataclass(frozen=True)
class View:
    """Lo que se ve: la ventana de delante, sus controles si los da, y una imagen que solo vive en memoria."""

    title: str
    app: str = ""
    controls: tuple[Control, ...] = ()
    texts: tuple[str, ...] = ()
    image: bytes | None = None
    mark: str = ""  # cambia si cambia algo a la vista
    protected: bool = False


@dataclass(frozen=True)
class Move:
    kind: str
    target: str = ""  # el nombre del control, o qué hay que pulsar si no hay controles
    text: str = ""
    why: str = ""
    id: int = 0
    point: tuple[float, float] | None = None  # 0..1 de la ventana, cuando se señala con la vista


@dataclass
class Past:
    move: Move
    result: str
    changed: bool


@dataclass
class Outcome:
    done: bool
    message: str
    steps: list[Past] = field(default_factory=list)
    seconds: float = 0.0


class Stopped(Exception):
    """El dueño ha cogido el ratón o el teclado."""


class Body(Protocol):
    async def look(self, *, image: bool) -> View: ...
    async def click(self, view: View, move: Move) -> str: ...
    async def type(self, view: View, move: Move) -> str: ...
    async def pick(self, view: View, move: Move) -> str: ...
    async def key(self, combo: str) -> str: ...
    async def scroll(self, down: bool) -> str: ...
    async def open(self, name: str) -> str: ...
    def owner_active(self) -> bool: ...


class Brain(Protocol):
    async def next(self, goal: str, view: View, past: list[Past], note: str) -> list[Move]: ...
    async def point(self, view: View, target: str) -> tuple[float, float] | None: ...
    async def check(
        self, goal: str, view: View, first: str
    ) -> tuple[str, str] | None: ...  # (qué se ve, la prueba citada)


Ask = Callable[[str], Awaitable[bool]]


def _under(view: View, point: tuple[float, float]) -> Control | None:
    x, y = point
    hit = [(c, c.box) for c in view.controls if c.box and c.box[0] <= x <= c.box[2] and c.box[1] <= y <= c.box[3]]
    return min(hit, key=lambda h: (h[1][2] - h[1][0]) * (h[1][3] - h[1][1]))[0] if hit else None


def _says(text: str, words: tuple[str, ...]) -> str | None:
    padded = f" {normalize(text)} "
    return next((w for w in words if f" {w} " in padded), None)


def backed(proof: str, view: View) -> bool:
    """¿Está de verdad en la pantalla lo que se cita como prueba? Sin lista ni textos (un juego) no se puede saber: vale la vista."""
    if not view.controls and not view.texts:
        return True
    wanted = normalize(proof)
    parts = [*view.texts, view.title]
    parts += [f"{c.name} {t}" for c in view.controls for t in (c.value, c.state) if t] + [c.name for c in view.controls]
    seen = [n for p in parts if (n := normalize(p))]
    if any(f" {wanted} " in f" {s} " for s in seen) and wanted:
        return True
    # cita varias cosas juntas o con su adorno («- Texto [button] (marcado)»): todas sus palabras tienen que estar en la pantalla, y
    # tiene que haber copiado entero al menos un elemento
    known = set(" ".join([*seen, *ROLES]).split())
    whole = any(len(s) > 1 and f" {s} " in f" {wanted} " for s in seen)
    return whole and bool(wanted) and set(wanted.split()) <= known


class Rules:
    """Qué se puede. Devuelve "" (adelante), "pregunta: …" o "no: …"."""

    def __init__(self, untouchable: tuple[str, ...] = ()) -> None:
        self._untouchable = tuple(a.casefold() for a in untouchable)  # apps que no se tocan en ningún caso

    def check(self, view: View, move: Move) -> str:
        if move.kind in ("mira", "espera", "hecho", "imposible", "pregunta", "abre"):
            return ""
        app = view.app.casefold().removesuffix(".exe")
        if app and any(app == a.removesuffix(".exe") for a in self._untouchable):
            return f"no: {view.app} no se toca"
        if view.protected:
            return f"no: «{view.title[:40]}» es una ventana protegida"
        control = next((c for c in view.controls if c.id == move.id), None)
        if control is not None and control.secret and move.kind == "escribe":
            return "no: es un campo de contraseña; eso lo escribes tú"
        combo = move.text.casefold().replace(" ", "")
        if move.kind == "tecla":
            if combo in KEYS_NEVER:
                return f"no: la tecla {combo} no la uso"
            return f"pregunta: pulsar {combo} en «{view.title[:40]}»" if combo in KEYS_ASK else ""
        label = control.name if control is not None else move.target
        if move.kind in ("pulsa", "elige"):
            label = f"{label} {move.text}" if move.kind == "elige" else label
            if word := _says(label, NEVER):
                return f"no: «{label[:40]}» es de {word}; eso lo haces tú"
            if _says(label, ASK):
                return f"pregunta: pulsar «{label[:60]}» en «{view.title[:40]}»"
        return ""


class Pilot:
    def __init__(
        self,
        body: Body,
        brain: Brain,
        *,
        rules: Rules | None = None,
        ask: Ask | None = None,
        on_step: Callable[[Past], None] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        max_steps: int = MAX_STEPS,
        max_seconds: float = MAX_SECONDS,
    ) -> None:
        self._body, self._brain, self._rules, self._ask = body, brain, rules or Rules(), ask
        self._on_step, self._sleep = on_step, sleep
        self._max_steps, self._max_seconds = max_steps, max_seconds

    async def run(self, goal: str) -> Outcome:
        started = time.monotonic()
        past: list[Past] = []

        def end(done: bool, message: str) -> Outcome:
            return Outcome(done, message, past, time.monotonic() - started)

        try:
            return await self._drive(goal, past, end, started)
        except Stopped:
            return end(False, "He parado: has cogido el ratón o el teclado.")

    async def _drive(self, goal: str, past: list[Past], end: Callable[[bool, str], Outcome], started: float) -> Outcome:
        still, doubts, waits, looked, note = 0, 0, 0, 0, ""
        first: str | None = None
        for _ in range(self._max_steps):
            if time.monotonic() - started > self._max_seconds:
                return end(False, f"Se me acaba el tiempo. {_summary(past)}")
            await self._sleep(0)  # punto de corte para el pánico en cada vuelta
            self._hold()
            view = await self._body.look(image=still >= STUCK or getattr(self._brain, "wants_image", False))
            if not view.controls and view.image is None:  # un juego, un vídeo: no hay lista, solo la vista
                view = await self._body.look(image=True)
            first = view.mark if first is None else first
            # antes de pensar más pasos: ¿ya está? Si no se mira, sigue pulsando y estropea lo conseguido
            if past and past[-1].changed and past[-1].move.kind != "abre" and len(past) != looked:
                looked = len(past)
                if (seen := await self._done(goal, first)) is not None:
                    return end(True, seen)
            batch = (await self._brain.next(goal, view, past, note))[:MAX_BATCH] or [Move("mira")]
            note = ""
            for n, raw in enumerate(batch):
                if n:  # la tanda se decidió con la ventana de antes: si ya es otra, o el control no está, se vuelve a pensar
                    self._hold()
                    before, view = view, await self._body.look(image=False)
                    if (view.title, view.app) != (before.title, before.app):
                        note = f"Ahora la ventana es «{view.title[:40]}»."
                        break
                move = self._fit(view, raw)
                if move.kind == "pregunta":
                    return end(False, move.text or move.why or "¿Qué quieres que haga?")
                if move.kind == "imposible" and past:
                    seen = await self._done(goal, first)
                    if seen is not None:
                        return end(True, seen or move.text)  # se ha liado al decirlo, pero se ve conseguido
                if move.kind == "imposible":
                    return end(False, f"No puedo: {move.text or move.why}. {_summary(past)}")
                if move.kind == "hecho":
                    # no se afirma lo que no se ve: lo confirma otra mirada, con imagen y sin saber qué se ha hecho
                    if (seen := await self._done(goal, first)) is not None:
                        return end(True, seen)
                    doubts += 1
                    if doubts > 2:
                        return end(
                            False, f"Creo que lo he hecho, pero no consigo verlo en la pantalla. {_summary(past)}"
                        )
                    note = "En la pantalla NO se ve que el objetivo esté conseguido. Sigue, o di «imposible»."
                    break
                if (problem := self._unfit(view, move)) is not None:
                    past.append(Past(move, problem, False))
                    note, still = problem, still + 1
                    break
                if (verdict := self._rules.check(view, move)).startswith("no:"):
                    return end(False, f"Me paro: {verdict[3:].strip()}.")
                if verdict and not (self._ask is not None and await self._ask(verdict.partition(": ")[2])):
                    return end(False, f"No lo he hecho: no has confirmado {verdict.partition(': ')[2]}.")
                done = await self._act(view, move)
                after = await self._body.look(image=False)
                changed = after.mark != view.mark
                past.append(Past(move, done, changed))
                if self._on_step:
                    self._on_step(past[-1])
                if changed or move.kind in ("espera", "mira"):
                    still = 0 if changed else still
                    waits = 0 if changed else waits + 1
                    if waits >= GIVE_UP:
                        return end(False, f"Llevo mucho mirando sin avanzar. {_summary(past)}")
                    continue
                still += 1
                if still < STUCK:  # uno suelto no dice nada: pulsar otro 5 cuando ya se ve un 5 no cambia lo que se ve
                    continue
                note = f"«{move.kind} {move.target or move.text}» no ha cambiado nada a la vista. No lo repitas igual: prueba otra cosa."
                break
            if still >= GIVE_UP:
                return end(False, f"Llevo {still} pasos sin que cambie nada, así que paro. {_summary(past)}")
            if len(past) >= self._max_steps:
                break
        return end(False, f"He llegado al límite de pasos. {_summary(past)}")

    async def _done(self, goal: str, first: str | None) -> str | None:
        """¿Se ve conseguido? El modelo tiene que citar la prueba y el código comprueba que está en la pantalla."""
        view = await self._body.look(image=True)
        found = await self._brain.check(goal, view, first or "")
        if found is None or not backed(found[1], view):
            return None
        # sin haber cambiado nada, solo vale si la prueba es un estado («marcado»): que el menú exista no es que esté abierto
        if view.controls and view.mark == first and not any(w in normalize(found[1]) for w in STATES):
            return None
        return found[0]

    def _hold(self) -> None:
        if self._body.owner_active():
            raise Stopped

    @staticmethod
    def _fit(view: View, move: Move) -> Move:
        """Lo que dice el modelo, llevado a algo que existe: el control exacto o el único que lo contiene."""
        if (
            move.point is not None and not move.id
        ):  # señalado con la vista: valen las reglas del control que haya debajo
            under = _under(view, move.point)
            return replace(move, id=under.id, target=under.name) if under is not None else move
        target = move.target
        if move.kind == "tecla" and move.text and any(normalize(c.name) == normalize(move.text) for c in view.controls):
            move, target = Move("pulsa", move.text, "", move.why), move.text  # «tecla: Cinco» es pulsar el Cinco
        if move.kind not in ("pulsa", "elige", "escribe") or not target:
            return move
        wanted = normalize(target)
        found = [c for c in view.controls if normalize(c.name) == wanted]
        if not found and wanted:
            found = [c for c in view.controls if f" {wanted} " in f" {normalize(c.name)} "]
            found = found if len(found) == 1 else []
        if found and move.kind == "escribe" and found[0].role not in ("textbox", "combobox", "slider"):
            return (
                Move("escribe", "", move.text, move.why)
                if move.text
                else Move("pulsa", target, "", move.why, found[0].id)
            )
        return Move(move.kind, target, move.text, move.why, found[0].id, None) if found else move

    @staticmethod
    def _unfit(view: View, move: Move) -> str | None:
        if move.kind not in KINDS:
            return f"«{move.kind}» no es una acción."
        if move.kind == "escribe" and not move.target:
            return None  # se teclea en lo que tenga el foco, como haría una persona
        if move.kind == "elige" and not move.id:
            return f"No hay ningún desplegable «{move.target[:40]}»."
        if move.point is not None:
            return None
        if move.kind in ("pulsa", "escribe") and not move.id and view.controls and view.image is None:
            return f"No hay ningún control que se llame «{move.target[:40]}» en esta ventana."
        return None

    async def _act(self, view: View, move: Move) -> str:
        if move.kind in ("pulsa", "escribe") and not move.id and move.target and move.point is None:
            point = await self._brain.point(view, move.target)
            if point is None or not (0 <= point[0] <= 1 and 0 <= point[1] <= 1):
                return f"No veo «{move.target[:40]}»."
            move = Move(move.kind, move.target, move.text, move.why, 0, point)
        self._hold()  # entre decidir y actuar ha podido coger el ratón
        match move.kind:
            case "pulsa":
                return await self._body.click(view, move)
            case "escribe":
                return await self._body.type(view, move)
            case "elige":
                return await self._body.pick(view, move)
            case "tecla":
                return await self._body.key(move.text)
            case "baja" | "sube":
                return await self._body.scroll(move.kind == "baja")
            case "abre":
                return await self._body.open(move.target or move.text)
            case "espera":
                await self._sleep(2)
                return "He esperado."
        return "He mirado."


def _summary(past: list[Past]) -> str:
    did = [f"{p.move.kind} {p.move.target or p.move.text}".strip() for p in past if p.changed]
    return f"Hasta ahora: {'; '.join(did[-6:])}." if did else "No he llegado a cambiar nada."
