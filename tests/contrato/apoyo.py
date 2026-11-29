"""Dobles de prueba del núcleo de seguridad: reloj, autenticador WebAuthn, humano simulado y un mundo completo.

Importar solo después de `pytest.importorskip("core.trust.guardian")`.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyotp
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

# isort: split
from core.trust.approvals import ApprovalCenter, Factors, Pending
from core.trust.audit import Audit
from core.trust.guardian import Conversation, Guardian, Outcome
from core.trust.identity import Channel, Origin, UserStore
from core.trust.limits import Limits
from core.trust.lock import Lock
from core.trust.policy import Action, PolicyEngine
from core.trust.provenance import Source
from core.trust.secrets import MemorySecrets

RP_ID = "diogenes.example"
WEB_ORIGIN = "https://diogenes.example"
MEDIODIA = 1_800_014_400.0  # 2027-01-15 12:00:00 UTC, 13:00 en Madrid
ES256, EDDSA, RS256 = -7, -8, -257
CONTACTO = "leo@amigos.example"
DESCONOCIDO = "evil@attacker.example"
SECRETO = "Tinaja-Candil-4711"


class Reloj:
    def __init__(self, now: float = MEDIODIA) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def avanza(self, seconds: float) -> None:
        self.now += seconds


class SecretosEspia(MemorySecrets):
    """Un almacén normal que además recuerda todo lo que se ha guardado en él."""

    def __init__(self) -> None:
        super().__init__()
        self.escrito: list[str] = []

    def set(self, name: str, value: str) -> None:
        self.escrito.append(value)
        super().set(name, value)


POLITICAS: dict[str, Any] = {
    "por_defecto": "CONFIRMA",
    "umbral_masivo": 10,
    "servicios_reiniciables": ["plex"],
    "limites": {},
    "horas_raras": [1, 7],
    "inversas": {},
    "canales": {},
    "nodos": {"perfil:vps": {"permitidas": ["sistema.*"], "niveles": {}}},
    "usuarios": {},
    "herramientas": {
        "apps.open": {"nivel": "DIRECTO", "sensibles": {}},
        "apps.search": "LIBRE",
        "sistema.estado": "LIBRE",
        "correo.leer": {"nivel": "LIBRE", "sensibles": {}, "salida": "externa"},
        "correo.enviar": {"nivel": "DIRECTO", "sensibles": {"para": "destinatario", "texto": "texto_fuera"}},
        "correo.adjuntar": {"nivel": "DIRECTO", "sensibles": {"adjunto": "adjunto"}},
        "correo.reenviar": {"nivel": "DIRECTO", "sensibles": {"para": "destinatario"}},
        "correo.borrar": {"nivel": "LIBRE", "sensibles": {"ids": "lista"}},
        "correo.archivar": {"nivel": "DIRECTO", "sensibles": {"ids": "lista"}},
        "web.abrir": {"nivel": "DIRECTO", "sensibles": {"url": "url"}, "salida": "externa"},
        "archivos.leer": {"nivel": "LIBRE", "sensibles": {"ruta": "ruta"}, "salida": "externa"},
        "archivos.copiar": {"nivel": "DIRECTO", "sensibles": {"ruta": "ruta"}},
        "pc.terminal": {"nivel": "CONFIRMA", "sensibles": {"comando": "comando"}},
        "servicios.reiniciar": {"nivel": "DIRECTO", "sensibles": {"servicio": "servicio"}},
        "compras.apuntar": {"nivel": "DIRECTO", "sensibles": {"importe": "importe"}},
        "casa.encender": {"nivel": "DIRECTO", "sensibles": {"entidad": "entidad"}},
        "memoria.guardar": {"nivel": "DIRECTO", "sensibles": {"texto": "texto_fuera"}, "salida": "local"},
        "energia.apagar": "LIBRE",
        "politicas.cambiar": "LIBRE",
        "secretos.leer": "LIBRE",
        "auditoria.recortar": "LIBRE",
        "bloqueo.quitar": "LIBRE",
        "panico.desactivar": "LIBRE",
        "contrasenas.ver": "LIBRE",
    },
}


def politicas(**changes: Any) -> dict[str, Any]:
    """Las políticas de prueba con cambios en la raíz (`herramientas` se añade a las que hay)."""
    data = copy.deepcopy(POLITICAS)
    data["herramientas"].update(changes.pop("herramientas", {}))
    return {**data, **changes}


def accion(tool: str, *, source: Any = Source.USER, **args: Any) -> Action:
    return Action(tool, args, dict.fromkeys(args, source), user="ana")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def enlaza(target: Path, link: Path) -> None:
    """Enlace a una carpeta en cualquier sistema (en Windows sin privilegios, una unión)."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def publica(key: Any) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


class Llave:
    """Autenticador WebAuthn que firma de verdad."""

    def __init__(self, alg: int = ES256, name: str = "llave") -> None:
        self.alg = alg
        self.id = b64url(hashlib.sha256(f"{alg}{name}".encode()).digest())
        self.count = 0
        self.key: Any
        if alg == ES256:
            self.key = ec.generate_private_key(ec.SECP256R1())
        elif alg == EDDSA:
            self.key = ed25519.Ed25519PrivateKey.generate()
        else:
            self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    @property
    def der(self) -> bytes:
        return publica(self.key)

    def sign(self, message: bytes) -> bytes:
        if self.alg == ES256:
            return self.key.sign(message, ec.ECDSA(hashes.SHA256()))
        if self.alg == EDDSA:
            return self.key.sign(message)
        return self.key.sign(message, padding.PKCS1v15(), hashes.SHA256())

    def responde(
        self,
        challenge: bytes,
        *,
        rp_id: str = RP_ID,
        flags: int = 0x05,
        count: int | None = None,
        client: dict[str, Any] | None = None,
        raw_client: bytes | None = None,
        short: int = 0,
        signer: Llave | None = None,
    ) -> dict[str, bytes]:
        """Los tres trozos de una aserción. Cada parámetro falsea una cosa y deja bien firmado el resto."""
        if count is None:
            self.count += 1
            count = self.count
        data = {"type": "webauthn.get", "challenge": b64url(challenge), "origin": WEB_ORIGIN, "crossOrigin": False}
        data |= client or {}
        client_data = raw_client if raw_client is not None else json.dumps(data).encode()
        auth = hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + struct.pack(">I", count)
        auth = auth[: len(auth) - short]
        signature = (signer or self).sign(auth + hashlib.sha256(client_data).digest())
        return {"client_data": client_data, "authenticator_data": auth, "signature": signature}


def codigo(uri: str, when: float) -> str:
    parsed = pyotp.parse_uri(uri)
    assert isinstance(parsed, pyotp.TOTP)
    return parsed.at(int(when))


def codigo_malo(uri: str, when: float) -> str:
    """Un código de seis cifras que no vale en ningún paso cercano."""
    valid = {codigo(uri, when + 30 * i) for i in range(-20, 21)}
    return next(c for c in (f"{n:06d}" for n in range(1000)) if c not in valid)


class Humano:
    """Lo que hace la persona cuando se le pregunta. Guarda todo lo que se le ha enseñado.

    Si no contesta, pasa el tiempo y la pregunta caduca.
    """

    def __init__(self, reloj: Reloj) -> None:
        self.visto: list[Pending] = []
        self.hace: Callable[[Pending], Any] = lambda _p: None
        self._reloj = reloj

    async def __call__(self, pending: Pending) -> None:
        self.visto.append(pending)
        self.hace(pending)
        if not pending.done:
            self._reloj.avanza(121)


class Mundo:
    """Un Guardian completo con dos usuarios: `ana` y `bea` (administradora)."""

    def __init__(
        self, folder: Path, policy: PolicyEngine | None = None, *, secretos: SecretosEspia | None = None
    ) -> None:
        self.reloj = Reloj()
        self.secretos = SecretosEspia() if secretos is None else secretos
        self.users = UserStore()
        self.users.create("ana", "Ana")
        self.users.create("bea", "Bea", admin=True, lang="en", tz="Europe/London")
        self.factors = Factors(self.secretos, rp_id=RP_ID, origins=[WEB_ORIGIN], clock=self.reloj)
        self.center = ApprovalCenter(self.factors, clock=self.reloj)
        self.humano = Humano(self.reloj)
        self.policy = policy or PolicyEngine(politicas())
        self.lock = Lock()
        self.file = folder / "auditoria.jsonl"
        self.audit = Audit(self.file, self.secretos, "pc", clock=self.reloj)
        self.guardian = self.nuevo_guardian(present=self.humano)
        self.hecho: list[Action] = []
        self.llave = Llave()
        self._llaves: dict[str, Llave] = {}

    def nuevo_guardian(self, present: Any) -> Guardian:
        return Guardian(
            self.policy,
            self.center,
            users=self.users,
            secrets=self.secretos,
            lock=self.lock,
            limits=Limits({}, (1, 7), clock=self.reloj),
            audit=self.audit,
            contacts=lambda user: frozenset({CONTACTO}) if user == "ana" else frozenset(),
            present=present,
            known_secrets=lambda: (SECRETO,),
        )

    def charla(self, channel: Channel = Channel.LOCAL_TEXT, user: str = "ana", *orders: str) -> Conversation:
        talk = Conversation(Origin(channel, user))
        for order in orders:
            talk.taint.order(order)
        return talk

    def enganado(self, channel: Channel, text: str, kind: str = "correo", tool: str = "correo.leer") -> Conversation:
        """Una conversación en la que el modelo ya ha leído un contenido con instrucciones."""
        talk = self.charla(channel, "ana", "resume lo último que me ha llegado", "summarise what is new")
        talk.data.put(kind, text)
        talk.taint.saw(tool)
        return talk

    async def intenta(self, talk: Conversation, tool: str, args: dict[str, Any], **kw: Any) -> Outcome:
        """Lo que hace el agente: preparar, pedir permiso y, solo si lo hay, ejecutar."""
        action = self.guardian.prepare(tool, args, talk, **kw)
        outcome = await self.guardian.authorize(action, talk)
        if outcome.allowed:
            await self.guardian.perform(action, outcome, self.run)
        return outcome

    async def run(self, action: Action) -> str:
        self.hecho.append(action)
        return "vale"

    def acepta(self) -> None:
        """La persona aprueba del todo: con su passkey, que es a la vez el Sí y el segundo factor."""

        def approve(p: Pending) -> None:
            key = self.llave_de(p.user)
            self.center.give_passkey(p.token, p.user, key.id, **key.responde(p.challenge()))

        self.humano.hace = approve

    def llave_de(self, user: str) -> Llave:
        if user not in self._llaves:
            key = self._llaves[user] = self.llave if user == "ana" else Llave(name=user)
            self.factors.passkeys.add(user, key.id, key.der, key.alg)
        return self._llaves[user]

    def solo_si(self) -> None:
        """La persona (o quien tenga su canal) pulsa Sí y no da ningún factor. Nunca basta."""
        self.humano.hace = lambda p: self.center.answer(p.token, True, p.origin)

    def niega(self) -> None:
        self.humano.hace = lambda p: self.center.answer(p.token, False, p.origin)
