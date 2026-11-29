"""Herramientas del escritorio, la interfaz nativa y los archivos."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mcp.server.mcpserver import MCPServer

from hands.files import Files
from hands.system.desk import DeskService
from hands.uia.service import UiaService

Audited = Callable[[str, dict[str, Any], Callable[[], Awaitable[dict[str, Any]]]], Awaitable[dict[str, Any]]]


def _start_com() -> None:
    import uiautomation

    uiautomation.InitializeUIAutomationInCurrentThread()


def register(server: MCPServer, audited: Audited, desk: DeskService, uia: UiaService, files: Files) -> None:
    thread = ThreadPoolExecutor(1, "uia", initializer=_start_com)  # UI Automation quiere siempre el mismo hilo

    async def ui(fn: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
        return await asyncio.get_running_loop().run_in_executor(thread, fn, *args)

    @server.tool(
        name="window.control",
        description="Ventana de una app abierta: accion = enfocar, minimizar, maximizar o restaurar.",
    )
    async def window_control(nombre: str, accion: str) -> dict[str, Any]:
        return await audited(
            "window.control",
            {"nombre": nombre, "accion": accion},
            lambda: asyncio.to_thread(desk.window, nombre, accion),
        )

    @server.tool(name="volume.set", description="Pone el volumen del equipo en un nivel exacto, de 0 a 100.")
    async def volume_set(nivel: int) -> dict[str, Any]:
        return await audited("volume.set", {"nivel": nivel}, lambda: asyncio.to_thread(desk.volume, nivel))

    @server.tool(name="clipboard.read", description="Lee el texto copiado en el portapapeles.")
    async def clipboard_read() -> dict[str, Any]:
        return await audited("clipboard.read", {}, lambda: asyncio.to_thread(desk.read_clipboard))

    @server.tool(name="clipboard.write", description="Copia un texto al portapapeles.")
    async def clipboard_write(texto: str) -> dict[str, Any]:
        return await audited("clipboard.write", {}, lambda: asyncio.to_thread(desk.write_clipboard, texto))

    @server.tool(name="system.lock", description="Bloquea la pantalla.")
    async def system_lock() -> dict[str, Any]:
        return await audited("system.lock", {}, lambda: asyncio.to_thread(desk.lock))

    @server.tool(name="system.power", description="accion = apagar, reiniciar, suspender o cancelar (el apagado).")
    async def system_power(accion: str, confirmado: bool = False) -> dict[str, Any]:
        return await audited(
            "system.power", {"accion": accion}, lambda: asyncio.to_thread(desk.power, accion, confirmado)
        )

    @server.tool(
        name="ui.tree",
        description=(
            "Lee los botones, campos y textos de la ventana de una app abierta (no webs), cada uno con un ref como u3."
        ),
    )
    async def ui_tree(nombre: str) -> dict[str, Any]:
        return await audited("ui.tree", {"nombre": nombre}, lambda: ui(uia.tree, nombre))

    @server.tool(name="ui.click", description="Pulsa un elemento de la última lectura de esa ventana por su ref (u3).")
    async def ui_click(nombre: str, ref: str, confirmado: bool = False) -> dict[str, Any]:
        return await audited("ui.click", {"nombre": nombre, "ref": ref}, lambda: ui(uia.click, nombre, ref, confirmado))

    @server.tool(
        name="ui.press",
        description=(
            "Pulsa varios botones de la ventana de una app por su NOMBRE y en orden, en un solo paso. Para sumar 5 y 5 en la "
            'calculadora: botones = ["Cinco", "Más", "Cinco", "Es igual a"].'
        ),
    )
    async def ui_press(nombre: str, botones: list[str], confirmado: bool = False) -> dict[str, Any]:
        return await audited("ui.press", {"nombre": nombre}, lambda: ui(uia.press, nombre, botones, confirmado))

    @server.tool(name="ui.type", description="Escribe un texto en un campo de la última lectura de esa ventana (u3).")
    async def ui_type(nombre: str, ref: str, texto: str) -> dict[str, Any]:
        return await audited("ui.type", {"nombre": nombre, "ref": ref}, lambda: ui(uia.write, nombre, ref, texto))

    @server.tool(
        name="files.search", description="Busca archivos y carpetas del usuario por palabras del nombre; da sus rutas."
    )
    async def files_search(nombre: str) -> dict[str, Any]:
        return await audited("files.search", {"nombre": nombre}, lambda: asyncio.to_thread(files.search, nombre))

    @server.tool(name="files.open", description="Abre un documento, foto, audio, vídeo o carpeta por su ruta.")
    async def files_open(ruta: str) -> dict[str, Any]:
        return await audited("files.open", {}, lambda: asyncio.to_thread(files.open, ruta))

    @server.tool(name="files.read", description="Lee un archivo de texto del usuario por su ruta.")
    async def files_read(ruta: str) -> dict[str, Any]:
        return await audited("files.read", {}, lambda: asyncio.to_thread(files.read, ruta))

    @server.tool(name="files.move", description="Mueve un archivo a otra carpeta del usuario.")
    async def files_move(ruta: str, destino: str) -> dict[str, Any]:
        return await audited("files.move", {}, lambda: asyncio.to_thread(files.move, ruta, destino))

    @server.tool(name="files.trash", description="Manda un archivo a la papelera.")
    async def files_trash(ruta: str) -> dict[str, Any]:
        return await audited("files.trash", {}, lambda: asyncio.to_thread(files.recycle, ruta))
