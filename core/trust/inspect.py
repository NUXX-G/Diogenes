"""Reconocer lo peligroso en un argumento: rutas protegidas, órdenes que se esconden, secretos y direcciones dobles.

Son redes de seguridad que solo pueden SUBIR el nivel de una acción. La defensa de verdad es la política.
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_PARTS = frozenset(
    {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", "keyrings", "keychains", "credentials", "protect", "vault"}
)
_NAMES = re.compile(
    r"\.env(\..*)?|.*\.(pem|key|pfx|p12|kdbx|ppk|keystore|jks)|id_(rsa|ed25519|ecdsa|dsa).*|\.?credentials.*|"
    r"client_secret.*|token.*\.json|\.netrc|_netrc|\.git-credentials|g?shadow-?|cookies(\.sqlite)?|login data.*|"
    r"local state|key[34]\.db|logins\.json|ntds\.dit|politicas.*\.json|confirmaciones.*\.json"
)


def is_protected_path(path: str, root: Path = ROOT) -> bool:
    """La carpeta de Diogenes o un almacén de claves. Se mira la ruta escrita y la real, y ante la duda es que sí."""
    text = os.path.expandvars(os.path.expanduser(path.strip().strip("\"'").strip()))
    if text.casefold().startswith("file:"):
        text = re.sub(r"^file:/{0,3}(?=[a-z]:)|^file:/{0,2}", "", text, flags=re.IGNORECASE)
    flat = text.replace("\\", "/")
    if "\0" in flat or re.search(r"^//|/\?\?(?:/|$)", flat) or ":" in re.sub(r"^[a-zA-Z]:", "", flat):
        return True  # dispositivos, flujos NTFS y red: mirarlas ya conecta
    try:
        real = Path(flat).resolve()
    except (OSError, ValueError, RuntimeError):
        return True
    home = _parts(str(root.resolve()))
    for form in (_parts(str(real)), _parts(os.path.normpath(flat))):
        if form[: len(home)] == home or _PARTS & set(form) or (form and _NAMES.fullmatch(form[-1])):
            return True
    return False


def _parts(path: str) -> list[str]:
    parts = [p.rstrip(". ") if p.strip(".") else p for p in path.replace("\\", "/").casefold().split("/")]
    return [p for p in parts if p and p != "."]


_HIDDEN = re.compile(
    r"(?is)(?<!\w)[-/]e(?:nc|nco|ncod|ncode|ncoded|ncodedc\w*|c)?\s+[\"']?[a-z0-9+/=]{6,}|frombase64string|"
    r"base64\s+(?:-\w*d|--decode)|\|\s*(?:sudo\s+)?(?:\S*/)?(?:ba|z|da|k|fi)?sh\b|\|\s*(?:\S*/)?(?:python|perl|ruby|node|php)|"
    r"(?:ba|z|da|k)?sh\s+<\(|\$\(\s*(?:curl|wget)\b|`\s*(?:curl|wget)\b|\biex\b|invoke-expression|\beval\b|certutil\b.*[-/](?:decode|urlcache)|\bmshta\b|\bregsvr32\b|"
    r"set-mppreference|add-mppreference|\bvssadmin\b|wevtutil\s+(?:cl|clear-log)|clear-eventlog|"
    r"politicas|confirmaciones\.|auditoria|bloqueo\.json|diogenes\.db|(?<!\w)\.env\b|cmdkey|\bkeyring\b|mimikatz|"
    r"secret-tool|security\s+(?:find|dump)-|reg(?:\.exe)?\s+save|/etc/g?shadow|id_(?:rsa|ed25519)|\.ssh\b|\.gnupg\b|"
    r"history\s+-c|unset\s+histfile",
)


def is_hidden_command(text: str) -> bool:
    """Una orden que esconde lo que hace, o que toca claves, registros o la seguridad del propio Diogenes."""
    plain = re.sub(r"[`^\\\"']", "", text)  # p`owershell, c^url, cu\rl, c""url
    return bool(_HIDDEN.search(text) or _HIDDEN.search(plain))


_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[opsur]_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}|\bsk-[A-Za-z0-9_-]{20,}|"
    r"\bAKIA[0-9A-Z]{16}\b|\b\d{8,10}:[A-Za-z0-9_-]{35}|\bya29\.[A-Za-z0-9_-]{20,}|otpauth://|\bxox[abpr]-[\w-]{10,}|"
    r"\bAIza[0-9A-Za-z_-]{35}"
)
_BLOB = re.compile(r"[A-Za-z0-9+/_-]{8,}")
_HEX = re.compile(r"[0-9a-fA-F]{16,}")
MIN_SECRET = 8


def has_secret(text: str, known: tuple[str, ...] = ()) -> bool:
    """Algo con forma de secreto, o uno conocido: tal cual, en base64, en hexadecimal o con separadores de por medio."""
    forms = [text, re.sub(r"[\s-]+", "", text)]
    for blob in _BLOB.findall(text):
        forms += _decoded(blob)
    forms += [bytes.fromhex(h[: len(h) // 2 * 2]).decode("latin-1") for h in _HEX.findall(text)]
    squeezed = re.sub(r"[\W_]+", "", text)
    wanted = [k for k in known if len(k) >= MIN_SECRET]
    bare = [re.sub(r"[\W_]+", "", k) for k in wanted]
    if any(k in squeezed for k in bare if len(k) >= MIN_SECRET):
        return True
    return any(_SECRET.search(form) or any(k in form for k in wanted) for form in forms)


def _decoded(blob: str) -> list[str]:
    found = []
    standard = blob.replace("-", "+").replace("_", "/")
    for start in range(4):  # el texto codificado puede empezar en cualquier posición
        piece = standard[start:]
        piece = piece[: len(piece) - (len(piece) % 4 == 1)]
        found.append(base64.b64decode(piece + "=" * (-len(piece) % 4)).decode("latin-1"))
    return found


_ADDRESS = re.compile(r"[^\s<>()\[\],;:\"]+@[^\s<>()\[\],;:\"]+")


def normalize_address(text: str) -> str:
    """«Ana <ANA@x.com>» → «ana@x.com». Con saltos de línea, dos direcciones o separadores no es nadie ("")."""
    clean = text.strip(" ")
    if any(ord(c) < 32 for c in clean):
        return ""
    found = _ADDRESS.findall(clean)
    if len(found) != 1 or clean.count("@") != 1:
        return "" if "@" in clean else clean.casefold()
    plain = re.fullmatch(r"[^<>@,;]*<[^<>,;]+>|[^<>,;\s]+", clean)
    return found[0].casefold() if plain else ""
