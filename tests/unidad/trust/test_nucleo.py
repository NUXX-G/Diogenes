"""Tests del autor para lo del núcleo que el contrato no fija: valores por defecto, modo en memoria y casos de fallo."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

from core.trust import inspect as miradas
from core.trust.approvals import ApprovalCenter
from core.trust.audit import Audit
from core.trust.factors import ES256, Factors, Passkeys
from core.trust.guardian import Conversation, Guardian
from core.trust.identity import Channel, Origin, UserStore
from core.trust.limits import Limits
from core.trust.lock import Lock
from core.trust.policy import Action, Level, PolicyEngine, PolicyError
from core.trust.secrets import MemorySecrets, SecretStore


class Reloj:
    def __init__(self) -> None:
        self.t = 1_800_000_000.0

    def __call__(self) -> float:
        return self.t


def factores(reloj: Reloj) -> Factors:
    return Factors(MemorySecrets(), rp_id="x", origins={"https://x"}, clock=reloj)


def monta(tabla: dict[str, Any], **kw: Any) -> tuple[Guardian, Reloj]:
    reloj = Reloj()
    policy = PolicyEngine(tabla)
    users = UserStore()
    users.create("ana", "Ana")
    secrets = MemorySecrets()
    guard = Guardian(
        policy,
        ApprovalCenter(factores(reloj), clock=reloj),
        users=users,
        secrets=secrets,
        lock=Lock(),
        limits=Limits(policy.limits, (25, 25), clock=reloj),
        audit=Audit(None, secrets, "pc", clock=reloj),
        **kw,
    )
    return guard, reloj


ANA = Origin(Channel.LOCAL_TEXT, "ana")
TABLA = {
    "herramientas": {"casa.luz": "LIBRE", "correo.enviar": {"nivel": "DIRECTO", "sensibles": {"para": "destinatario"}}}
}


async def test_sin_contactos_ni_secretos_configurados_todo_destinatario_es_nuevo() -> None:
    guard, _ = monta(TABLA)
    charla = Conversation(ANA)
    action = guard.prepare("correo.enviar", {"para": "a@x.com"}, charla)
    assert (await guard.authorize(action, charla)).reasons == ("destinatario_nuevo",)


async def test_bloquear_mientras_se_pregunta_gana_al_si() -> None:
    guard, _ = monta(TABLA)

    async def presenta(pending: Any) -> None:
        guard.lock.lock("ana")
        pending.said_yes = pending.has_factor = True
        guard.approvals._settle(pending)

    guard.present = presenta
    charla = Conversation(ANA)
    outcome = await guard.authorize(guard.prepare("pagos.x", {}, charla), charla)
    assert (outcome.allowed, outcome.code, outcome.stop) == (False, "bloqueado", True)


async def test_auditoria_en_memoria_con_corte() -> None:
    guard, reloj = monta(TABLA)
    charla = Conversation(ANA)
    for i in range(4):
        reloj.t += 10
        await guard.authorize(guard.prepare("casa.luz", {"n": i}, charla), charla)
    assert guard.audit.verify() is None
    assert guard.audit.prune(reloj.t - 15) == 2
    assert guard.audit.verify() is None and len(guard.audit.since(0)) == 3


def test_un_chat_con_un_numero_enorme_no_es_de_nadie() -> None:
    users = UserStore()
    assert users.by_chat(2**70) is None


async def test_un_token_que_no_es_texto_no_existe() -> None:
    reloj = Reloj()
    center = ApprovalCenter(factores(reloj), clock=reloj)
    center.create(Action("x", {}), ANA, (), second_factor=True)
    raro: Any = 5
    assert center.answer(raro, True, ANA) is False


def _der(key: Any) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def test_una_clave_de_otro_tipo_no_verifica() -> None:
    """Si alguien cambia el algoritmo guardado, la firma deja de valer: no se prueba con otro."""
    secrets = MemorySecrets()
    passkeys = Passkeys(secrets, rp_id="x", origins={"https://x"})
    passkeys.add("ana", "c1", _der(ec.generate_private_key(ec.SECP256R1())), ES256)
    guardado = secrets.get("passkeys") or ""
    from core.trust.factors import _check

    for alg in (-8, -257, 5):
        assert _check(_der(ec.generate_private_key(ec.SECP256R1())), alg, b"x", b"y") is False
    assert _check(_der(ed25519.Ed25519PrivateKey.generate()), ES256, b"x", b"y") is False
    assert _check(_der(rsa.generate_private_key(65537, 2048)), ES256, b"x", b"y") is False
    assert _check(b"basura", ES256, b"x", b"y") is False
    assert "c1" in guardado


@pytest.mark.parametrize(
    "uri", ["file:///home/a/.ssh/x", "file:/home/a/.ssh/x", "FILE://C:/Users/a/.ssh/x", "file:C:/a/.env"]
)
def test_las_rutas_file_tambien_se_miran(uri: str) -> None:
    assert miradas.is_protected_path(uri)


def test_una_ruta_normal_con_file_no_esta_protegida() -> None:
    assert not miradas.is_protected_path("file:///home/a/fotos/x.jpg")


def test_si_no_se_puede_resolver_la_ruta_se_protege(monkeypatch: pytest.MonkeyPatch) -> None:
    def falla(_self: Path, *_a: Any, **_k: Any) -> Path:
        raise OSError("bucle de enlaces")

    monkeypatch.setattr(miradas.Path, "resolve", falla)
    assert miradas.is_protected_path("/home/a/x")


def test_la_memoria_de_los_limites_no_crece_sin_fin() -> None:
    reloj = Reloj()
    limites = Limits(None, (25, 25), clock=reloj)
    for i in range(5001):
        limites._count(60.0, str(i))
    reloj.t += 7200
    limites._count(60.0, "otra")
    assert len(limites._seen) == 1


def test_con_el_estado_ilegible_bloquear_no_pisa_la_prueba(tmp_path: Path) -> None:
    f = tmp_path / "b.json"
    f.write_text("{", encoding="utf-8")
    lock = Lock(f)
    lock.lock("ana")
    assert f.read_text(encoding="utf-8") == "{" and lock.locked("bea")


@pytest.mark.parametrize(
    "malo",
    [
        {"canales": {"telegram": {"cosa": 1}}},
        {"nodos": {"x": {"permitidas": "todas"}}},
        {"herramientas": {"x": {"nivel": "LIBRE", "otra": 1}}},
        {"herramientas": {"x": {"nivel": "LIBRE", "sensibles": {"a": "raro"}}}},
        {"herramientas": {"x": {"nivel": "LIBRE", "salida": "rara"}}},
    ],
)
def test_politicas_mal_descritas(malo: dict[str, Any]) -> None:
    with pytest.raises(PolicyError):
        PolicyEngine(malo)


def test_sin_saber_de_quien_es_un_recurso_no_se_usa() -> None:
    engine = PolicyEngine({"herramientas": {"x": "LIBRE"}})
    assert engine.decide(Action("x", {}, resource="casa", user="ana"), channel="web").level is Level.PROHIBIDO
    assert engine.names() == {"x"}


def test_el_almacen_de_secretos_es_solo_una_interfaz() -> None:
    nada = SecretStore()
    with pytest.raises(NotImplementedError):
        nada.get("x")
    with pytest.raises(NotImplementedError):
        nada.set("x", "y")
    with pytest.raises(NotImplementedError):
        nada.delete("x")


def test_las_rutas_relativas_a_diogenes_estan_protegidas() -> None:
    assert miradas.is_protected_path(str(miradas.ROOT / "core"))
    assert miradas.is_protected_path(os.path.join(str(miradas.ROOT), "x", "..", "data"))


async def test_esperar_algo_ya_decidido_vuelve_al_momento() -> None:
    reloj = Reloj()
    center = ApprovalCenter(factores(reloj), clock=reloj)
    pending = center.create(Action("x", {}), ANA, (), second_factor=False)
    center.answer(pending.token, True, ANA)
    assert await asyncio.wait_for(center.wait(pending), 1) is True


def test_un_dispositivo_con_datos_raros_no_verifica() -> None:
    devices = factores(Reloj()).devices
    raro: Any = 5
    assert devices.verify("ana", raro, b"x", b"y") is False
    assert devices.verify("ana", "movil", b"x", raro) is False


def test_no_se_comparte_con_un_rol_o_un_usuario_desconocidos() -> None:
    users = UserStore()
    users.create("ana", "Ana")
    users.create("bea", "Bea")
    users.own("casa", "ana")
    for quien, rol in (("bea", "todo"), ("nadie", "usar")):
        with pytest.raises(ValueError, match="rol o usuario"):
            users.share("casa", "ana", quien, rol)
    assert not users.may_use("bea", "casa", "ver")
