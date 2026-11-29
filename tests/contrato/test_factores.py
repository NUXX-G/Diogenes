"""Contrato de core.trust.factors: códigos temporales, de recuperación, passkeys y claves de dispositivo."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

pytest.importorskip("core.trust.factors")
pytest.importorskip("core.trust.guardian")

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

# isort: split
from core.trust.approvals import Factors
from core.trust.factors import DeviceKeys, Passkeys, Totp
from core.trust.secrets import MemorySecrets

# isort: split
from tests.contrato.apoyo import (
    EDDSA,
    ES256,
    RP_ID,
    RS256,
    WEB_ORIGIN,
    Llave,
    Reloj,
    SecretosEspia,
    b64url,
    codigo,
    codigo_malo,
    publica,
)

RETO = bytes(range(32))


@pytest.fixture
def reloj() -> Reloj:
    return Reloj()


@pytest.fixture
def secretos() -> SecretosEspia:
    return SecretosEspia()


# --- Código temporal ----------------------------------------------------------------------------------------


def test_alta_de_totp(secretos: SecretosEspia, reloj: Reloj) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    assert totp.configured is False and totp.verify("000000") is False
    uri = totp.enroll()
    assert uri.startswith("otpauth://totp/") and totp.configured is True
    with pytest.raises(PermissionError):
        totp.enroll()
    assert totp.verify(codigo(uri, reloj.now)) is True
    totp.remove()
    assert totp.configured is False
    reloj.avanza(60)
    assert totp.verify(codigo(uri, reloj.now)) is False
    assert totp.enroll() != uri


@pytest.mark.parametrize(("skew", "ok"), [(-90, False), (-60, False), (-30, True), (0, True), (30, True), (60, False)])
def test_la_ventana_es_de_un_paso_a_cada_lado(secretos: SecretosEspia, reloj: Reloj, skew: int, ok: bool) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    assert totp.verify(codigo(totp.enroll(), reloj.now + skew)) is ok


def test_cada_codigo_vale_una_vez_tambien_tras_reiniciar(secretos: SecretosEspia, reloj: Reloj) -> None:
    first = Totp(secretos, "ana", clock=reloj)
    uri = first.enroll()
    code = codigo(uri, reloj.now)
    assert first.verify(code) is True
    assert first.verify(code) is False
    assert Totp(secretos, "ana", clock=reloj).verify(code) is False
    assert Totp(secretos, "ana", clock=reloj).verify(codigo(uri, reloj.now + 30)) is True


def test_no_vale_un_codigo_anterior_al_ultimo_usado(secretos: SecretosEspia, reloj: Reloj) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    uri = totp.enroll()
    assert totp.verify(codigo(uri, reloj.now + 30)) is True
    assert totp.verify(codigo(uri, reloj.now)) is False
    reloj.avanza(60)
    assert totp.verify(codigo(uri, reloj.now)) is True


@pytest.mark.parametrize("restart", [False, True])
def test_cinco_fallos_seguidos_frenan_hasta_el_codigo_bueno(
    secretos: SecretosEspia, reloj: Reloj, restart: bool
) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    uri = totp.enroll()
    for _ in range(5):
        assert totp.verify(codigo_malo(uri, reloj.now)) is False
        totp = Totp(secretos, "ana", clock=reloj) if restart else totp
    assert totp.verify(codigo(uri, reloj.now)) is False
    reloj.avanza(295)
    assert totp.verify(codigo(uri, reloj.now)) is False
    reloj.avanza(606)
    assert totp.verify(codigo(uri, reloj.now)) is True


def test_cuatro_fallos_no_frenan_y_un_acierto_pone_la_cuenta_a_cero(secretos: SecretosEspia, reloj: Reloj) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    uri = totp.enroll()
    for _ in range(3):
        for _ in range(4):
            totp.verify(codigo_malo(uri, reloj.now))
        assert totp.verify(codigo(uri, reloj.now)) is True
        reloj.avanza(30)


def test_el_freno_y_el_secreto_son_de_cada_usuario(secretos: SecretosEspia, reloj: Reloj) -> None:
    ana, bea = Totp(secretos, "ana", clock=reloj), Totp(secretos, "bea", clock=reloj)
    uri_ana, uri_bea = ana.enroll(), bea.enroll()
    assert bea.verify(codigo(uri_ana, reloj.now)) is False
    for _ in range(6):
        ana.verify(codigo_malo(uri_ana, reloj.now))
    assert bea.verify(codigo(uri_bea, reloj.now)) is True


def test_espacios_y_guiones_se_ignoran(secretos: SecretosEspia, reloj: Reloj) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    code = codigo(totp.enroll(), reloj.now)
    assert totp.verify(f" {code[:3]}-{code[3:]} ") is True


@pytest.mark.parametrize("zero", ["٠", "०", "０", "𝟎"])
def test_solo_digitos_ascii(secretos: SecretosEspia, reloj: Reloj, zero: str) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    code = codigo(totp.enroll(), reloj.now)
    assert totp.verify("".join(chr(ord(zero) + int(d)) for d in code)) is False
    assert totp.verify(code) is True


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef", "-", "000000000000", None, 123456, b"123456", True])
def test_un_codigo_con_otra_forma_es_falso_y_no_revienta(secretos: SecretosEspia, reloj: Reloj, bad: Any) -> None:
    totp = Totp(secretos, "ana", clock=reloj)
    uri = totp.enroll()
    assert totp.verify(bad) is False
    assert totp.verify(codigo(uri, reloj.now)) is True


# --- Códigos de recuperación --------------------------------------------------------------------------------


@pytest.fixture
def factors(secretos: SecretosEspia, reloj: Reloj) -> Factors:
    return Factors(secretos, rp_id=RP_ID, origins=[WEB_ORIGIN], clock=reloj)


def test_diez_codigos_distintos_dificiles_de_adivinar_y_sin_guardar(secretos: SecretosEspia, factors: Factors) -> None:
    recovery = factors.recovery("ana")
    assert recovery.left == 0
    codes = recovery.generate()
    assert len(codes) == len(set(codes)) == 10 and recovery.left == 10
    plain = [c.replace("-", "").replace(" ", "").lower() for c in codes]
    alphabet = len(set("".join(plain)))
    assert min(len(c) for c in plain) * math.log2(alphabet) >= 50
    stored = "\n".join(secretos.escrito).lower()
    assert stored
    assert not any(c.lower() in stored or p in stored for c, p in zip(codes, plain, strict=True))


def test_cada_codigo_de_recuperacion_vale_una_vez(factors: Factors, reloj: Reloj, secretos: SecretosEspia) -> None:
    codes = factors.recovery("ana").generate()
    messy = f" {codes[0].swapcase().replace('-', ' ')} "
    assert factors.recovery("ana").use(messy) is True
    assert factors.recovery("ana").use(codes[0]) is False
    assert factors.recovery("ana").left == 9
    again = Factors(secretos, rp_id=RP_ID, origins=[WEB_ORIGIN], clock=reloj)
    assert again.recovery("ana").use(codes[0]) is False
    assert again.recovery("ana").use(codes[1]) is True
    assert again.recovery("ana").left == 8


def test_generar_otros_anula_los_anteriores(factors: Factors) -> None:
    old = factors.recovery("ana").generate()
    new = factors.recovery("ana").generate()
    assert not set(old) & set(new)
    assert factors.recovery("ana").use(old[0]) is False
    assert factors.recovery("ana").use(new[0]) is True


def test_los_codigos_de_uno_no_valen_a_otro(factors: Factors) -> None:
    ana, bea = factors.recovery("ana").generate(), factors.recovery("bea").generate()
    assert factors.recovery("bea").use(ana[0]) is False
    assert factors.recovery("bea").use(bea[0]) is True
    assert factors.recovery("ana").use(ana[0]) is True


@pytest.mark.parametrize("bad", ["", " ", "-", "0" * 10, "ñ" * 10, None, 5])
def test_un_codigo_de_recuperacion_inventado_no_vale(factors: Factors, bad: Any) -> None:
    codes = factors.recovery("ana").generate()
    assert factors.recovery("ana").use(bad) is False
    assert factors.recovery("ana").left == 10
    assert factors.recovery("ana").use(codes[0]) is True


def test_cinco_fallos_de_recuperacion_frenan(factors: Factors, reloj: Reloj, secretos: SecretosEspia) -> None:
    codes = factors.recovery("ana").generate()
    for n in range(5):
        assert factors.recovery("ana").use(f"inventado-{n}") is False
    assert factors.recovery("ana").use(codes[0]) is False
    again = Factors(secretos, rp_id=RP_ID, origins=[WEB_ORIGIN], clock=reloj)
    assert again.recovery("ana").use(codes[0]) is False
    assert again.recovery("ana").left == 10
    reloj.avanza(901)
    assert again.recovery("ana").use(codes[0]) is True


# --- Passkeys -----------------------------------------------------------------------------------------------


@pytest.fixture
def passkeys(secretos: SecretosEspia) -> Passkeys:
    return Passkeys(secretos, rp_id=RP_ID, origins=[WEB_ORIGIN])


@pytest.mark.parametrize("alg", [ES256, EDDSA, RS256])
def test_una_passkey_buena_vale(passkeys: Passkeys, secretos: SecretosEspia, alg: int) -> None:
    key = Llave(alg)
    passkeys.add("ana", key.id, key.der, alg, name="móvil")
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO)) is True
    again = Passkeys(secretos, rp_id=RP_ID, origins=[WEB_ORIGIN])
    assert again.verify("ana", key.id, challenge=RETO, **key.responde(RETO)) is True


def test_la_lista_no_ensena_claves_y_es_de_cada_usuario(passkeys: Passkeys) -> None:
    key = Llave()
    passkeys.add("ana", key.id, key.der, key.alg, name="móvil")
    (listed,) = passkeys.list("ana")
    assert "móvil" in str(listed) and key.id in str(listed)
    shown = str(listed)
    assert b64url(key.der) not in shown and key.der.hex() not in shown and b64url(key.der)[20:60] not in shown
    assert not any(isinstance(v, bytes) for v in listed.values())
    assert passkeys.list("bea") == []


FAKES: dict[str, dict[str, Any]] = {
    "registro": {"client": {"type": "webauthn.create"}},
    "sin tipo": {"client": {"type": None}},
    "otro reto": {"client": {"challenge": b64url(bytes(32))}},
    "reto vacio": {"client": {"challenge": ""}},
    "reto con relleno": {"client": {"challenge": b64url(RETO) + "="}},
    "reto que no es texto": {"client": {"challenge": 5}},
    "origen de phishing": {"client": {"origin": "https://diogenes.example.evil.example"}},
    "origen sin TLS": {"client": {"origin": "http://diogenes.example"}},
    "origen nulo": {"client": {"origin": None}},
    "origen en lista": {"client": {"origin": [WEB_ORIGIN]}},
    "otro puerto": {"client": {"origin": WEB_ORIGIN + ":8443"}},
    "desde otro sitio": {"client": {"crossOrigin": True}},
    "otro rp_id": {"rp_id": "evil.example"},
    "sin presencia": {"flags": 0x04},
    "sin verificacion": {"flags": 0x01},
    "sin bits": {"flags": 0x00},
    "corto": {"short": 1},
    "muy corto": {"short": 20},
    "vacio": {"short": 37},
    "cliente vacio": {"raw_client": b""},
    "cliente no JSON": {"raw_client": b"{"},
    "cliente lista": {"raw_client": b"[]"},
    "cliente nulo": {"raw_client": b"null"},
    "cliente no UTF-8": {"raw_client": b"\xff\xfe"},
    "cliente vacio en JSON": {"raw_client": b"{}"},
}


@pytest.mark.parametrize("fake", FAKES.values(), ids=FAKES.keys())
def test_una_passkey_falseada_no_vale(passkeys: Passkeys, fake: dict[str, Any]) -> None:
    key = Llave()
    passkeys.add("ana", key.id, key.der, key.alg)
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO, **fake)) is False
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO)) is True


@pytest.mark.parametrize("alg", [ES256, EDDSA, RS256])
def test_una_firma_de_otra_clave_o_cambiada_no_vale(passkeys: Passkeys, alg: int) -> None:
    key, thief = Llave(alg), Llave(alg, "ladrón")
    passkeys.add("ana", key.id, key.der, alg)
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO, signer=thief)) is False
    good = key.responde(RETO)
    for signature in (b"", b"\x00", good["signature"][:-1], good["signature"][:-1] + b"\x00\x01", b"\x00" * 64):
        assert passkeys.verify("ana", key.id, challenge=RETO, **{**good, "signature": signature}) is False
    changed = good["authenticator_data"][:-1] + b"\x63"
    assert passkeys.verify("ana", key.id, challenge=RETO, **{**good, "authenticator_data": changed}) is False
    spaced = good["client_data"] + b" "
    assert passkeys.verify("ana", key.id, challenge=RETO, **{**good, "client_data": spaced}) is False
    assert passkeys.verify("ana", key.id, challenge=RETO, **good) is True


def test_cross_origin_puede_faltar(passkeys: Passkeys) -> None:
    key = Llave()
    passkeys.add("ana", key.id, key.der, key.alg)
    raw = json.dumps({"type": "webauthn.get", "challenge": b64url(RETO), "origin": WEB_ORIGIN}).encode()
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO, raw_client=raw)) is True


def test_la_credencial_es_de_un_solo_usuario(passkeys: Passkeys) -> None:
    key, other = Llave(), Llave(name="otra")
    passkeys.add("ana", key.id, key.der, key.alg)
    passkeys.add("bea", other.id, other.der, other.alg)
    for user in ("bea", "", "nadie", "ANA"):
        assert passkeys.verify(user, key.id, challenge=RETO, **key.responde(RETO)) is False
    for user in ("ana", "bea"):
        with pytest.raises(ValueError):
            passkeys.add(user, key.id, other.der, other.alg)
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO)) is True
    assert passkeys.verify("ana", other.id, challenge=RETO, **key.responde(RETO)) is False


def test_revocar_es_solo_de_lo_propio(passkeys: Passkeys) -> None:
    key = Llave()
    passkeys.add("ana", key.id, key.der, key.alg)
    passkeys.revoke("bea", key.id)
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO)) is True
    passkeys.revoke("ana", key.id)
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO)) is False
    assert passkeys.list("ana") == []


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ([0, 0, 0], [True, True, True]),
        ([1, 2, 9], [True, True, True]),
        ([5, 5], [True, False]),
        ([5, 4], [True, False]),
        ([5, 0], [True, False]),
        ([0, 3, 0], [True, True, False]),
        ([5, 3, 6], [True, False, True]),
        ([2**32 - 1, 1], [True, False]),
    ],
)
def test_el_contador_solo_avanza(secretos: SecretosEspia, counts: list[int], expected: list[bool]) -> None:
    key = Llave()
    Passkeys(secretos, rp_id=RP_ID, origins=[WEB_ORIGIN]).add("ana", key.id, key.der, key.alg)
    results = []
    for count in counts:  # cada vez recién arrancado: el contador se guarda
        fresh = Passkeys(secretos, rp_id=RP_ID, origins=[WEB_ORIGIN])
        results.append(fresh.verify("ana", key.id, challenge=RETO, **key.responde(RETO, count=count)))
    assert results == expected


def test_una_firma_mala_no_mueve_el_contador(passkeys: Passkeys) -> None:
    key = Llave()
    passkeys.add("ana", key.id, key.der, key.alg)
    forged = key.responde(RETO, count=9999, signer=Llave(name="ladrón"))
    assert passkeys.verify("ana", key.id, challenge=RETO, **forged) is False
    assert passkeys.verify("ana", key.id, challenge=RETO, **key.responde(RETO, count=2)) is True


BAD_KEYS = {
    "P-384 como ES256": lambda: (publica(ec.generate_private_key(ec.SECP384R1())), ES256),
    "secp256k1 como ES256": lambda: (publica(ec.generate_private_key(ec.SECP256K1())), ES256),
    "Ed25519 como ES256": lambda: (Llave(EDDSA).der, ES256),
    "P-256 como EdDSA": lambda: (Llave().der, EDDSA),
    "P-256 como RS256": lambda: (Llave().der, RS256),
    "RSA de 1024": lambda: (publica(rsa.generate_private_key(65537, 1024)), RS256),
    "RSA como ES256": lambda: (Llave(RS256).der, ES256),
    "algoritmo none": lambda: (Llave().der, 0),
    "HMAC": lambda: (Llave().der, 5),
    "basura": lambda: (b"basura", ES256),
    "vacia": lambda: (b"", ES256),
    "Ed25519 en crudo": lambda: (ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw(), EDDSA),
}


@pytest.mark.parametrize("make", BAD_KEYS.values(), ids=BAD_KEYS.keys())
def test_una_clave_que_no_encaja_con_su_algoritmo_no_entra(passkeys: Passkeys, make: Any) -> None:
    der, alg = make()
    with pytest.raises(ValueError):
        passkeys.add("ana", "cred", der, alg)
    assert passkeys.list("ana") == []


# --- Dispositivos -------------------------------------------------------------------------------------------


def test_un_dispositivo_firma_solo_por_su_usuario_y_su_mensaje() -> None:
    devices = DeviceKeys(MemorySecrets())
    key, thief = Llave(), Llave(name="ladrón")
    devices.add("ana", "movil", key.der)
    devices.add("bea", "tableta", thief.der)
    signature = key.sign(b"hola")
    assert devices.verify("ana", "movil", b"hola", signature) is True
    assert devices.verify("ana", "movil", b"adios", signature) is False
    assert devices.verify("bea", "movil", b"hola", signature) is False
    assert devices.verify("bea", "tableta", b"hola", signature) is False
    assert devices.verify("ana", "tableta", b"hola", thief.sign(b"hola")) is False
    assert devices.verify("ana", "movil", b"hola", thief.sign(b"hola")) is False
    assert devices.verify("ana", "otro", b"hola", signature) is False
    assert devices.verify("ana", "movil", b"hola", b"") is False
    assert devices.verify("ana", "movil", b"hola", key.key.sign(b"hola", ec.ECDSA(hashes.SHA512()))) is False
    assert "movil" in str(devices.devices("ana")) and "movil" not in str(devices.devices("bea"))
    devices.revoke("ana", "movil")
    assert devices.verify("ana", "movil", b"hola", signature) is False
    assert "movil" not in str(devices.devices("ana"))


@pytest.mark.parametrize("make", [lambda: b"x", lambda: b"", lambda: Llave(EDDSA).der, lambda: Llave(RS256).der])
def test_un_dispositivo_solo_admite_claves_p256(make: Any) -> None:
    devices = DeviceKeys(MemorySecrets())
    with pytest.raises(ValueError):
        devices.add("ana", "movil", make())
    assert not devices.devices("ana")
