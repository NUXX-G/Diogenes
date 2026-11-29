"""Segundos factores, siempre de un usuario concreto: passkeys (WebAuthn), TOTP, códigos de recuperación y la app."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets as random
import struct
import time
from collections.abc import Callable
from typing import Any

import pyotp
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

from core.trust.secrets import SecretStore

Clock = Callable[[], float]
STEP = 30
MAX_FAILURES = 5
PAUSE = 300.0


class _Brake:
    """Cinco fallos seguidos paran los intentos cinco minutos, también en local y aunque se reinicie."""

    def __init__(self, secrets: SecretStore, name: str, clock: Clock) -> None:
        self._secrets = secrets
        self._name = name
        self._clock = clock

    def _state(self) -> tuple[int, float]:
        failures, until = json.loads(self._secrets.get(self._name) or "[0, 0]")
        return int(failures), float(until)

    def on(self) -> bool:
        return self._clock() < self._state()[1]

    def result(self, ok: bool) -> bool:
        failures, until = self._state()
        if ok:
            self._secrets.delete(self._name)
        elif failures + 1 >= MAX_FAILURES:
            self._secrets.set(self._name, json.dumps([0, self._clock() + PAUSE]))
        else:
            self._secrets.set(self._name, json.dumps([failures + 1, until]))
        return ok


class Totp:
    """RFC 6238. Cada código vale una vez, y nunca uno anterior al último usado."""

    def __init__(self, secrets: SecretStore, user: str, *, clock: Clock = time.time) -> None:
        self._secrets = secrets
        self._key, self._last = f"totp:{user}", f"totp_ultimo:{user}"
        self._user = user
        self._clock = clock
        self._brake = _Brake(secrets, f"totp_freno:{user}", clock)

    @property
    def configured(self) -> bool:
        return self._is_configured()

    def _is_configured(self) -> bool:
        return bool(self._secrets.get(self._key))

    def enroll(self) -> str:
        if self.configured:
            raise PermissionError("el TOTP ya está configurado")
        secret = pyotp.random_base32()
        self._secrets.set(self._key, secret)
        return pyotp.TOTP(secret).provisioning_uri(name=self._user, issuer_name="Diogenes")

    def remove(self) -> None:
        self._secrets.delete(self._key)

    def verify(self, code: str) -> bool:
        secret = self._secrets.get(self._key)
        if not isinstance(code, str) or not secret or self._brake.on():
            return False
        digits = re.sub(r"[\s-]", "", code)
        totp, current = pyotp.TOTP(secret), int(self._clock()) // STEP
        last = int(self._secrets.get(self._last) or 0)
        for counter in (current, current - 1, current + 1):
            good = re.fullmatch(r"[0-9]{6}", digits) and hmac.compare_digest(totp.generate_otp(counter), digits)
            if good and counter > last:
                self._secrets.set(self._last, str(counter))
                return self._brake.result(True)
        return self._brake.result(False)


class RecoveryCodes:
    """Diez códigos de un solo uso para imprimir. Solo se guarda su hash."""

    COUNT = 10
    _ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sin caracteres que se confundan al copiarlos

    def __init__(self, secrets: SecretStore, user: str, *, clock: Clock = time.time) -> None:
        self._secrets = secrets
        self._key = f"recuperacion:{user}"
        self._brake = _Brake(secrets, f"recuperacion_freno:{user}", clock)

    def _hash(self, code: str) -> str:
        plain = re.sub(r"[\s-]", "", code).upper()
        return hashlib.sha256(f"{self._key}:{plain}".encode()).hexdigest()

    def _load(self) -> list[str]:
        return list(json.loads(self._secrets.get(self._key) or "[]"))

    @property
    def left(self) -> int:
        return self._count()

    def _count(self) -> int:
        left = self._load()
        return len(left)

    def generate(self) -> list[str]:
        codes = ["".join(random.choice(self._ALPHABET) for _ in range(12)) for _ in range(self.COUNT)]
        self._secrets.set(self._key, json.dumps([self._hash(c) for c in codes]))
        return ["-".join((c[:4], c[4:8], c[8:])) for c in codes]

    def use(self, code: str) -> bool:
        if not isinstance(code, str) or self._brake.on():
            return False
        stored, wanted = self._load(), self._hash(code)
        left = [h for h in stored if not hmac.compare_digest(h, wanted)]
        self._secrets.set(self._key, json.dumps(left))
        return self._brake.result(len(left) < len(stored))


ES256, EDDSA, RS256 = -7, -8, -257


def _check(der: bytes, alg: int, signature: bytes, message: bytes) -> bool:
    """¿La firma es buena? False ante cualquier clave, algoritmo o dato raro."""
    try:
        key: Any = serialization.load_der_public_key(der)
        if alg == ES256 and isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1):
            key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        elif alg == EDDSA and isinstance(key, ed25519.Ed25519PublicKey):
            key.verify(signature, message)
        elif alg == RS256 and isinstance(key, rsa.RSAPublicKey) and key.key_size >= 2048:
            key.verify(signature, message, padding.PKCS1v15(), hashes.SHA256())
        else:
            return False
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError):
        return False
    return True


def _usable(der: bytes, alg: int) -> bool:
    try:
        key = serialization.load_der_public_key(der)
    except (UnsupportedAlgorithm, ValueError, TypeError):
        return False
    if isinstance(key, ec.EllipticCurvePublicKey):
        return alg == ES256 and isinstance(key.curve, ec.SECP256R1)
    if isinstance(key, rsa.RSAPublicKey):
        return alg == RS256 and key.key_size >= 2048
    return alg == EDDSA and isinstance(key, ed25519.Ed25519PublicKey)


class _Keys:
    """Claves públicas por usuario, guardadas en el almacén de secretos."""

    def __init__(self, secrets: SecretStore, name: str) -> None:
        self._secrets = secrets
        self._name = name

    def _load(self) -> dict[str, dict[str, Any]]:
        return dict(json.loads(self._secrets.get(self._name) or "{}"))

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self._secrets.set(self._name, json.dumps(data))

    def _add(self, user: str, id: str, der: bytes, alg: int, label: str) -> None:
        data = self._load()
        if not id or id in data or not _usable(der, alg):
            raise ValueError("clave no válida o repetida")
        key = base64.b64encode(der).decode()
        self._save({**data, id: {"usuario": user, "clave": key, "alg": alg, "nombre": label, "contador": 0}})

    def _get(self, user: str, id: str) -> dict[str, Any] | None:
        found = self._load().get(id)
        return found if found is not None and found["usuario"] == user else None

    def revoke(self, user: str, id: str) -> None:
        if self._get(user, id) is not None:
            self._save({k: v for k, v in self._load().items() if k != id})

    def list(self, user: str) -> list[dict[str, str]]:
        return [{"id": k, "nombre": v["nombre"]} for k, v in self._load().items() if v["usuario"] == user]


class Passkeys(_Keys):
    """WebAuthn: la firma cubre el reto (la acción exacta), el origen y que el dispositivo verificó a la persona."""

    USER_PRESENT, USER_VERIFIED = 0x01, 0x04

    def __init__(
        self, secrets: SecretStore, *, rp_id: str, origins: frozenset[str] | set[str] | tuple[str, ...]
    ) -> None:
        super().__init__(secrets, "passkeys")
        self._rp_hash = hashlib.sha256(rp_id.encode()).digest()
        self._origins = frozenset(origins)

    def add(self, user: str, credential_id: str, public_key_der: bytes, alg: int, name: str = "") -> None:
        self._add(user, credential_id, public_key_der, alg, name)

    def verify(
        self,
        user: str,
        credential_id: str,
        *,
        challenge: bytes,
        client_data: bytes,
        authenticator_data: bytes,
        signature: bytes,
    ) -> bool:
        blobs = (challenge, client_data, authenticator_data, signature)
        if not isinstance(credential_id, str) or not all(isinstance(b, bytes) for b in blobs):
            return False
        found = self._get(user, credential_id)
        if found is None or not self._client_ok(client_data, challenge) or len(authenticator_data) < 37:
            return False
        rp_hash, flags, counter = struct.unpack(">32sBI", authenticator_data[:37])
        required = self.USER_PRESENT | self.USER_VERIFIED
        if not hmac.compare_digest(rp_hash, self._rp_hash) or flags & required != required:
            return False
        if (counter or found["contador"]) and counter <= found["contador"]:
            return False  # credencial clonada o firma repetida
        signed = authenticator_data + hashlib.sha256(client_data).digest()
        if not _check(base64.b64decode(found["clave"]), found["alg"], signature, signed):
            return False
        self._save({**self._load(), credential_id: {**found, "contador": counter}})
        return True

    def _client_ok(self, client_data: bytes, challenge: bytes) -> bool:
        try:
            data = json.loads(client_data)
        except (ValueError, RecursionError):
            return False
        if not isinstance(data, dict):
            return False
        challenged, origin = data.get("challenge"), data.get("origin")
        expected = base64.urlsafe_b64encode(challenge).rstrip(b"=").decode()
        return (
            data.get("type") == "webauthn.get"
            and isinstance(challenged, str)
            and hmac.compare_digest(challenged.encode(), expected.encode())
            and isinstance(origin, str)
            and origin in self._origins
            and data.get("crossOrigin", False) is False
        )


class DeviceKeys(_Keys):
    """Claves P-256 del Keystore de Android (extra, si existe la app nativa)."""

    def __init__(self, secrets: SecretStore) -> None:
        super().__init__(secrets, "dispositivos")

    def add(self, user: str, device: str, der: bytes) -> None:
        self._add(user, device, der, ES256, device)

    def devices(self, user: str) -> list[str]:
        return [item["id"] for item in self.list(user)]

    def verify(self, user: str, device: str, message: bytes, signature: bytes) -> bool:
        if not isinstance(device, str) or not isinstance(signature, bytes):
            return False
        found = self._get(user, device)
        return found is not None and _check(base64.b64decode(found["clave"]), ES256, signature, message)


class Factors:
    """Los factores de todos los usuarios, para la central de aprobaciones."""

    def __init__(
        self,
        secrets: SecretStore,
        *,
        rp_id: str,
        origins: frozenset[str] | set[str] | tuple[str, ...],
        clock: Clock = time.time,
    ) -> None:
        self._secrets = secrets
        self._clock = clock
        self.passkeys = Passkeys(secrets, rp_id=rp_id, origins=origins)
        self.devices = DeviceKeys(secrets)

    def totp(self, user: str) -> Totp:
        return Totp(self._secrets, user, clock=self._clock)

    def recovery(self, user: str) -> RecoveryCodes:
        return RecoveryCodes(self._secrets, user, clock=self._clock)
