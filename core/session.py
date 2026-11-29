"""Sesión de trabajo: una tarea del agente a la vez, una cola detrás y el botón del pánico por encima.

La lectura de órdenes y la tarea en curso van en paralelo, así que `/parar` y el atajo global funcionan a mitad de un
bucle o esperando al modelo. `panic` es síncrono, no espera a nada y se llama siempre desde el hilo del bucle de eventos
(el atajo global entra con `call_soon_threadsafe`).
"""

from __future__ import annotations

import asyncio
import logging
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from core.agent import TOOL_LABELS, Agent, AgentResult
from core.llm.base import LLMError
from core.metrics import MetricsLog, describe
from core.trust.identity import Channel

log = logging.getLogger(__name__)

CLOSING = ("apps.close", "apps.force_close")
MAX_SHOWN = 300
HIDDEN = frozenset("\u115f\u1160\u3164\uffa0\u2800\u180e\u00ad")
SALIR = frozenset({"salir", "exit", "quit"})
PARAR = "/parar"
PARAR_ALIAS = frozenset({PARAR, "/para"})  # "/para" es el mismo botón: se escribe a menudo
NUEVO = "/nuevo"
AFIRMA = frozenset({"s", "si", "sí", "y", "yes"})
RELEASE_TIMEOUT_SECONDS = 5.0


def visible(value: object) -> str:
    """Un valor para enseñarlo antes de aprobarlo: lo que no se ve se marca, y lo larguísimo se dice cuánto es."""
    text = str(value)

    def shown(c: str) -> str:
        hidden = unicodedata.category(c) in ("Mn", "Me", "Cf", "Cc", "Co", "Cs", "Zl", "Zp") or c in HIDDEN
        return "▯" if hidden else c

    cut = text if len(text) <= MAX_SHOWN else f"{text[:MAX_SHOWN]}… ({len(text)} caracteres en total)"
    return "".join(shown(c) for c in unicodedata.normalize("NFC", cut))


def confirmation_text(tool: str, args: dict[str, Any]) -> str:
    """La pregunta de la ⚠: qué se va a hacer y con qué, entero. Solo al cerrar una app se enseñan la app y sus ventanas
    reales en vez de los argumentos, porque ahí los ha puesto el código."""
    label = TOOL_LABELS.get(tool, tool)
    if args.get("app") and tool in CLOSING:
        ventanas = f" — ventanas: {visible(args['ventanas'])}" if args.get("ventanas") else ""
        motivo = f" ({visible(args['motivo'])})" if args.get("motivo") else ""
        return f"¿Confirmas {label}: {visible(args['app'])}{ventanas}{motivo}?"
    shown = ", ".join(
        f"{visible(k)}: {visible(v)}"
        for k, v in args.items()
        if v not in ("", None) and (k != "id" or tool not in CLOSING)
    )
    return f"Confirmar {label} ({tool}): {shown or 'sin datos'}."


class Unattended(str):
    """Una orden que se ejecuta sola (rutina): no hay nadie delante para confirmar."""


class Spoken(str):
    """Una orden oída por el micrófono."""


def channel_of(line: str) -> Channel:
    if isinstance(line, Unattended):
        return Channel.ROUTINE
    return Channel.LOCAL_VOICE if isinstance(line, Spoken) else Channel.LOCAL_TEXT


class Session:
    def __init__(
        self,
        write: Callable[[str], None],
        release: Callable[[], Awaitable[Any]] | None = None,
        *,
        metrics: MetricsLog | None = None,
        show_metrics: bool = False,
        commands: Sequence[Callable[[str], str | None]] = (),
        on_answer: Callable[[str], None] | None = None,
        on_state: Callable[[str, str], None] | None = None,
        on_turn: Callable[[Channel, str], None] | None = None,
        on_reset: Callable[[], None] | None = None,
        on_panic: Callable[[], None] | None = None,
        private: Callable[[str], Awaitable[str | None]] | None = None,
        is_private: Callable[[str], bool] = lambda _line: False,
        console: bool = True,
    ) -> None:
        self._on_turn = on_turn  # de quién viene cada orden, para el núcleo de seguridad
        self._on_reset = on_reset
        self._on_panic = on_panic
        self._private = private  # comandos de seguridad: solo desde la consola, y su respuesta no se dice en voz alta
        self._is_private = is_private  # lo que nunca puede llegar al modelo, venga de donde venga
        self._console = console
        self._code: asyncio.Future[str] | None = None
        self._write = write
        self._metrics = metrics  # una línea JSON por turno en logs/
        self._show_metrics = show_metrics  # y otra legible en la consola
        self._on_answer = on_answer  # la respuesta, para decirla en voz alta
        self._on_state = on_state or (lambda _state, _text: None)  # qué está pasando, para el overlay
        self._unattended = False
        self._commands = tuple(commands)  # comandos que no son del agente (p. ej. /modelo)
        self._release = release  # suelta lo que retenga hands (el navegador), sin cerrar ventanas
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._current: asyncio.Task[AgentResult] | None = None
        self._answer: asyncio.Future[bool] | None = None
        self._releasing: set[asyncio.Task[None]] = set()

    @property
    def busy(self) -> bool:
        return self._current is not None and not self._current.done()

    async def confirm(self, tool: str, args: dict[str, Any]) -> bool:
        """La siguiente línea que escriba el usuario es la respuesta. Se pregunta aquí para no competir con `read`."""
        if self._unattended:
            self._write(f"  ⚠ {confirmation_text(tool, args)} No lo hago: es una rutina y no hay nadie para confirmar.")
            return False
        self._answer = asyncio.get_running_loop().create_future()
        self._on_state("confirmar", confirmation_text(tool, args))
        self._write(f"  ⚠ {confirmation_text(tool, args)} [s/N]")
        try:
            return await self._answer
        finally:
            self._answer = None

    async def ask_code(self, question: str) -> str:
        """Pide el segundo factor: la siguiente línea de la consola. No se dice, no se registra y no llega al modelo."""
        if self._unattended or not self._console:  # no hay dónde escribirlo
            return ""
        self._code = asyncio.get_running_loop().create_future()
        self._on_state("confirmar", "Escribe el código en la consola.")
        self._write(f"  🔒 {question}")
        try:
            return await self._code
        finally:
            self._code = None

    def panic(self) -> None:
        """Cancela la tarea en curso, vacía la cola y suelta el navegador. Se puede llamar en cualquier momento."""
        if self._on_panic is not None:
            self._on_panic()
        dropped = 0
        while not self._queue.empty():
            self._queue.get_nowait()
            self._queue.task_done()
            dropped += 1
        running = self.busy
        if running and self._current is not None:
            self._current.cancel()
        extra = f" y {dropped} en cola" if dropped else ""
        self._write(f"Parado: tarea cancelada{extra}." if running else f"Parado: no había nada en marcha{extra}.")
        if self._release is not None:
            task = asyncio.get_running_loop().create_task(self._release_hands())
            self._releasing.add(task)
            task.add_done_callback(self._releasing.discard)

    async def _release_hands(self) -> None:
        assert self._release is not None
        try:
            await asyncio.wait_for(self._release(), RELEASE_TIMEOUT_SECONDS)
        except Exception as exc:  # un fallo al soltar no puede tumbar la sesión
            log.warning("no se pudo soltar el navegador", exc_info=True)
            self._write(f"Aviso: no he podido soltar el navegador ({type(exc).__name__}).")

    async def _run_one(self, agent: Agent, line: str) -> None:
        if self._on_turn is not None:
            self._on_turn(channel_of(line), str(line))
        self._current = asyncio.create_task(agent.run(str(line)))
        self._on_state("pensando", str(line))
        task = self._current
        await asyncio.wait({task})  # no se propaga la cancelación: el trabajador sigue vivo tras un pánico
        self._current = None
        if task.cancelled():
            self._on_state("parado", "")
            return
        exc = task.exception()
        if isinstance(exc, LLMError):
            self._write(f"Error del modelo: {exc}")
            self._on_state("error", str(exc))
        elif exc is not None:
            self._write(f"Error: {type(exc).__name__}: {exc}")
            self._on_state("error", type(exc).__name__)
        else:
            result = task.result()
            if self._on_answer:
                self._on_answer(result.answer)
            self._on_state("hecho", result.answer)
            self._write(f"{result.answer}  ({len(result.steps)} acciones · {result.seconds:.1f} s)")
            if self._show_metrics:
                self._write(f"  {describe(result.metrics)}")
            if self._metrics is not None:
                self._metrics.record(result.metrics)

    def _command(self, agent: Agent, line: str) -> str | None:
        for source in self._commands:
            if (reply := source(line)) is not None:
                return reply
        return agent.command(line)

    def submit(self, line: str, *, unattended: bool = False, spoken: bool = False) -> None:
        """Encola una orden que no viene del teclado (voz, rutina). Con `unattended`, nadie puede confirmar nada."""
        self._queue.put_nowait(Unattended(line) if unattended else Spoken(line) if spoken else line)

    def only_console(self, line: str) -> bool:
        """¿Es un código o un comando de seguridad escrito fuera de la consola? No se encola ni se enseña."""
        return self._is_private(line) or (self._code is not None and not self._code.done())

    @property
    def waiting(self) -> bool:
        """¿Hay una pregunta esperando un sí o un no?"""
        return any(f is not None and not f.done() for f in (self._answer, self._code))

    def answer(self, yes: bool) -> bool:
        """Contesta a la pregunta pendiente, si la hay. Un sí no vale como código; un no, sí lo rechaza."""
        if self._code is not None and not self._code.done():
            if not yes:
                self._code.set_result("")
            return not yes
        if self._answer is None or self._answer.done():
            return False
        self._answer.set_result(yes)
        return True

    async def _secret(self, line: str) -> str | None:
        assert self._private is not None
        try:
            return await self._private(line)
        except Exception as exc:  # noqa: BLE001  (el almacén de credenciales puede fallar: la sesión sigue)
            return f"No he podido: {type(exc).__name__}."

    def _say(self, text: str) -> None:
        self._write(text)
        if self._on_answer:
            self._on_answer(text)
        self._on_state("hecho", text)

    async def _work(self, agent: Agent) -> None:
        while True:
            line = await self._queue.get()
            self._unattended = isinstance(line, Unattended)
            try:
                if self._is_private(line):
                    self._write("Eso se escribe en la consola.")
                elif line.lower() == NUEVO:
                    agent.reset()
                    if self._on_reset is not None:
                        self._on_reset()
                    self._write("Conversación reiniciada.")
                elif (reply := self._command(agent, line)) is not None:
                    self._say(reply)  # recetas, alias y modo enseñar: sin modelo, en orden con las tareas
                else:
                    await self._run_one(agent, line)
            finally:
                self._queue.task_done()

    async def serve(self, agent: Agent, read: Callable[[], Awaitable[str]]) -> None:
        """Lee órdenes hasta `salir` o fin de la entrada y deja terminar lo que quede en la cola."""
        worker = asyncio.create_task(self._work(agent))
        try:
            while True:
                try:
                    line = (await read()).strip()
                except EOFError:
                    break
                if not line:
                    continue
                lowered = line.lower()
                if lowered in PARAR_ALIAS:
                    self.panic()
                elif self._code is not None and not self._code.done():
                    self._code.set_result(line)
                elif self._private is not None and (secret := await self._secret(line)) is not None:
                    self._write(secret)
                elif self._answer is not None and not self._answer.done():
                    self._answer.set_result(lowered in AFIRMA)
                elif lowered in SALIR:
                    break
                else:
                    self._queue.put_nowait(line)
            await self._queue.join()
        finally:
            worker.cancel()
            await asyncio.gather(worker, *self._releasing, return_exceptions=True)
            agent.flush()  # «salir» o cerrar el CLI: la receta del último turno, si nadie la corrigió, se guarda
