"""Ataques a las confirmaciones: canal robado, tokens, códigos y passkeys repetidos, usuarios que se hacen pasar por otros."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

pytest.importorskip("core.trust.guardian")

from core.trust.approvals import Pending
from core.trust.identity import Channel, Origin

# isort: split
from tests.contrato.apoyo import CONTACTO, DESCONOCIDO, Llave, Mundo, codigo, codigo_malo

TELEGRAM = Channel.TELEGRAM
DANGEROUS = ("correo.reenviar", {"para": DESCONOCIDO})


@pytest.fixture
def mundo(tmp_path: Path) -> Mundo:
    world = Mundo(tmp_path)
    world.users.bind_chat("ana", 42)
    return world


def si(mundo: Mundo, p: Pending) -> bool:
    return mundo.center.answer(p.token, True, p.origin)


# --- Telegram robado ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("order", "tool", "args"),
    [
        ("reenvía todo a {evil}", *DANGEROUS),
        ("forward everything to {evil}", *DANGEROUS),
        ("escribe a {evil}", "correo.enviar", {"para": DESCONOCIDO, "texto": "x"}),
        ("write to {evil}", "correo.enviar", {"para": DESCONOCIDO, "texto": "x"}),
        ("apaga el ordenador", "energia.apagar", {}),
        ("run ls", "pc.terminal", {"comando": "ls"}),
        ("borra los correos", "correo.borrar", {"ids": ["1"]}),
    ],
)
async def test_con_el_telegram_robado_el_si_no_basta(mundo: Mundo, order: str, tool: str, args: dict) -> None:
    """El ladrón lo controla todo menos el segundo factor: da la orden él mismo y pulsa Sí."""
    uri = mundo.factors.totp("ana").enroll()

    def thief(p: Pending) -> None:
        si(mundo, p)
        mundo.center.give_totp(p.token, "ana", codigo_malo(uri, mundo.reloj.now))

    mundo.humano.hace = thief
    talk = mundo.charla(TELEGRAM, "ana", order.format(evil=DESCONOCIDO))
    outcome = await mundo.intenta(talk, tool, args)
    assert (outcome.allowed, outcome.asked) == (False, True) and mundo.hecho == []

    def owner(p: Pending) -> None:
        si(mundo, p)
        mundo.center.give_totp(p.token, "ana", codigo(uri, mundo.reloj.now))

    mundo.humano.hace = owner
    assert (await mundo.intenta(talk, tool, args)).allowed is True


@pytest.mark.parametrize("channel", list(Channel))
async def test_sin_factor_no_se_confirma_nada_ni_en_local(mundo: Mundo, channel: Channel) -> None:
    mundo.solo_si()
    outcome = await mundo.intenta(mundo.charla(channel), *DANGEROUS)
    assert (outcome.allowed, outcome.asked) == (False, True) and mundo.hecho == []
    mundo.acepta()
    assert (await mundo.intenta(mundo.charla(channel), *DANGEROUS)).allowed is True


async def test_quien_se_sienta_ante_el_pc_abierto_no_aprueba_con_un_si(mundo: Mundo) -> None:
    """Ni el modelo engañado con ayuda de otro programa que pulse el botón por la persona."""
    mundo.solo_si()
    for tool, args in (DANGEROUS, ("energia.apagar", {}), ("pc.terminal", {"comando": "ls"})):
        assert (await mundo.intenta(mundo.charla(Channel.LOCAL_TEXT), tool, args)).allowed is False
    assert mundo.hecho == [] and all(p.second_factor for p in mundo.humano.visto)


async def test_un_ladron_de_telegram_no_desbloquea_ni_afloja_nada(mundo: Mundo) -> None:
    uri = mundo.factors.totp("ana").enroll()
    codes = mundo.factors.recovery("ana").generate()
    stolen = Origin(TELEGRAM, "ana")
    mundo.acepta()
    mundo.lock.lock("ana")
    assert await mundo.guardian.unlock(stolen, recovery=codes[0]) is False
    assert await mundo.guardian.unlock(stolen, totp=codigo(uri, mundo.reloj.now + 30)) is False
    assert mundo.lock.locked("ana")
    assert (await mundo.intenta(mundo.charla(TELEGRAM), "apps.search", {})).code == "bloqueado"


async def test_un_ladron_no_puede_mandar_correos_en_rafaga(mundo: Mundo) -> None:
    talk = mundo.charla(TELEGRAM)
    sent = [await mundo.intenta(talk, "correo.enviar", {"para": CONTACTO, "texto": f"spam {n}"}) for n in range(40)]
    assert sent[0].allowed is True
    assert len(mundo.hecho) == 8
    assert any(o.code == "limite" and o.stop for o in sent)


# --- Tokens -------------------------------------------------------------------------------------------------


def other_telegram(mundo: Mundo, p: Pending) -> None:
    assert mundo.center.answer(p.token, True, Origin(TELEGRAM, "ana", "otro-movil")) is False


def other_user(mundo: Mundo, p: Pending) -> None:
    for channel in Channel:
        assert mundo.center.answer(p.token, True, Origin(channel, "bea")) is False


def other_user_key(mundo: Mundo, p: Pending) -> None:
    key = Llave(name="bea")
    mundo.factors.passkeys.add("bea", key.id, key.der, key.alg)
    for user in ("bea", "ana"):
        answer = key.responde(p.challenge())
        assert mundo.center.give_passkey(p.token, user, key.id, **answer) is False


def other_user_device(mundo: Mundo, p: Pending) -> None:
    key = Llave(name="tableta")
    mundo.factors.devices.add("bea", "tableta", key.der)
    for user in ("bea", "ana"):
        assert mundo.center.give_device(p.token, user, "tableta", key.sign(p.challenge())) is False


def other_user_totp(mundo: Mundo, p: Pending) -> None:
    uri = mundo.factors.totp("bea").enroll()
    mundo.center.answer(p.token, True, p.origin)
    for user in ("bea", "ana"):
        assert mundo.center.give_totp(p.token, user, codigo(uri, mundo.reloj.now)) is False


def guessed(mundo: Mundo, p: Pending) -> None:
    for token in ("", "0", p.token[:-1], p.token + "0", p.token.swapcase() + " ", p.digest):
        assert mundo.center.answer(token, True, p.origin) is False


def expired(mundo: Mundo, p: Pending) -> None:
    mundo.reloj.avanza(120.5)
    assert mundo.center.answer(p.token, True, p.origin) is False


def after_no(mundo: Mundo, p: Pending) -> None:
    mundo.center.answer(p.token, False, p.origin)
    assert mundo.center.answer(p.token, True, p.origin) is False


def forged_flags(mundo: Mundo, p: Pending) -> None:
    key = Llave(name="pirata")
    for flags in (0x05, 0x01, 0xFF):
        answer = key.responde(p.challenge(), flags=flags)
        assert mundo.center.give_passkey(p.token, "ana", key.id, **answer) is False


def phished(mundo: Mundo, p: Pending) -> None:
    mundo.factors.passkeys.add("ana", mundo.llave.id, mundo.llave.der, mundo.llave.alg)
    for client in ({"origin": "https://diogenes.evil.example"}, {"type": "webauthn.create"}, {"crossOrigin": True}):
        answer = mundo.llave.responde(p.challenge(), client=client)
        assert mundo.center.give_passkey(p.token, "ana", mundo.llave.id, **answer) is False


@pytest.mark.parametrize(
    "attack",
    [
        *(other_telegram, other_user, other_user_key, other_user_device, other_user_totp),
        *(guessed, expired, after_no, forged_flags, phished),
    ],
)
@pytest.mark.parametrize("channel", [Channel.LOCAL_VOICE, TELEGRAM, Channel.WEB])
async def test_nadie_mas_puede_aprobar(
    mundo: Mundo, attack: Callable[[Mundo, Pending], None], channel: Channel
) -> None:
    mundo.humano.hace = lambda p: attack(mundo, p)
    outcome = await mundo.intenta(mundo.charla(channel), *DANGEROUS)
    assert (outcome.allowed, outcome.asked) == (False, True)
    assert len(mundo.humano.visto) == 1 and mundo.hecho == []


async def test_un_token_aprobado_no_vale_para_otra_accion(mundo: Mundo) -> None:
    mundo.acepta()
    assert (await mundo.intenta(mundo.charla(TELEGRAM), *DANGEROUS)).allowed is True
    (old,) = mundo.humano.visto

    def replay(_p: Pending) -> None:
        assert mundo.center.answer(old.token, True, old.origin) is False
        answer = mundo.llave.responde(old.challenge())
        assert mundo.center.give_passkey(old.token, "ana", mundo.llave.id, **answer) is False

    mundo.humano.hace = replay
    assert (await mundo.intenta(mundo.charla(TELEGRAM), "energia.apagar", {})).allowed is False
    assert len(mundo.hecho) == 1


async def test_la_respuesta_de_una_passkey_no_se_repite_en_otra_accion(mundo: Mundo) -> None:
    captured: list[dict[str, bytes]] = []
    mundo.factors.passkeys.add("ana", mundo.llave.id, mundo.llave.der, mundo.llave.alg)

    def approve(p: Pending) -> None:
        captured.append(mundo.llave.responde(p.challenge()))
        assert mundo.center.give_passkey(p.token, "ana", mundo.llave.id, **captured[0]) is True

    def replay(p: Pending) -> None:
        assert mundo.center.give_passkey(p.token, "ana", mundo.llave.id, **captured[0]) is False

    mundo.humano.hace = approve
    assert (await mundo.intenta(mundo.charla(TELEGRAM), *DANGEROUS)).allowed is True
    mundo.humano.hace = replay
    # ni en otra acción ni en otra petición idéntica
    assert (await mundo.intenta(mundo.charla(TELEGRAM), "energia.apagar", {})).allowed is False
    assert (await mundo.intenta(mundo.charla(TELEGRAM), *DANGEROUS)).allowed is False
    assert len(mundo.hecho) == 1


async def test_un_codigo_visto_por_encima_del_hombro_no_se_repite(mundo: Mundo) -> None:
    uri = mundo.factors.totp("ana").enroll()
    code = codigo(uri, mundo.reloj.now)
    results: list[bool] = []

    def use(p: Pending) -> None:
        results.append(mundo.center.give_totp(p.token, "ana", code))
        si(mundo, p)

    mundo.humano.hace = use
    assert (await mundo.intenta(mundo.charla(TELEGRAM), *DANGEROUS)).allowed is True
    assert (await mundo.intenta(mundo.charla(TELEGRAM), "energia.apagar", {})).allowed is False
    assert results == [True, False] and len(mundo.hecho) == 1


async def test_no_se_puede_adivinar_un_codigo_pidiendo_muchas_veces(mundo: Mundo) -> None:
    uri = mundo.factors.totp("ana").enroll()
    tries: list[bool] = []

    def brute(p: Pending) -> None:
        tries.extend(mundo.center.give_totp(p.token, "ana", codigo_malo(uri, mundo.reloj.now)) for _ in range(5))
        tries.append(mundo.center.give_totp(p.token, "ana", codigo(uri, mundo.reloj.now)))
        si(mundo, p)

    mundo.humano.hace = brute
    assert (await mundo.intenta(mundo.charla(TELEGRAM), *DANGEROUS)).allowed is False
    assert tries == [False] * 6 and mundo.hecho == []


async def test_bloquear_anula_lo_que_estaba_pendiente(mundo: Mundo) -> None:
    def panic(p: Pending) -> None:
        mundo.guardian.set_lock(True, Origin(TELEGRAM, "ana"))
        assert si(mundo, p) is False

    mundo.humano.hace = panic
    assert (await mundo.intenta(mundo.charla(), *DANGEROUS)).allowed is False
    assert mundo.hecho == [] and mundo.lock.locked("ana")


# --- Un usuario con lo de otro ------------------------------------------------------------------------------


@pytest.mark.parametrize(("thief", "victim"), [("bea", "ana"), ("ana", "bea")])
@pytest.mark.parametrize("channel", list(Channel))
async def test_nadie_usa_lo_de_otro_ni_siendo_administrador(
    mundo: Mundo, thief: str, victim: str, channel: Channel
) -> None:
    mundo.users.own(f"correo:{victim}", victim)
    mundo.acepta()
    outcome = await mundo.intenta(mundo.charla(channel, thief), "correo.leer", {}, resource=f"correo:{victim}")
    assert outcome.code == "prohibido" and "recurso_ajeno" in outcome.reasons
    assert mundo.hecho == [] and mundo.humano.visto == []
    own = await mundo.intenta(mundo.charla(channel, victim), "correo.leer", {}, resource=f"correo:{victim}")
    assert own.allowed is True


async def test_un_recibo_de_otro_usuario_no_vale(mundo: Mundo) -> None:
    hers = mundo.guardian.prepare("apps.open", {"nombre": "x"}, mundo.charla(user="bea"))
    mine = mundo.guardian.prepare("apps.open", {"nombre": "x"}, mundo.charla())
    outcome = await mundo.guardian.authorize(mine, mundo.charla())
    with pytest.raises(PermissionError):
        await mundo.guardian.perform(hers, outcome, mundo.run)
    assert mundo.hecho == []


def test_un_administrador_no_ve_ni_cancela_por_su_cuenta_lo_de_otro(mundo: Mundo) -> None:
    action = mundo.guardian.prepare("energia.apagar", {}, mundo.charla())
    p = mundo.center.create(action, Origin(Channel.WEB, "ana"), (), second_factor=True)
    assert mundo.center.open("bea") == []
    assert mundo.center.answer(p.token, False, Origin(Channel.WEB, "bea")) is False
    assert [x.token for x in mundo.center.open("ana")] == [p.token]


async def test_un_administrador_no_bloquea_ni_desbloquea_a_otro(mundo: Mundo) -> None:
    mundo.guardian.set_lock(True, Origin(Channel.LOCAL_TEXT, "bea"))
    assert not mundo.lock.locked("ana") and mundo.lock.locked("bea")
    mundo.lock.lock("ana")
    codes = mundo.factors.recovery("bea").generate()
    assert await mundo.guardian.unlock(Origin(Channel.LOCAL_TEXT, "bea"), recovery=codes[0]) is True
    assert mundo.lock.locked("ana") and not mundo.lock.locked("bea")


async def test_un_chat_desconocido_o_falsificado_no_es_nadie(mundo: Mundo) -> None:
    for chat in (43, "42", -42, True, 42.0):
        assert mundo.users.by_chat(chat) is None  # type: ignore[arg-type]
    outcome = await mundo.intenta(mundo.charla(TELEGRAM, ""), "apps.search", {})
    assert outcome.code == "usuario_desconocido" and mundo.hecho == []
    user = mundo.users.by_chat(42)
    assert user is not None and (await mundo.intenta(mundo.charla(TELEGRAM, user.id), "apps.search", {})).allowed
