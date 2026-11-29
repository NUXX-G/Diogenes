"""La imagen copiada, como PNG. Solo en memoria."""

from __future__ import annotations

import struct
import sys
import zlib

CF_DIB = 8
MAX_DIB = 200_000_000
MAX_SIDE = 12_000


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def dib_to_png(dib: bytes) -> bytes | None:
    """Un DIB de 24 o 32 bits sin comprimir (lo que dejan las capturas y los navegadores) a PNG RGB; None si es otra cosa."""
    if len(dib) < 40:
        return None
    header, width, height, planes, bits, compression = struct.unpack_from("<IiiHHI", dib)
    rows = abs(height)
    if (
        header < 40
        or planes != 1
        or bits not in (24, 32)
        or compression not in (0, 3)
        or not (0 < width <= MAX_SIDE and 0 < rows <= MAX_SIDE)
    ):
        return None
    if compression == 3 and (len(dib) < 52 or struct.unpack_from("<III", dib, 40) != (0xFF0000, 0xFF00, 0xFF)):
        return None
    start = header + (12 if compression == 3 and header == 40 else 0)
    step, stride = bits // 8, (width * bits + 31) // 32 * 4
    if len(dib) < start + stride * rows:
        return None
    out = bytearray()
    for y in range(rows):
        at = start + stride * (rows - 1 - y if height > 0 else y)
        row = dib[at : at + width * step]
        line = bytearray(width * 3)
        line[0::3], line[1::3], line[2::3] = row[2::step], row[1::step], row[0::step]
        out += b"\0" + line
    head = struct.pack(">IIBBBBB", width, rows, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", head)
        + _chunk(b"IDAT", zlib.compress(bytes(out), 1))
        + _chunk(b"IEND", b"")
    )


def read_image() -> bytes | None:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes as w

    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user.OpenClipboard.argtypes = [w.HWND]
    user.GetClipboardData.argtypes, user.GetClipboardData.restype = [w.UINT], w.HANDLE
    kernel.GlobalLock.argtypes, kernel.GlobalLock.restype = [w.HGLOBAL], ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [w.HGLOBAL]
    kernel.GlobalSize.argtypes, kernel.GlobalSize.restype = [w.HGLOBAL], ctypes.c_size_t
    if not user.OpenClipboard(None):
        return None
    try:
        handle = user.GetClipboardData(CF_DIB)
        size = kernel.GlobalSize(handle) if handle else 0
        if not 0 < size <= MAX_DIB or not (pointer := kernel.GlobalLock(handle)):
            return None
        try:
            dib = ctypes.string_at(pointer, size)
        finally:
            kernel.GlobalUnlock(handle)
    finally:
        user.CloseClipboard()
    return dib_to_png(dib)
