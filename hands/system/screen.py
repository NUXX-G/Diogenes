"""Lo que hay en la pantalla, como PNG y solo en memoria. La ventana de delante, nunca una protegida ni de contraseñas."""

from __future__ import annotations

import struct
import sys

from hands.apps.models import normalize
from hands.system.clipimage import dib_to_png

SECRET_EXES = frozenset(
    ["keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "consent.exe", "credentialuibroker.exe"]
)
SECRET_TITLES = ("contrasen", "password", "clave de", "banco", "bank", "bbva", "santander", "caixa", "paypal", "tarjeta", "keepass", "bitwarden", "1password", "incognito", "inprivate")  # fmt: skip


def private_window(title: str, exe: str) -> bool:
    words = normalize(title)
    return exe.lower() in SECRET_EXES or any(w in words for w in SECRET_TITLES)


def capture() -> tuple[bytes | None, str]:
    """(la imagen, el título de la ventana) o (None, por qué no)."""
    if sys.platform != "win32":
        return None, "Ver la pantalla solo está hecho para Windows."
    import ctypes
    from ctypes import wintypes as w

    from hands.system.windows import WinBackend

    user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    for fn in (
        user.GetForegroundWindow,
        user.GetWindowDC,
        gdi.CreateCompatibleDC,
        gdi.CreateCompatibleBitmap,
        gdi.SelectObject,
    ):
        fn.restype = ctypes.c_void_p
    hwnd = user.GetForegroundWindow()
    windows = WinBackend().list_windows()
    front = next((x for x in windows if x.hwnd == hwnd), None)
    own = ("diogenes", "cmd.exe", "windowsterminal.exe", "python.exe", "powershell.exe")
    if (
        front is None or front.exe_name in own or "diogenes" in normalize(front.title)
    ):  # se habla desde la consola: la de debajo
        front = next(
            (
                x
                for x in windows
                if x.exe_name not in own and "diogenes" not in normalize(x.title) and not user.IsIconic(w.HWND(x.hwnd))
            ),
            None,
        )
    if front is None:
        return None, "No veo ninguna ventana abierta."
    if private_window(front.title, front.exe_name):
        return None, "Delante hay algo de contraseñas, de bancos o privado: eso no lo miro."
    rect = w.RECT()
    user.GetWindowRect(w.HWND(front.hwnd), ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if not (0 < width <= 8000 and 0 < height <= 8000):
        return None, "No puedo ver esa ventana."
    handle = w.HWND(front.hwnd)
    source = ctypes.c_void_p(user.GetWindowDC(handle))
    memory = ctypes.c_void_p(gdi.CreateCompatibleDC(source))
    bitmap = ctypes.c_void_p(gdi.CreateCompatibleBitmap(source, width, height))
    try:
        gdi.SelectObject(memory, bitmap)
        if not user.PrintWindow(handle, memory, 2):  # PW_RENDERFULLCONTENT: aunque esté tapada
            return None, "Esa ventana no se deja ver."
        head = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        info = ctypes.create_string_buffer(head, 64)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if not gdi.GetDIBits(memory, bitmap, 0, height, pixels, info, 0):
            return None, "Esa ventana no se deja ver."
        return dib_to_png(head + pixels.raw[: width * height * 4]), front.title
    finally:
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(handle, source)
