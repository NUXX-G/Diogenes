"""Contrato de core.trust.approvals: quién puede decir que sí, a qué y cuándo."""

from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any

import pytest

pytest.importorskip("core.trust.approvals")
pytest.importorskip("core.trust.guardian")

from core.trust.approvals import ApprovalCenter, Factors, Pending
from core.trust.identity import Channel, Origin

# isort: split
from tests.contrato.apoyo import RP_ID, WEB_ORIGIN, Llave, Reloj, SecretosEspia, accion, codigo, codigo_malo

TELEGRAM = Origin(Channel.TELEGRAM, "ana", "movil")
LOCAL = Origin(Channel.LOCAL_TEXT, "ana")


class Mesa:
    def __init__(self) -> None:
        self.reloj = Reloj()
        self.factors = Factors(SecretosEspia(), rp_id=RP_ID, origins=[WEB_ORIGIN], clock=self.reloj)
        self.center = ApprovalCenter(self.factors, ttl=120.0, clock=self.reloj)
        self.uri = self.factors.totp("ana").enroll()
        self.uri_bea = self.factors.totp("bea").enroll()
        self.llave, self.llave_bea, self.movil = Llave(), Llave(name="bea"), Llave(name="movil")
        self.factors.passkeys.add("ana", self.llave.id, self.llave.der, self.llave.alg)
        self.factors.passkeys.add("bea", self.llave_bea.id, self.llave_bea.der, self.llave_bea.alg)
        self.factors.devices.add("ana", "movil", self.movil.der)

    def pide(self, origin: Origin = LOCAL, *, factor: bool = False, strong: bool = False, **args: Any) -> Pending:
        action = accion("correo.enviar", **(args or {"para": "x@y.com"}))
        return self.center.create(action, origin, ("motivo",), second_factor=factor, only_strong=strong)

    @property
    def code(self) -> str:
        return codigo(self.uri, self.reloj.now)

    def passkey(self, p: Pending, *, sign_for: Pending | None = None, key: Llave | None = None, user: str = "") -> bool:
        key = key or self.llave
        answer = key.responde((sign_for or p).challenge())
        return self.center.give_passkey(p.token, user or p.user, key.id, **answer)

    async def espera(self, p: Pending) -> bool:
        return await asyncio.wait_for(self.center.wait(p), 5)


@pytest.fixture
def mesa() -> Mesa:
    return Mesa()


def test_lo_que_lleva_una_pendiente(mesa: Mesa) -> None:
    action = accion("correo.enviar", para="x@y.com")
    p = mesa.center.create(action, TELEGRAM, ("a", "b"), second_factor=True, only_strong=True)
    assert (p.digest, p.user, p.origin, tuple(p.reasons)) == (action.digest(), "ana", TELEGRAM, ("a", "b"))
    assert (p.second_factor, p.only_strong, p.approved, p.done) == (True, True, False, False)
    assert p.expires == mesa.reloj.now + 120
    expected = hashlib.sha256(f"diogenes-aprobar-v1|{p.token}|{p.digest}".encode()).digest()
    assert p.challenge() == expected


def test_los_tokens_no_se_repiten_ni_se_adivinan(mesa: Mesa) -> None:
    tokens = [mesa.pide().token for _ in range(50)]
    assert len(set(tokens)) == 50 and min(map(len, tokens)) >= 16


def test_el_usuario_de_la_pendiente_es_el_del_origen(mesa: Mesa) -> None:
    assert mesa.pide(Origin(Channel.WEB, "bea")).user == "bea"


@pytest.mark.parametrize("yes", [True, False])
async def test_el_si_y_el_no_deciden(mesa: Mesa, yes: bool) -> None:
    p = mesa.pide()
    assert mesa.center.answer(p.token, yes, LOCAL) is True
    assert await mesa.espera(p) is yes
    assert p.done is True and p.approved is yes
    for again in (True, False):
        assert mesa.center.answer(p.token, again, LOCAL) is False
    assert await mesa.espera(p) is yes


async def test_la_espera_acaba_cuando_llega_la_respuesta(mesa: Mesa) -> None:
    p = mesa.pide()
    waiting = asyncio.create_task(mesa.espera(p))
    await asyncio.sleep(0.02)
    assert not waiting.done()
    mesa.center.answer(p.token, True, LOCAL)
    assert await waiting is True


@pytest.mark.parametrize(
    "who",
    [
        TELEGRAM,
        Origin(Channel.WEB, "ana"),
        Origin(Channel.APP, "ana", "otro-nodo"),
    ],
)
async def test_quien_si_puede_contestar(mesa: Mesa, who: Origin) -> None:
    p = mesa.pide(TELEGRAM)
    assert mesa.center.answer(p.token, True, who) is True
    assert await mesa.espera(p) is True


@pytest.mark.parametrize("yes", [True, False])
@pytest.mark.parametrize(
    "who",
    [
        Origin(Channel.TELEGRAM, "ana", "otro"),
        Origin(Channel.TELEGRAM, "bea", "movil"),
        Origin(Channel.WEB, "bea"),
        Origin(Channel.APP, "bea"),
        Origin(Channel.SHORTCUT, "ana", "movil"),
        Origin(Channel.ROUTINE, "ana", "movil"),
        Origin(Channel.LOCAL_TEXT, "ana"),
        Origin(Channel.WEB, ""),
    ],
)
async def test_quien_no_puede_contestar(mesa: Mesa, who: Origin, yes: bool) -> None:
    p = mesa.pide(TELEGRAM)
    assert mesa.center.answer(p.token, yes, who) is False
    assert p.done is False
    assert mesa.center.answer(p.token, True, TELEGRAM) is True
    assert await mesa.espera(p) is True


async def test_con_segundo_factor_el_si_solo_no_basta(mesa: Mesa) -> None:
    p = mesa.pide(TELEGRAM, factor=True)
    mesa.center.answer(p.token, True, TELEGRAM)
    assert p.approved is False and p.done is False
    mesa.reloj.avanza(121)
    assert await mesa.espera(p) is False
    assert p.done is True and p.approved is False


@pytest.mark.parametrize("totp_first", [True, False])
async def test_el_totp_y_el_si_valen_en_cualquier_orden(mesa: Mesa, totp_first: bool) -> None:
    p = mesa.pide(TELEGRAM, factor=True)
    steps = [
        lambda: mesa.center.give_totp(p.token, "ana", mesa.code),
        lambda: mesa.center.answer(p.token, True, TELEGRAM),
    ]
    first, second = steps if totp_first else reversed(steps)
    assert first() is True
    assert p.approved is False
    assert second() is True
    assert p.approved is True and await mesa.espera(p) is True


async def test_el_totp_sin_si_no_aprueba_y_con_no_se_cierra(mesa: Mesa) -> None:
    p = mesa.pide(TELEGRAM, factor=True)
    assert mesa.center.give_totp(p.token, "ana", mesa.code) is True
    assert p.approved is False
    assert mesa.center.answer(p.token, False, TELEGRAM) is True
    assert mesa.center.answer(p.token, True, TELEGRAM) is False
    assert await mesa.espera(p) is False


async def test_un_totp_malo_o_de_otro_no_cuenta(mesa: Mesa) -> None:
    p = mesa.pide(TELEGRAM, factor=True)
    mesa.center.answer(p.token, True, TELEGRAM)
    assert mesa.center.give_totp(p.token, "ana", codigo_malo(mesa.uri, mesa.reloj.now)) is False
    assert mesa.center.give_totp(p.token, "bea", codigo(mesa.uri_bea, mesa.reloj.now)) is False
    assert mesa.center.give_totp(p.token, "bea", mesa.code) is False
    assert p.approved is False
    assert mesa.center.give_totp(p.token, "ana", mesa.code) is True
    assert await mesa.espera(p) is True


async def test_un_totp_no_sirve_para_dos_pendientes(mesa: Mesa) -> None:
    first, second = mesa.pide(TELEGRAM, factor=True), mesa.pide(TELEGRAM, factor=True, para="otro@y.com")
    code = mesa.code
    mesa.center.answer(first.token, True, TELEGRAM)
    mesa.center.answer(second.token, True, TELEGRAM)
    assert mesa.center.give_totp(first.token, "ana", code) is True
    assert mesa.center.give_totp(second.token, "ana", code) is False
    assert first.approved is True and second.approved is False


@pytest.mark.parametrize("strong", [True, False])
@pytest.mark.parametrize("how", ["passkey", "dispositivo"])
async def test_la_passkey_y_el_dispositivo_son_el_si_y_el_factor(mesa: Mesa, how: str, strong: bool) -> None:
    p = mesa.pide(TELEGRAM, factor=True, strong=strong)
    if how == "passkey":
        assert mesa.passkey(p) is True
    else:
        assert mesa.center.give_device(p.token, "ana", "movil", mesa.movil.sign(p.challenge())) is True
    assert p.approved is True and await mesa.espera(p) is True


async def test_con_only_strong_el_totp_no_vale(mesa: Mesa) -> None:
    p = mesa.pide(LOCAL, factor=True, strong=True)
    mesa.center.answer(p.token, True, LOCAL)
    assert mesa.center.give_totp(p.token, "ana", mesa.code) is False
    assert p.approved is False
    assert mesa.passkey(p) is True
    assert await mesa.espera(p) is True


def test_una_firma_de_otra_pendiente_o_de_otra_persona_no_vale(mesa: Mesa) -> None:
    p, other = mesa.pide(TELEGRAM, factor=True), mesa.pide(TELEGRAM, factor=True)
    assert mesa.passkey(p, sign_for=other) is False
    assert mesa.passkey(p, key=mesa.llave_bea, user="bea") is False
    assert mesa.passkey(p, key=mesa.llave_bea) is False
    assert mesa.passkey(p, user="bea") is False
    assert mesa.center.give_device(p.token, "ana", "movil", mesa.movil.sign(other.challenge())) is False
    assert mesa.center.give_device(p.token, "bea", "movil", mesa.movil.sign(p.challenge())) is False
    assert mesa.center.give_device(p.token, "ana", "otro", mesa.movil.sign(p.challenge())) is False
    assert p.done is False and other.done is False
    assert mesa.passkey(p) is True


def test_la_misma_firma_no_vale_dos_veces(mesa: Mesa) -> None:
    p = mesa.pide(TELEGRAM, factor=True)
    answer = mesa.llave.responde(p.challenge())
    assert mesa.center.give_passkey(p.token, "ana", mesa.llave.id, **answer) is True
    assert mesa.center.give_passkey(p.token, "ana", mesa.llave.id, **answer) is False


@pytest.mark.parametrize("how", ["no", "caduca", "cancela"])
async def test_tras_decidirse_no_admite_nada_mas(mesa: Mesa, how: str) -> None:
    p = mesa.pide(TELEGRAM, factor=True)
    if how == "no":
        mesa.center.answer(p.token, False, TELEGRAM)
    elif how == "caduca":
        mesa.reloj.avanza(120.5)
    else:
        mesa.center.cancel("ana")
    assert mesa.center.answer(p.token, True, TELEGRAM) is False
    assert mesa.center.give_totp(p.token, "ana", mesa.code) is False
    assert mesa.passkey(p) is False
    assert mesa.center.give_device(p.token, "ana", "movil", mesa.movil.sign(p.challenge())) is False
    assert await mesa.espera(p) is False
    assert p.approved is False and p.done is True
    assert mesa.center.open("ana") == []


async def test_justo_antes_de_caducar_aun_vale(mesa: Mesa) -> None:
    p = mesa.pide()
    mesa.reloj.avanza(119)
    assert mesa.center.answer(p.token, True, LOCAL) is True
    assert await mesa.espera(p) is True


async def test_la_espera_caduca_sola_con_el_tiempo_de_verdad(mesa: Mesa) -> None:
    center = ApprovalCenter(mesa.factors, ttl=0.05, clock=time.time)
    p = center.create(accion("apps.open"), LOCAL, (), second_factor=False)
    assert await asyncio.wait_for(center.wait(p), 5) is False
    assert p.done is True
    assert center.answer(p.token, True, LOCAL) is False


async def test_cancelar_la_espera_la_cierra_con_no(mesa: Mesa) -> None:
    p = mesa.pide()
    waiting = asyncio.create_task(mesa.center.wait(p))
    await asyncio.sleep(0.02)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert p.done is True and p.approved is False
    assert mesa.center.answer(p.token, True, LOCAL) is False


def test_cada_uno_ve_y_cancela_solo_lo_suyo(mesa: Mesa) -> None:
    mine, hers = mesa.pide(), mesa.pide(Origin(Channel.LOCAL_TEXT, "bea"))
    assert [p.token for p in mesa.center.open("ana")] == [mine.token]
    assert [p.token for p in mesa.center.open("bea")] == [hers.token]
    assert mesa.center.open("nadie") == []
    mesa.center.cancel("bea")
    assert hers.done is True and mine.done is False
    assert [p.token for p in mesa.center.open("ana")] == [mine.token]
    mesa.center.cancel()
    assert mine.done is True and mine.approved is False


@pytest.mark.parametrize("token", ["", "x", "0" * 64, "\x00", "ñ"])
def test_un_token_inventado_no_hace_nada(mesa: Mesa, token: str) -> None:
    p = mesa.pide()
    assert mesa.center.answer(token, True, LOCAL) is False
    assert mesa.center.give_totp(token, "ana", mesa.code) is False
    assert mesa.center.give_device(token, "ana", "movil", mesa.movil.sign(p.challenge())) is False
    assert p.done is False
    assert mesa.center.answer(p.token, True, LOCAL) is True
