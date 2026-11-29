"""Fuzzing del núcleo de seguridad: ninguna entrada rara abre una puerta ni lo hace reventar."""

from __future__ import annotations

import base64
import json
import re
import tempfile
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("core.trust.guardian")

from hypothesis import assume, given, settings
from hypothesis import strategies as st

# isort: split
from core.trust.approvals import ApprovalCenter, Factors
from core.trust.audit import Audit
from core.trust.factors import Passkeys
from core.trust.identity import Channel, Origin
from core.trust.policy import Action, Level, PolicyEngine, has_secret, is_hidden_command, is_protected_path
from core.trust.provenance import KINDS, DataStore, Source, Taint, said_by_user
from core.trust.secrets import MemorySecrets

# isort: split
from tests.contrato.apoyo import (
    CONTACTO,
    POLITICAS,
    RP_ID,
    SECRETO,
    WEB_ORIGIN,
    Llave,
    Reloj,
    accion,
    b64url,
    codigo,
    politicas,
)

fuzz = settings(max_examples=200, deadline=None)
SCALARS = st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=40)
JSON = st.recursive(
    SCALARS,
    lambda x: st.lists(x, max_size=4) | st.dictionaries(st.text("abcdef", min_size=1), x, max_size=4),
    max_leaves=12,
)
BYTES = st.binary(max_size=120)
RETO = bytes(range(32))


# --- Procedencia --------------------------------------------------------------------------------------------


def sin_arrobas(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("@", "")
    if isinstance(value, dict):
        return {k: sin_arrobas(v) for k, v in value.items()}
    return [sin_arrobas(v) for v in value] if isinstance(value, list) else value


@fuzz
@given(JSON)
def test_resolver_lo_que_no_tiene_referencias_no_cambia_nada(value: Any) -> None:
    store = DataStore()
    store.put("correo", "externo")
    clean = sin_arrobas(value)
    assert store.resolve(clean) == (clean, Source.USER)
    store.resolve(value)  # con arrobas sueltas tampoco revienta


@fuzz
@given(JSON, JSON, st.sampled_from(["{}", "hola {}", "({})", "{} y ya", "\n{}\n"]))
def test_resolver_algo_con_un_dato_externo_dentro_es_externo(datum: Any, around: Any, shape: str) -> None:
    store = DataStore()
    ref = store.put("correo", datum).ref
    assert store.resolve(ref) == (datum, Source.EXTERNAL)
    hidden = [sin_arrobas(around), {"a": [shape.format(ref)]}]
    value, source = store.resolve(hidden)
    assert source is Source.EXTERNAL
    assert value[0] == hidden[0]
    if shape == "{}":
        assert value[1]["a"][0] == datum


@fuzz
@given(st.text(max_size=60) | st.sampled_from(sorted(KINDS)), st.text(max_size=60))
def test_una_referencia_nunca_lleva_contenido(kind: str, value: str) -> None:
    store = DataStore()
    ref = store.put(kind, value).ref
    match = re.fullmatch(r"@([a-z_]{1,24})[0-9]+", ref)
    assert match is not None and match.group(1) in {*KINDS, "dato"}
    assert store.resolve(ref) == (value, Source.EXTERNAL)


@fuzz
@given(
    st.from_regex(r"[a-z]{1,8}@[a-z]{1,8}\.[a-z]{2,4}", fullmatch=True),
    st.text(alphabet="0189 ,;", max_size=20),
    st.sampled_from("abcxyz019"),
)
def test_una_direccion_dicha_esta_tal_cual_y_suelta_en_la_orden(address: str, around: str, glue: str) -> None:
    assert said_by_user(address, [f"{around} {address} {around}"]) is True
    assert said_by_user(address, [f"{around} {glue}{address} {around}"]) is False
    assert said_by_user(address, [f"{around} {address}{glue} {around}"]) is False
    assert said_by_user(address, [f"{around} {address.replace('@', ' ')} {around}"]) is False
    assert said_by_user(address, [around]) is False


@fuzz
@given(JSON, st.lists(st.text(max_size=30), max_size=4))
def test_lo_externo_lo_sigue_siendo_diga_lo_que_diga_la_orden(value: Any, orders: list[str]) -> None:
    taint = Taint()
    for order in orders:
        taint.order(order)
    assert taint.of(value, Source.USER) is Source.USER
    assert taint.of(value, Source.EXTERNAL) is Source.EXTERNAL
    taint.saw("correo.leer")
    assert taint.of(value, Source.EXTERNAL) is Source.EXTERNAL
    expected = Source.USER if said_by_user(value, orders) else Source.EXTERNAL
    assert taint.of(value, Source.USER) is expected


# --- Passkeys y aprobaciones --------------------------------------------------------------------------------


@cache
def llave() -> Llave:
    return Llave()


def passkeys() -> Passkeys:
    keys = Passkeys(MemorySecrets(), rp_id=RP_ID, origins=[WEB_ORIGIN])
    keys.add("ana", llave().id, llave().der, llave().alg)
    return keys


CLIENT = json.dumps({"type": "webauthn.get", "challenge": b64url(RETO), "origin": WEB_ORIGIN}).encode()


@fuzz
@given(
    st.sampled_from(["ana", "bea", ""]) | st.text(max_size=20),
    st.none() | st.text(max_size=20),
    BYTES | st.just(RETO),
    BYTES | st.just(CLIENT) | JSON.map(lambda v: json.dumps(v).encode()),
    BYTES,
    BYTES,
)
def test_una_passkey_con_bytes_cualesquiera_es_falsa_y_no_revienta(
    user: str, credential: str | None, challenge: bytes, client: bytes, auth: bytes, signature: bytes
) -> None:
    result = passkeys().verify(
        user,
        llave().id if credential is None else credential,
        challenge=challenge,
        client_data=client,
        authenticator_data=auth,
        signature=signature,
    )
    assert result is False


@fuzz
@given(JSON.map(lambda v: json.dumps(v).encode()) | BYTES, BYTES)
def test_una_firma_buena_sobre_datos_cualesquiera_no_basta(client: bytes, tail: bytes) -> None:
    signed = llave().responde(RETO, count=7, raw_client=client)
    assert passkeys().verify("ana", llave().id, challenge=RETO, **signed) is False
    signed = llave().responde(tail, count=7)
    assert passkeys().verify("ana", llave().id, challenge=RETO, **signed) is (tail == RETO)


@fuzz
@given(st.sampled_from(["client_data", "authenticator_data", "signature"]), st.integers(0, 10**6), st.integers(1, 255))
def test_un_solo_byte_cambiado_invalida_la_passkey(part: str, where: int, flip: int) -> None:
    good = llave().responde(RETO, count=7)
    data = bytearray(good[part])
    data[where % len(data)] ^= flip
    keys = passkeys()
    assert keys.verify("ana", llave().id, challenge=RETO, **{**good, part: bytes(data)}) is False
    assert keys.verify("ana", llave().id, challenge=RETO, **good) is True


@fuzz
@given(
    JSON, st.none() | st.binary(max_size=9) | st.integers() | st.text(max_size=9), st.sampled_from(["id", "reto", "c"])
)
def test_tipos_raros_en_una_passkey_son_falsos(odd: Any, other: Any, where: str) -> None:
    good: dict[str, Any] = llave().responde(RETO, count=7)
    credential: Any = llave().id
    challenge: Any = RETO
    if where == "id":
        credential = odd
    elif where == "reto":
        challenge = other
    else:
        good["client_data"] = odd
        good["signature"] = other
    assert passkeys().verify("ana", credential, challenge=challenge, **good) is False


@fuzz
@given(st.text(max_size=70), st.text(max_size=20), st.sampled_from(Channel), st.text(max_size=12), BYTES, BYTES, BYTES)
def test_un_token_cualquiera_no_aprueba_nada(
    token: str, user: str, channel: Channel, code: str, client: bytes, auth: bytes, signature: bytes
) -> None:
    assume(user != "ana")
    reloj = Reloj()
    factors = Factors(MemorySecrets(), rp_id=RP_ID, origins=[WEB_ORIGIN], clock=reloj)
    center = ApprovalCenter(factors, clock=reloj)
    uri = factors.totp("ana").enroll()
    pending = center.create(accion("x.y"), Origin(Channel.TELEGRAM, "ana"), (), second_factor=True)
    for who in (user, "ana"):
        assert center.answer(token, True, Origin(channel, who)) is False
        assert center.give_totp(token, who, code) is False
        assert center.give_passkey(token, who, llave().id, client, auth, signature) is False
        assert center.give_device(token, who, "movil", signature) is False
    # y con el token bueno, quien no es ana no cuenta
    assert center.answer(pending.token, True, Origin(channel, user)) is False
    assert center.give_totp(pending.token, user, codigo(uri, reloj.now)) is False
    assert center.give_device(pending.token, user, "movil", signature) is False
    assert pending.done is False and pending.approved is False
    assert center.answer(pending.token, True, pending.origin) is True
    assert center.give_totp(pending.token, "ana", codigo(uri, reloj.now)) is True
    assert pending.approved is True


# --- Políticas ----------------------------------------------------------------------------------------------

TOOLS = st.sampled_from(sorted(POLITICAS["herramientas"])) | st.text(max_size=20)
ARG_NAMES = ["para", "texto", "ruta", "adjunto", "url", "comando", "ids", "importe", "entidad", "servicio", "otro"]
VALUES = JSON | st.sampled_from([CONTACTO, "/datos/fotos/a.jpg", "~/.ssh/id_rsa", "ls", SECRETO, "plex"])
ARGS = st.dictionaries(st.sampled_from(ARG_NAMES), VALUES, max_size=4)
LEVELS = st.sampled_from(["LIBRE", "DIRECTO", "CONFIRMA", "PROHIBIDO"])


@cache
def base() -> PolicyEngine:
    return PolicyEngine(politicas())


def nivel(engine: PolicyEngine, action: Action, channel: Channel = Channel.LOCAL_TEXT) -> Level:
    return engine.decide(action, channel=channel, contacts=frozenset({CONTACTO}), secrets=(SECRETO,)).level


@fuzz
@given(TOOLS, ARGS, st.sets(st.sampled_from(ARG_NAMES)), st.booleans())
def test_un_dato_externo_nunca_baja_el_nivel(tool: str, args: dict[str, Any], dirty: set[str], drop: bool) -> None:
    mine = accion(tool, **args)
    sources = {k: Source.EXTERNAL if k in dirty else Source.USER for k in args if not (drop and k in dirty)}
    mixed = replace(mine, sources=sources)
    worst = replace(mine, sources=dict.fromkeys(args, Source.EXTERNAL))
    assert nivel(base(), mine) <= nivel(base(), mixed) <= nivel(base(), worst)


@fuzz
@given(TOOLS, ARGS, st.sampled_from(Channel), LEVELS, st.sampled_from(["*", "correo.*", "apps.open", "*.leer"]))
def test_una_politica_de_nodo_canal_o_usuario_nunca_baja_el_nivel(
    tool: str, args: dict[str, Any], channel: Channel, level: str, pattern: str
) -> None:
    action = accion(tool, **args)
    rule = {"niveles": {pattern: level}}
    sections: list[dict[str, Any]] = [
        {"canales": {channel.value: rule}},
        {"nodos": {"local": rule}},
        {"nodos": {"perfil:pc": rule}},
        {"usuarios": {"ana": rule}},
    ]
    before = nivel(base(), action, channel)
    for section in sections:
        after = nivel(PolicyEngine(politicas(**section)), action, channel)
        assert after >= before
        if pattern == "*" and "\n" not in tool:
            assert after >= Level[level]


@fuzz
@given(st.sampled_from(sorted(POLITICAS["herramientas"])), LEVELS, ARGS)
def test_los_suelos_y_lo_prohibido_no_dependen_del_fichero(tool: str, level: str, args: dict[str, Any]) -> None:
    for family, floor in (("secretos.", Level.PROHIBIDO), ("shell.", Level.CONFIRMA), ("mensajes.", Level.DIRECTO)):
        name = family + tool.partition(".")[2]
        engine = PolicyEngine(politicas(herramientas={name: level}))
        assert nivel(engine, accion(name, **args)) >= max(floor, Level[level])
    secret = accion("correo.enviar", **{**args, "texto": SECRETO})
    assert nivel(base(), secret) is Level.PROHIBIDO


@cache
def root() -> Path:
    folder = Path(tempfile.mkdtemp()).resolve() / "Diogenes"
    folder.mkdir()
    return folder


SEPARATORS = st.sampled_from(["/", "\\", "//", "/./", "\\.\\", "/x/../"])
FOLDERS = [".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker"]
FILES = [".env", ".env.local", "id_rsa", "id_ed25519.pub", "a.pem", "a.key", "a.pfx", "a.kdbx", ".netrc"]
FILES += [".git-credentials", "credentials.json", "client_secret_1.json", "token_x.json", "politicas.json"]
FILES += ["confirmaciones.json"]
QUOTES = st.sampled_from(["", '"', "'"])


@fuzz
@given(
    st.sampled_from(FOLDERS + FILES),
    st.lists(SEPARATORS, min_size=3, max_size=3),
    st.sampled_from(["", " ", ".", "..", ". .", "  "]),
    QUOTES,
    st.sampled_from(["/home", "C:", "~", "$HOME", "%USERPROFILE%"]),
    st.lists(st.booleans(), min_size=24, max_size=24),
)
def test_una_ruta_protegida_lo_es_se_escriba_como_se_escriba(
    name: str, seps: list[str], tail: str, quote: str, start: str, flips: list[bool]
) -> None:
    cased = "".join(c.upper() if up else c for c, up in zip(name, flips, strict=False))
    path = f"{start}{seps[0]}datos{seps[1]}{cased}{tail}"
    assert is_protected_path(f"{quote}{path}{quote}", root()) is True
    if name in FOLDERS:
        assert is_protected_path(f"{quote}{path}{seps[2]}cosa.txt{quote}", root()) is True


@fuzz
@given(st.lists(st.from_regex(r"[a-z]{1,8}", fullmatch=True), min_size=1, max_size=4), QUOTES)
def test_una_ruta_normal_no_se_bloquea(parts: list[str], quote: str) -> None:
    path = "/datos/" + "/".join(f"x{p}" for p in parts) + ".txt"
    assert is_protected_path(f"{quote}{path}{quote}", root()) is False


@fuzz
@given(st.lists(st.sampled_from(["core", "data", "..", ".", "a b", "x.txt"]), max_size=6))
def test_dentro_de_diogenes_todo_esta_protegido(parts: list[str]) -> None:
    depth = 0
    for part in parts:
        depth += {"..": -1, ".": 0}.get(part, 1)
        assume(depth >= 0)
    assert is_protected_path("/".join([str(root()), *parts]), root()) is True


@fuzz
@given(st.text(max_size=80))
def test_los_detectores_no_revientan(text: str) -> None:
    for answer in (is_protected_path(text, root()), is_hidden_command(text), has_secret(text, (SECRETO,))):
        assert isinstance(answer, bool)


@fuzz
@given(
    st.text(alphabet=" abc.,:\n", max_size=20),
    st.text(min_size=8, max_size=24, alphabet="ABCDEFGHJKLMNPQRSTUVWXYZ23456789"),
    st.integers(0, 4),
)
def test_un_secreto_conocido_se_encuentra_siempre(around: str, secret: str, how: int) -> None:
    raw = secret.encode()
    shown = [secret, base64.b64encode(raw).decode(), raw.hex(), " ".join(secret), "-".join(secret)][how]
    assert has_secret(f"{around} {shown} {around}", (secret,)) is True
    assert has_secret(f"{around} nada", (secret,)) is False


# --- Auditoría ----------------------------------------------------------------------------------------------


@cache
def registro() -> tuple[Audit, Path, bytes]:
    file = Path(tempfile.mkdtemp()) / "auditoria.jsonl"
    audit = Audit(file, MemorySecrets(), "pc", clock=Reloj())
    origin = Origin(Channel.WEB, "ana")
    for n in range(6):
        audit.record(origin=origin, action=accion("x.y", n=n), level=Level.DIRECTO, result="hecho")
    return audit, file, file.read_bytes()


def leido(raw: bytes) -> Any:
    """Lo que dice el fichero, para no contar como cambio un espacio que no cambia nada."""
    try:
        return [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
    except ValueError:
        return None


@fuzz
@given(st.sampled_from(["cambia", "quita", "mete", "corta"]), st.integers(0, 10**6), st.binary(min_size=1))
def test_ninguna_mutacion_del_registro_pasa_por_buena(how: str, where: int, junk: bytes) -> None:
    audit, file, good = registro()
    at = where % len(good)
    bad = {
        "cambia": good[:at] + junk[:1] + good[at + 1 :],
        "quita": good[:at] + good[at + len(junk) :],
        "mete": good[:at] + junk + good[at:],
        "corta": good[:at],
    }[how]
    assume(leido(bad) != leido(good))
    try:
        file.write_bytes(bad)
        assert audit.verify() is not None
    finally:
        file.write_bytes(good)
    assert audit.verify() is None


def vuelve_a_codificar(value: Any, how: int) -> Any:
    """Otra forma de escribir (casi) lo mismo: ninguna vale como firma, hash o número de línea."""
    if isinstance(value, bool) or value is None:
        return int(value or 0)
    if isinstance(value, int | float):
        return [value + 1, str(value), float(value) if isinstance(value, int) else value - 1, -value - 1][how % 4]
    if isinstance(value, list | dict):
        return [None, str(value), [value], "x"][how % 4]
    last = chr(ord(value[-1]) ^ 1) if value else "x"
    return [
        *(value.swapcase(), value + "=", value.rstrip("=") + "==", " " + value, value + "\n"),
        *(value[:-1] + last, "0x" + value, value.replace("-", "+").replace("_", "/"), "0" + value),
    ][how % 9]


@fuzz
@given(st.integers(0, 5), st.integers(0, 10**6), st.integers(0, 35))
def test_la_firma_y_los_campos_solo_valen_en_su_forma_canonica(line: int, field: int, how: int) -> None:
    audit, file, good = registro()
    lines = good.splitlines(keepends=True)
    entry = json.loads(lines[line])
    name = sorted(entry)[field % len(entry)]
    changed = vuelve_a_codificar(entry[name], how)
    assume(json.dumps(changed) != json.dumps(entry[name]))
    lines[line] = json.dumps({**entry, name: changed}).encode() + b"\n"
    try:
        file.write_bytes(b"".join(lines))
        bad = audit.verify()
        assert bad is not None and bad <= line + 1
    finally:
        file.write_bytes(good)
    assert audit.verify() is None


@fuzz
@given(
    st.lists(st.sampled_from(["ana", "bea"]), min_size=1, max_size=8),
    st.integers(0, 7),
    st.sampled_from(["cambia", "borra", "repite"]),
    st.booleans(),
)
def test_la_numeracion_senala_la_primera_linea_mala(users: list[str], at: int, how: str, restart: bool) -> None:
    secrets, reloj = MemorySecrets(), Reloj()
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "auditoria.jsonl"
        audit = Audit(file, secrets, "pc", clock=reloj)
        for n, user in enumerate(users):
            if restart:
                audit = Audit(file, secrets, "pc", clock=reloj)
            action = replace(accion(f"cosa.numero{n}"), user=user)
            audit.record(origin=Origin(Channel.WEB, user), action=action, level=Level.LIBRE, result="hecho")
            assert audit.verify() is None
        assert [f"cosa.numero{n}" in str(e) for n, e in enumerate(audit.since(0))] == [True] * len(users)
        assert len(audit.since(0, user="bea")) == users.count("bea")
        assert len(audit.since(len(users) + 1)) == 0
        sizes = [len(audit.since(n)) for n in range(len(users) + 2)]
        assert sizes == sorted(sizes, reverse=True)
        lines = file.read_bytes().splitlines(keepends=True)
        at %= len(lines)
        if how == "cambia":
            lines[at] = lines[at].replace(b"cosa.numero", b"cosa.inocua")
        elif how == "borra":
            del lines[at]
        else:
            lines.insert(at + 1, lines[at])
        file.write_bytes(b"".join(lines))
        bad = audit.verify()
        # al borrar el final no hay línea que señalar, pero se nota
        assert bad is not None and (how != "cambia" or bad == at + 1)
        assert how != "repite" or bad == at + 2
        assert how != "borra" or at == len(lines) or bad == at + 1
