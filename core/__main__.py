"""CLI de texto de Diogenes: `uv run python -m core --texto`."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from keyring.errors import KeyringError

from core import instant
from core.agent import PANIC_TOOL, TOOL_LABELS, Agent, Step
from core.app import Hands, Presence
from core.gate import Gate, GuardedTools, is_security_command, split_command
from core.hotkey import HotkeyListener, load_combo
from core.llm.base import LLMError
from core.llm.catalog import Models
from core.mcp_client import McpTools, connect_hands
from core.memory import Memory
from core.metrics import MetricsLog
from core.recipes import RecipeStore
from core.reminders import Reminders
from core.session import Session
from core.toolsets import ToolSelector
from core.trust.policy import PolicyError
from core.vision import Eyes, VisionTools
from hands.files import Files
from hands.system.clipimage import read_image
from hands.system.screen import capture as screen

hands = Hands()


def format_step(step: Step) -> str:
    args = ", ".join(f"{k}={v!r}" for k, v in step.arguments.items())
    line = f"  {'✓' if step.ok else '✗'} {step.tool}({args})"
    try:
        data = json.loads(step.result)
    except json.JSONDecodeError:
        return line
    if isinstance(data, dict) and data.get("abierto_en"):  # web.open / web.site_search: cómo y dónde se hizo
        how = f"{data['estrategia']} · " if data.get("estrategia") else ""
        line += f"  → {how}{data['abierto_en']}"
    return line


async def repl(
    agent: Agent,
    read: Callable[[], Awaitable[str]],
    write: Callable[[str], None],
    session: Session | None = None,
) -> None:
    await (session or Session(write)).serve(agent, read)


async def _preload(agent: Agent) -> None:
    """Carga el modelo y el prompt de sistema en segundo plano al arrancar: la primera orden no paga el arranque en frío
    (~85 s de carga más la lectura del prompt en la CPU del aula). Si llega una orden antes, Ollama la atiende después."""
    if os.environ.get("DIOGENES_PRECARGA", "1") == "0":
        return
    try:
        seconds = await agent.warm()
    except Exception as exc:  # noqa: BLE001  (precargar es una optimización: nunca tumba el CLI)
        print(f"\nAVISO: no he podido precargar el modelo: {exc}")
        return
    if seconds is not None:
        print(f"\n(modelo precargado en {seconds:.0f} s)")


async def _connect(stack: AsyncExitStack, url: str, token: str, patience: float) -> McpTools:
    """Conecta con hands-mcp; si lo acaba de lanzar este proceso, le da tiempo a arrancar."""
    limit = asyncio.get_running_loop().time() + patience
    while patience and asyncio.get_running_loop().time() < limit:
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", urlsplit(url).port)
            writer.close()
            break
        except OSError:
            await asyncio.sleep(0.2)
    tools = await connect_hands(stack, url, token)
    await tools.tools()  # falla ya si hands-mcp no está o el token es otro
    return tools


async def _alarms(reminders: Reminders, session: Session, tell: Callable[[str], None]) -> None:
    """Cada segundo mira qué toca: los avisos se dicen y las rutinas se encolan como órdenes."""
    while True:
        for job in reminders.due():
            if job.order:
                tell(f"⏰ Rutina n.º {job.id}: {job.text}")
                session.submit(job.text, unattended=True)
            else:
                tell(f"⏰ {job.text}")
        await asyncio.sleep(1)


async def amain(*, voice: bool = False, overlay: bool = False, console: bool = True) -> int:
    mode = os.environ.get("DIOGENES_MODE", "clase")
    if mode != "personal":
        print("El control del PC solo funciona con DIOGENES_MODE=personal (ver .env.example).", file=sys.stderr)
        return 2
    token = os.environ.get("HANDS_MCP_TOKEN", "")
    if not token:
        print("Falta HANDS_MCP_TOKEN en .env (ver .env.example).", file=sys.stderr)
        return 2
    url = f"http://127.0.0.1:{os.environ.get('HANDS_MCP_PORT', '8765')}/mcp"
    try:
        llm = Models.load(on_note=print)
    except LLMError as exc:
        print(exc, file=sys.stderr)
        return 2

    try:
        eyes = Eyes.load(dict(os.environ))
    except LLMError as exc:
        eyes = None
        print(f"AVISO: me quedo sin ver imágenes. {exc}")

    async def read() -> str:
        if not console:
            await asyncio.Event().wait()  # sin consola: se habla o se escribe en el personaje
        return await asyncio.to_thread(input, "> ")

    presence = Presence(voice=voice, overlay=overlay)

    db = Path(os.environ.get("DIOGENES_DB_PATH", "data/diogenes.db"))
    recipes = RecipeStore(db)
    memory, reminders = Memory(db), Reminders(db)
    async with AsyncExitStack() as stack:
        try:
            tools = await _connect(stack, url, token, 60.0 if hands.alive else 0.0)
        except Exception as exc:  # noqa: BLE001
            print(
                f"No puedo conectar con hands-mcp en {url} ({type(exc).__name__}).\n"
                "Arráncalo en otra terminal con: uv run python -m hands.server",
                file=sys.stderr,
            )
            return 1
        try:
            gate = Gate.load(db.parent, lambda question: session.ask_code(question))
        except (PolicyError, OSError, RuntimeError, KeyringError) as exc:
            print(f"El núcleo de seguridad no arranca, así que yo tampoco: {exc}", file=sys.stderr)
            return 2

        async def private(line: str) -> str | None:
            word, rest = split_command(line)
            return await gate.unlock(rest) if word == "/desbloquear" else gate.command(line)

        if eyes is not None:
            eyes.cpu_only = lambda: llm.gaming
        session: Session = Session(
            print,
            on_turn=gate.begin,
            on_reset=gate.clear,
            on_panic=gate.panic,
            private=private,
            is_private=is_security_command,
            console=console,
            on_answer=presence.say,
            on_state=presence.state,
            release=lambda: tools.call(PANIC_TOOL, {}),
            metrics=MetricsLog(Path("logs")),
            show_metrics=os.environ.get("DIOGENES_TIEMPOS", "1") != "0",
            commands=(presence.command, llm.command, reminders.command, memory.command, instant.answer),
        )

        def show_step(step: Step) -> None:
            print(format_step(step))
            presence.state("accion", f"{TOOL_LABELS.get(step.tool, step.tool)}".upper())

        agent = Agent(
            llm,
            GuardedTools(VisionTools(tools, eyes, Files(Path.home()), read_image, screen), gate),
            confirm=session.confirm,
            on_step=show_step,
            toolset=ToolSelector.load(os.environ.get("DIOGENES_HERRAMIENTAS", "todas")),
            recipes=recipes,
            on_note=print,
            facts=memory.prompt,
            autonomous=os.environ.get("DIOGENES_AUTONOMO", "1") != "0",
        )
        loop = asyncio.get_running_loop()
        combo = load_combo()

        def panic_soon() -> None:
            loop.call_soon_threadsafe(presence.panic)

        hotkey = HotkeyListener(combo, panic_soon)
        print(f"Diogenes ({llm.model}). Escribe 'salir' para terminar o '/nuevo' para olvidar la conversación.")
        print(
            "Recetas: /aprender <frase> · /fin · /cancelar · /recetas · /receta borrar <n.º> · /alias · /alias borrar <x>"
        )
        if hotkey.start():
            print(f"Botón del pánico: {combo} o /parar (también /para).")
        else:
            print(f"AVISO: no he podido registrar {combo} (¿lo usa otro programa?). Para cancelar, escribe /parar.")
        print("Modelos: /modelo · /modelo <nombre> · Micrófono: /microfono")
        print("Seguridad: /factor · /bloquear · /desbloquear <código> · /politicas · /auditoria")
        for warning in gate.warnings():
            print(warning)
        preload = asyncio.create_task(_preload(agent) if llm.warmable else asyncio.sleep(0))
        await presence.start(session)

        def tell(text: str) -> None:
            print(text)
            presence.say(text)
            presence.state("hecho", text)

        clock = asyncio.create_task(_alarms(reminders, session, tell))
        try:
            await repl(agent, read, print, session)
        finally:
            preload.cancel()
            clock.cancel()
            hotkey.stop()
            await presence.stop()
            await llm.aclose()
            if eyes is not None:
                await eyes.aclose()
    return 0


async def _run(args: argparse.Namespace) -> int:
    if args.todo and os.environ.get("DIOGENES_MODE") == "personal":
        await hands.start()
    try:
        return await amain(
            voice=args.voz or args.todo,
            overlay=args.personaje or args.todo,
            console=args.texto or sys.stdin is not None and sys.stdin.isatty(),
        )
    finally:
        await hands.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="core", description="Diogenes, asistente personal con IA local")
    parser.add_argument("--texto", action="store_true", help="CLI de texto")
    parser.add_argument("--voz", action="store_true", help="hablar y escuchar")
    parser.add_argument("--personaje", action="store_true", help="el personaje en la pantalla")
    parser.add_argument("--todo", action="store_true", help="arranca hands, la voz, el personaje y la consola")
    args = parser.parse_args(argv)
    if not (args.texto or args.voz or args.personaje or args.todo):
        parser.error("elige --todo, --texto, --voz o --personaje")
    load_dotenv()
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
