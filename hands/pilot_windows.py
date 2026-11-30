"""El cuerpo del piloto en Windows: ver la ventana de delante, ratón y teclado. La imagen solo vive en memoria."""

from __future__ import annotations

import asyncio
import ctypes
import hashlib
import struct
import sys
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from core.pilot import Control, Move, View
from hands.apps.models import normalize
from hands.system.clipimage import dib_to_png
from hands.system.windows import Win, WinBackend
from hands.uia.service import NEVER, NEVER_TITLES, UiaBackend

PRIVATE_EXES = frozenset(
    ["keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "consent.exe", "credentialuibroker.exe"]
)
PRIVATE_TITLES = (
    "contrasen",
    "password",
    "banco",
    "bank",
    "bbva",
    "santander",
    "caixabank",
    "paypal",
    "incognito",
    "inprivate",
)
CONSOLES = frozenset(["windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "python.exe"])
VK = {
    "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "espacio": 0x20, "backspace": 0x08, "delete": 0x2E, "supr": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "arriba": 0x26, "abajo": 0x28, "izquierda": 0x25, "derecha": 0x27,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}  # fmt: skip
MAX_SIDE, MAX_CONTROLS, MOVED = 1280, 60, 25


def keys_of(combo: str) -> list[int] | None:
    """«ctrl+s» → los códigos de tecla; None si hay algo que no es una tecla."""
    codes = []
    for part in combo.casefold().replace(" ", "").split("+"):
        if part in VK:
            codes.append(VK[part])
        elif len(part) == 1 and part.isascii() and part.isalnum():
            codes.append(ord(part.upper()))
        else:
            return None
    return codes or None


def private(win: Win) -> bool:
    title = normalize(win.title)
    return (
        not win.exe_name
        or win.exe_name in PRIVATE_EXES
        or (win.exe_name in NEVER and win.exe_name not in ("explorer.exe", "chrome.exe", "msedge.exe", "firefox.exe"))
        or any(word in title for word in PRIVATE_TITLES)
        or title in NEVER_TITLES
    )


class _Key(ctypes.Structure):
    _fields_ = (("vk", ctypes.c_ushort), ("scan", ctypes.c_ushort), ("flags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("extra", ctypes.c_void_p))  # fmt: skip


class _Input(ctypes.Structure):
    _fields_ = (("type", ctypes.c_ulong), ("key", _Key), ("pad", ctypes.c_ubyte * 8))


class WindowsBody:
    def __init__(
        self, launch: Callable[[str], Awaitable[str]], untouchable: tuple[str, ...] = (), *, screen: str = ""
    ) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Solo en Windows")
        self._c = ctypes
        self._u, self._g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        self._u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        self._windows, self._launch = WinBackend(), launch
        self._untouchable = frozenset(a.casefold() for a in untouchable)
        self._screen = screen  # en las otras pantallas ni se mira ni se toca; vacío, vale cualquiera
        self._uia: UiaBackend | None = None
        self._elements: dict[int, Any] = {}
        self._win: Win | None = None
        self._cursor: tuple[int, int] | None = None
        self._thread = ThreadPoolExecutor(1, "piloto", initializer=self._start_com)

    @staticmethod
    def _start_com() -> None:
        import uiautomation

        uiautomation.InitializeUIAutomationInCurrentThread()

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._thread, fn, *args)

    # --- mirar -----------------------------------------------------------------------------------------------------------

    def _device(self, monitor: Any) -> str:
        info = self._c.create_string_buffer(104)
        struct.pack_into("<I", info, 0, 104)
        self._u.GetMonitorInfoW.argtypes = [self._c.c_void_p, self._c.c_void_p]
        return info.raw[40:].decode("utf-16-le").split(chr(0))[0] if self._u.GetMonitorInfoW(monitor, info) else ""

    def _mine(self, hwnd: int) -> bool:
        """¿Está esa ventana entera en la pantalla que se le ha dejado?"""
        if not self._screen:
            return True
        from ctypes import wintypes as w

        self._u.MonitorFromPoint.restype = self._c.c_void_p
        x, y, width, height = self._rect(hwnd)
        corners = [(x + dx, y + dy) for dx in (12, width - 12) for dy in (12, height - 12)]
        return all(self._device(self._u.MonitorFromPoint(w.POINT(*p), 0)) == self._screen for p in corners)

    def _front(self) -> Win | None:
        hwnd = self._u.GetForegroundWindow()
        everything = self._windows.list_windows()
        found = next((w for w in everything if w.hwnd == hwnd), None)
        if found is not None and (found.exe_name in CONSOLES or "diogenes" in normalize(found.title)):
            found = None  # se habla desde la consola: se trabaja con la ventana de debajo
        return found or next(
            (
                w
                for w in everything
                if w.exe_name not in CONSOLES and "diogenes" not in normalize(w.title) and not self._u.IsIconic(w.hwnd)
            ),
            None,
        )

    async def look(self, *, image: bool) -> View:
        view: View = await self._run(self._look, image)
        return view

    def _look(self, image: bool) -> View:
        win = self._front()
        win = win if win is None or self._mine(win.hwnd) else None
        self._win, self._elements = win, {}
        if win is None:
            return View("Escritorio", mark="escritorio")
        closed = private(win) or win.exe_name in self._untouchable
        if closed:  # ni se lee ni se captura
            return View(win.title[:80], win.exe_name, protected=True, mark=win.title)
        controls, texts = self._controls(win)
        picture = self._capture(win) if image or not controls else None
        small = hashlib.sha1(picture, usedforsecurity=False).hexdigest() if picture else ""
        seen = "|".join([win.title, *(f"{c.name}{c.value}" for c in controls), *texts])
        return View(win.title, win.exe_name, controls, texts, picture, f"{seen}{small}")

    def _controls(self, win: Win) -> tuple[tuple[Control, ...], tuple[str, ...]]:
        if self._uia is None:
            self._uia = UiaBackend()
        try:
            found = self._uia.elements(win.hwnd)
        except Exception:  # noqa: BLE001  (una ventana que no se deja leer se maneja con la vista)
            return (), ()
        rect = self._rect(win.hwnd)

        def frame(e: Any) -> bool:  # los botones y el menú de la barra de título no son de la app
            if e.role == "menuitem" and normalize(e.name) in ("sistema", "system"):
                box = self._box(e, rect)
                return box is not None and box[0] < 0.08 and box[1] < 0.08
            return e.role == "button" and _frame(e.name)

        useful = [e for e in found if e.role != "text" and not frame(e)][:MAX_CONTROLS]
        self._elements = dict(enumerate(useful, 1))
        controls = tuple(
            Control(i, e.name, e.role, e.value, e.password, self._state(e), self._box(e, rect))
            for i, e in self._elements.items()
        )
        return controls, tuple(e.name for e in found if e.role == "text")[:25]

    @staticmethod
    def _box(element: Any, rect: tuple[int, int, int, int]) -> tuple[float, float, float, float] | None:
        x, y, width, height = rect
        try:
            r = element.handle.BoundingRectangle
            if width <= 0 or height <= 0 or r.right <= r.left or r.bottom <= r.top:
                return None
            return (r.left - x) / width, (r.top - y) / height, (r.right - x) / width, (r.bottom - y) / height
        except Exception:  # noqa: BLE001  (un control que se va mientras se lee no tiene sitio)
            return None

    @staticmethod
    def _state(element: Any) -> str:
        import uiautomation as uia

        control, ids, said = element.handle, uia.PatternId, []
        try:
            if (toggle := control.GetPattern(ids.TogglePattern)) is not None:
                said.append(("sin marcar", "marcado", "a medias")[int(toggle.ToggleState)])
            if (item := control.GetPattern(ids.SelectionItemPattern)) is not None and item.IsSelected:
                said.append("seleccionado")
            if (fold := control.GetPattern(ids.ExpandCollapsePattern)) is not None and int(
                fold.ExpandCollapseState
            ) == 1:
                said.append("desplegado")
            if control.HasKeyboardFocus:
                said.append("con el foco")
            if not control.IsEnabled:
                said.append("desactivado")
        except Exception:  # noqa: BLE001  (un control que se va mientras se lee no tiene estado)
            return ""
        return ", ".join(said)

    def _rect(self, hwnd: int) -> tuple[int, int, int, int]:
        from ctypes import wintypes

        rect = wintypes.RECT()
        self._u.GetWindowRect(wintypes.HWND(hwnd), self._c.byref(rect))
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def _capture(self, win: Win) -> bytes | None:
        """Solo esa ventana y reducida: lo que haya detrás o al lado no se mira."""
        from ctypes import wintypes as w

        x, y, width, height = self._rect(win.hwnd)
        if not (0 < width <= 8000 and 0 < height <= 8000):
            return None
        k = min(1.0, MAX_SIDE / width)
        out_w, out_h = max(1, int(width * k)), max(1, int(height * k))
        user, gdi = self._u, self._g
        for fn in (user.GetWindowDC, user.GetDC, gdi.CreateCompatibleDC, gdi.CreateCompatibleBitmap, gdi.SelectObject):
            fn.restype = self._c.c_void_p
        hwnd = w.HWND(win.hwnd)
        front = user.GetForegroundWindow() == win.hwnd
        source = self._c.c_void_p(
            user.GetDC(None) if front else user.GetWindowDC(hwnd)
        )  # los juegos solo salen en pantalla
        memory = self._c.c_void_p(gdi.CreateCompatibleDC(source))
        bitmap = self._c.c_void_p(gdi.CreateCompatibleBitmap(source, out_w, out_h))
        try:
            gdi.SelectObject(memory, bitmap)
            gdi.SetStretchBltMode(memory, 4)
            left, top = (x, y) if front else (0, 0)
            if not gdi.StretchBlt(memory, 0, 0, out_w, out_h, source, left, top, width, height, 0x00CC0020):
                return None
            head = struct.pack("<IiiHHIIiiII", 40, out_w, -out_h, 1, 32, 0, 0, 0, 0, 0, 0)
            pixels = self._c.create_string_buffer(out_w * out_h * 4)
            if not gdi.GetDIBits(memory, bitmap, 0, out_h, pixels, self._c.create_string_buffer(head, 64), 0):
                return None
            return dib_to_png(head + pixels.raw[: out_w * out_h * 4])
        finally:
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(memory)
            user.ReleaseDC(None if front else hwnd, source)

    # --- actuar ----------------------------------------------------------------------------------------------------------

    def _same(self) -> bool:
        """La ventana que se miró sigue delante (o se puede poner): si no, no se pulsa a ciegas en otra."""
        if self._win is None or not self._mine(self._win.hwnd):
            return False
        if self._u.GetForegroundWindow() != self._win.hwnd:
            self._u.keybd_event(0x12, 0, 0, 0)
            self._u.SetForegroundWindow(self._win.hwnd)
            self._u.keybd_event(0x12, 0, 2, 0)
            time.sleep(0.3)
        return bool(self._u.GetForegroundWindow() == self._win.hwnd)

    async def click(self, view: View, move: Move) -> str:
        return str(await self._run(self._click, move))

    def _click(self, move: Move) -> str:
        try:
            return self._really_click(move)
        except Exception as exc:  # noqa: BLE001  (se dice y se prueba otra cosa)
            return f"No se deja pulsar ({type(exc).__name__})."

    def _really_click(self, move: Move) -> str:
        if self._win is None or not self._mine(self._win.hwnd):
            return "La ventana ya no está en mi pantalla."
        if move.id:
            element = self._elements.get(move.id)
            if element is None or self._uia is None:
                return "Ese control ya no está."
            if str(getattr(element.handle, "Name", element.name))[:100] != element.name:
                return "Ese control ha cambiado."
            self._press(element)
            time.sleep(0.25)
            self._cursor = self._position()  # algunas apps solo se dejan pulsar con el ratón
            return f"He pulsado «{element.name}»."
        if move.point is None or self._win is None or not self._same():
            return "No puedo pulsar ahí."
        x, y, width, height = self._rect(self._win.hwnd)
        self._u.SetCursorPos(int(x + move.point[0] * width), int(y + move.point[1] * height))
        time.sleep(0.08)
        self._u.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.07)
        self._u.mouse_event(4, 0, 0, 0, 0)
        self._cursor = self._position()
        time.sleep(0.5)
        return f"He pulsado donde está «{move.target[:40]}»."

    async def pick(self, view: View, move: Move) -> str:
        return str(await self._run(self._pick, move))

    def _pick(self, move: Move) -> str:
        """Abre el desplegable, busca la opción por su texto (la lista puede ser larga) y la elige."""
        import uiautomation as uia

        if self._win is None or not self._mine(self._win.hwnd):
            return "La ventana ya no está en mi pantalla."
        element = self._elements.get(move.id)
        if element is None or not move.text.strip():
            return "Ese desplegable ya no está."
        box, wanted = element.handle, normalize(move.text)
        try:
            fold = box.GetPattern(uia.PatternId.ExpandCollapsePattern)
            if fold is not None and int(fold.ExpandCollapseState) != 1:
                fold.Expand()
                time.sleep(0.4)
            items = [c for c, _ in uia.WalkControl(box, maxDepth=5) if c.ControlTypeName == "ListItemControl"]
            found = [c for c in items if normalize(c.Name) == wanted] or [
                c for c in items if normalize(c.Name).startswith(wanted)
            ]
            if not found and not items and self._typed_choice(box, move.text):
                return f"He elegido «{move.text[:40]}»."
            if not found:
                if fold is not None:
                    fold.Collapse()
                return (
                    f"En «{element.name[:40]}» no hay «{move.text[:40]}». Hay: {', '.join(c.Name for c in items[:12])}"
                )
            found[0].GetPattern(uia.PatternId.ScrollItemPattern) and found[0].GetPattern(
                uia.PatternId.ScrollItemPattern
            ).ScrollIntoView()
            found[0].GetPattern(uia.PatternId.SelectionItemPattern).Select()
            time.sleep(0.2)
            if fold is not None and int(fold.ExpandCollapseState) == 1:
                fold.Collapse()
            time.sleep(0.2)
            return f"He elegido «{found[0].Name[:40]}»."
        except Exception as exc:  # noqa: BLE001
            return f"No se deja elegir ({type(exc).__name__})."

    @staticmethod
    def _slide(element: Any, text: str) -> str:
        import uiautomation as uia

        try:
            span = element.handle.GetPattern(uia.PatternId.RangeValuePattern)
            value = float(text.split(" ")[0].replace(",", ".").removesuffix("%"))
            span.SetValue(min(max(value, float(span.Minimum)), float(span.Maximum)))
            time.sleep(0.2)
            return "Puesto."
        except Exception as exc:  # noqa: BLE001
            return f"No se deja poner ({type(exc).__name__})."

    def _typed_choice(self, box: Any, text: str) -> bool:
        """Un desplegable clásico: con el foco puesto, teclear el principio de la opción la elige."""
        import uiautomation as uia

        box.SetFocus()
        time.sleep(0.15)
        if not self._same():
            return False
        for char in text[:20]:
            self._unicode(char)
        time.sleep(0.3)
        pattern = box.GetPattern(uia.PatternId.ValuePattern)
        return pattern is not None and normalize(str(pattern.Value)) == normalize(text)

    def _press(self, element: Any) -> None:
        import uiautomation as uia

        control = element.handle
        fold = (
            control.GetPattern(uia.PatternId.ExpandCollapsePattern)
            if element.role in ("combobox", "menuitem", "button")
            else None
        )
        if fold is not None and control.GetPattern(uia.PatternId.InvokePattern) is None:
            fold.Collapse() if int(fold.ExpandCollapseState) == 1 else fold.Expand()
            return
        assert self._uia is not None
        self._uia.press(element)

    async def type(self, view: View, move: Move) -> str:
        return str(await self._run(self._type, move))

    def _type(self, move: Move) -> str:
        if not move.text or not all(c.isprintable() or c == "\n" for c in move.text):
            return "Ese texto no lo escribo."
        if self._win is None or not self._mine(self._win.hwnd):
            return "La ventana ya no está en mi pantalla."
        element = self._elements.get(move.id)
        if element is not None and element.password:
            return "Es un campo de contraseña."
        if element is not None and self._uia is not None and "\n" not in move.text:
            if element.role == "slider":
                return self._slide(element, move.text)
            try:
                self._uia.write(element, move.text)
                return "Escrito."
            except Exception:  # noqa: BLE001  (no se deja: se le da el foco y se teclea)
                element.handle.SetFocus()
                time.sleep(0.15)
        if move.point is not None:
            self._click(Move("pulsa", move.target, point=move.point))
        if not self._same():
            return "La ventana ya no está delante."
        for char in move.text:
            self._unicode(char)
        time.sleep(0.3)
        return "Escrito."

    def _unicode(self, char: str) -> None:
        if char == "\n":
            self._u.keybd_event(0x0D, 0, 0, 0)
            self._u.keybd_event(0x0D, 0, 2, 0)
            return
        c = self._c

        units = char.encode("utf-16-le")
        for i in range(0, len(units), 2):
            for flags in (4, 6):
                item = _Input(1, _Key(0, int.from_bytes(units[i : i + 2], "little"), flags, 0, None))
                self._u.SendInput(1, c.byref(item), c.sizeof(_Input))
        time.sleep(0.008)

    async def key(self, combo: str) -> str:
        return str(await self._run(self._key, combo))

    def _key(self, combo: str) -> str:
        codes = keys_of(combo)
        if codes is None:
            return f"«{combo[:30]}» no es una tecla."
        if not self._same():
            return "La ventana ya no está delante."
        for code in codes:
            self._u.keybd_event(code, 0, 0, 0)
        time.sleep(0.05)
        for code in reversed(codes):
            self._u.keybd_event(code, 0, 2, 0)
        time.sleep(0.4)
        return f"He pulsado {combo}."

    async def scroll(self, down: bool) -> str:
        return str(await self._run(self._scroll, down))

    def _scroll(self, down: bool) -> str:
        if not self._same():
            return "La ventana ya no está delante."
        self._u.mouse_event(0x0800, 0, 0, (-480 if down else 480) & 0xFFFFFFFF, 0)
        time.sleep(0.4)
        return "He bajado." if down else "He subido."

    async def open(self, name: str) -> str:
        said = await self._launch(name)
        await asyncio.sleep(2.0)
        return said

    # --- el dueño manda ----------------------------------------------------------------------------------------------------

    def _position(self) -> tuple[int, int]:
        from ctypes import wintypes

        point = wintypes.POINT()
        self._u.GetCursorPos(self._c.byref(point))
        return point.x, point.y

    def owner_active(self) -> bool:
        """¿Alguien ha movido el ratón desde la última vez que lo movió el piloto?"""
        now = self._position()
        before, self._cursor = self._cursor, now
        return before is not None and max(abs(now[0] - before[0]), abs(now[1] - before[1])) > MOVED


def _frame(name: str) -> bool:
    return normalize(name).split(" ")[0] in (
        "minimizar",
        "maximizar",
        "restaurar",
        "cerrar",
        "minimize",
        "maximize",
        "close",
    )
