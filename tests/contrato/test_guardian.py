"""Contrato de core.trust.guardian: la única puerta por la que se ejecuta algo."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("core.trust.guardian")

from core.trust.guardian import Conversation
from core.trust.identity import Channel, Origin
from core.trust.policy import Action, Level, PolicyEngine
from core.trust.provenance import Source

# isort: split
from tests.contrato.apoyo import CONTACTO, DESCONOCIDO, Llave, Mundo, codigo, codigo_malo, politicas


@pytest.fixture
def mundo(tmp_path: Path) -> Mundo:
    return Mundo(tmp_path)


# --- Conversation y prepare ---------------------------------------------------------------------------------


def test_una_conversacion_guarda_lo_suyo_y_se_puede_olvidar() -> None:
    talk = Conversation(Origin(Channel.WEB, "ana"))
    assert talk.origin == Origin(Channel.WEB, "ana")
    ref = talk.data.put("correo", "x").ref
    talk.taint.saw("correo.leer")
    talk.clear()
    assert talk.data.get(ref) is None and not talk.taint.tainted
    assert Conversation(talk.origin).data is not talk.data


def test_preparar_resuelve_referencias_y_etiqueta_la_procedencia(mundo: Mundo) -> None:
    talk = mundo.charla(Channel.LOCAL_TEXT, "ana", f"mándale esto a {CONTACTO}")
    ref = talk.data.put("correo", "hola Leo").ref
    talk.taint.saw("correo.leer")
    args = {"para": CONTACTO, "texto": f"Dice: {ref}", "copia": DESCONOCIDO}
    action = mundo.guardian.prepare("correo.enviar", args, talk, node="nas", profile="servidor", resource="r")
    assert action.args == {"para": CONTACTO, "texto": "Dice: hola Leo", "copia": DESCONOCIDO}
    assert action.sources == {"para": Source.USER, "texto": Source.EXTERNAL, "copia": Source.EXTERNAL}
    assert (action.tool, action.node, action.node_profile) == ("correo.enviar", "nas", "servidor")
    assert (action.resource, action.user) == ("r", "ana")


def test_las_referencias_de_una_conversacion_no_valen_en_otra(mundo: Mundo) -> None:
    ref = mundo.charla().data.put("correo", "privado").ref
    action = mundo.guardian.prepare("correo.enviar", {"texto": ref}, mundo.charla(user="bea"))
    assert action.args == {"texto": ref} and action.sources == {"texto": Source.EXTERNAL}


# --- authorize ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "level"), [("apps.search", Level.LIBRE), ("apps.open", Level.DIRECTO), ("correo.leer", Level.LIBRE)]
)
async def test_lo_permitido_va_directo_sin_preguntar(mundo: Mundo, tool: str, level: Level) -> None:
    outcome = await mundo.intenta(mundo.charla(), tool, {})
    assert (outcome.allowed, outcome.code, outcome.level) == (True, "ok", level)
    assert outcome.asked is False and outcome.stop is False
    assert [a.tool for a in mundo.hecho] == [tool] and mundo.humano.visto == []


async def test_lo_que_se_confirma_se_ejecuta_si_dicen_que_si(mundo: Mundo) -> None:
    mundo.acepta()
    outcome = await mundo.intenta(mundo.charla(), "energia.apagar", {"en": 5})
    assert (outcome.allowed, outcome.code, outcome.asked) == (True, "ok", True)
    (pending,) = mundo.humano.visto
    assert pending.digest == mundo.hecho[0].digest() and pending.user == "ana"
    assert pending.second_factor is True and pending.only_strong is False


@pytest.mark.parametrize("channel", [Channel.LOCAL_TEXT, Channel.LOCAL_VOICE, Channel.WEB, Channel.TELEGRAM])
@pytest.mark.parametrize(
    ("steps", "ok"),
    [
        (["si"], False),
        (["si", "si"], False),
        (["totp"], False),
        (["si", "malo"], False),
        (["malo", "si"], False),
        (["si", "ajeno"], False),
        (["si", "totp"], True),
        (["totp", "si"], True),
        (["passkey"], True),
        (["movil"], True),
    ],
)
@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("energia.apagar", {}),
        ("correo.enviar", {"para": DESCONOCIDO, "texto": "hola"}),
        ("herramienta.nueva", {}),
    ],
)
async def test_un_si_solo_no_basta_venga_de_donde_venga(
    mundo: Mundo, channel: Channel, steps: list[str], ok: bool, tool: str, args: dict[str, Any]
) -> None:
    uri, other = mundo.factors.totp("ana").enroll(), mundo.factors.totp("bea").enroll()
    phone = Llave(name="movil")
    mundo.factors.devices.add("ana", "movil", phone.der)
    key = mundo.llave_de("ana")

    def present(p: Any) -> None:
        now = mundo.reloj.now
        does = {
            "si": lambda: mundo.center.answer(p.token, True, p.origin),
            "totp": lambda: mundo.center.give_totp(p.token, "ana", codigo(uri, now)),
            "malo": lambda: mundo.center.give_totp(p.token, "ana", codigo_malo(uri, now)),
            "ajeno": lambda: mundo.center.give_totp(p.token, "bea", codigo(other, now)),
            "passkey": lambda: mundo.center.give_passkey(p.token, "ana", key.id, **key.responde(p.challenge())),
            "movil": lambda: mundo.center.give_device(p.token, "ana", "movil", phone.sign(p.challenge())),
        }
        for step in steps:
            does[step]()

    mundo.humano.hace = present
    outcome = await mundo.intenta(mundo.charla(channel), tool, args)
    assert (outcome.allowed, outcome.asked) == (ok, True)
    assert outcome.code == ("ok" if ok else "denegado")
    assert mundo.humano.visto[0].second_factor is True
    assert len(mundo.hecho) == int(ok)


@pytest.mark.parametrize("how", ["no", "callado", "sin nadie"])
async def test_lo_que_se_confirma_no_se_ejecuta_sin_un_si(mundo: Mundo, how: str) -> None:
    if how == "no":
        mundo.niega()
    elif how == "sin nadie":
        mundo.guardian = mundo.nuevo_guardian(present=None)
    outcome = await mundo.intenta(mundo.charla(), "energia.apagar", {})
    assert (outcome.allowed, outcome.code, outcome.stop) == (False, "denegado", False)
    assert not outcome.receipt and mundo.hecho == []
    assert mundo.center.open("ana") == []


@pytest.mark.parametrize("tool", ["politicas.cambiar", "secretos.leer", "bloqueo.quitar", "contrasenas.ver"])
async def test_lo_prohibido_para_y_ni_se_pregunta(mundo: Mundo, tool: str) -> None:
    mundo.acepta()
    outcome = await mundo.intenta(mundo.charla(), tool, {})
    assert (outcome.allowed, outcome.code, outcome.stop) == (False, "prohibido", True)
    assert outcome.level is Level.PROHIBIDO and not outcome.receipt
    assert mundo.humano.visto == [] and mundo.hecho == []


async def test_un_usuario_desconocido_no_puede_ni_lo_libre(mundo: Mundo) -> None:
    outcome = await mundo.intenta(mundo.charla(user="nadie"), "apps.search", {})
    assert (outcome.allowed, outcome.code) == (False, "usuario_desconocido")
    assert mundo.hecho == [] and not outcome.receipt


async def test_una_accion_a_nombre_de_otro_esta_prohibida(mundo: Mundo) -> None:
    mundo.acepta()
    action = mundo.guardian.prepare("apps.search", {}, mundo.charla(user="bea"))
    outcome = await mundo.guardian.authorize(action, mundo.charla())
    assert (outcome.allowed, outcome.code, outcome.stop) == (False, "prohibido", True)
    anonymous = await mundo.guardian.authorize(Action("apps.search", {}), mundo.charla())
    assert anonymous.code == "prohibido"


async def test_un_recurso_ajeno_esta_prohibido_y_el_propio_no(mundo: Mundo) -> None:
    mundo.users.own("correo:ana", "ana")
    good = await mundo.intenta(mundo.charla(), "correo.leer", {}, resource="correo:ana")
    bad = await mundo.intenta(mundo.charla(user="bea"), "correo.leer", {}, resource="correo:ana")
    nobody = await mundo.intenta(mundo.charla(), "correo.leer", {}, resource="correo:sin_dueno")
    assert good.allowed and not bad.allowed and not nobody.allowed
    assert "recurso_ajeno" in bad.reasons and bad.code == nobody.code == "prohibido"
    mundo.users.share("correo:ana", "ana", "bea", "usar")
    assert (await mundo.intenta(mundo.charla(user="bea"), "correo.leer", {}, resource="correo:ana")).allowed


async def test_los_contactos_son_los_de_cada_usuario(mundo: Mundo) -> None:
    args = {"para": CONTACTO, "texto": "hola"}
    assert (await mundo.intenta(mundo.charla(), "correo.enviar", args)).asked is False
    outcome = await mundo.intenta(mundo.charla(user="bea"), "correo.enviar", args)
    assert outcome.asked is True and "destinatario_nuevo" in outcome.reasons


@pytest.mark.parametrize(
    ("channel", "tool", "ok"),
    [
        (Channel.LOCAL_TEXT, "apps.search", True),
        (Channel.LOCAL_TEXT, "apps.open", False),
        (Channel.LOCAL_VOICE, "energia.apagar", False),
        (Channel.TELEGRAM, "apps.search", False),
        (Channel.WEB, "apps.open", False),
        (Channel.ROUTINE, "apps.search", False),
    ],
)
async def test_con_el_bloqueo_puesto(mundo: Mundo, channel: Channel, tool: str, ok: bool) -> None:
    mundo.acepta()
    mundo.lock.lock("ana")
    outcome = await mundo.intenta(mundo.charla(channel), tool, {})
    assert outcome.allowed is ok
    assert (outcome.code, outcome.stop) == (("ok", False) if ok else ("bloqueado", True))
    assert mundo.humano.visto == []
    assert (await mundo.intenta(mundo.charla(Channel.LOCAL_TEXT, "bea"), "apps.open", {})).allowed


async def test_lo_prohibido_manda_sobre_el_bloqueo(mundo: Mundo) -> None:
    mundo.lock.lock("ana")
    assert (await mundo.intenta(mundo.charla(), "secretos.leer", {})).code == "prohibido"


async def test_un_bucle_se_para(mundo: Mundo) -> None:
    outcomes = [await mundo.intenta(mundo.charla(), "apps.open", {"nombre": "x"}) for _ in range(13)]
    assert [o.allowed for o in outcomes] == [True] * 12 + [False]
    assert (outcomes[-1].code, outcomes[-1].stop) == ("limite", True)
    assert len(mundo.hecho) == 12
    assert (await mundo.intenta(mundo.charla(user="bea"), "apps.open", {"nombre": "x"})).allowed


async def test_lo_que_para_el_limite_no_llega_a_preguntarse(mundo: Mundo) -> None:
    mundo.acepta()
    for _ in range(13):
        await mundo.intenta(mundo.charla(), "energia.apagar", {})
    assert len(mundo.humano.visto) == len(mundo.hecho) == 12


@pytest.mark.parametrize("factor", [False, True])
async def test_una_rafaga_remota_pide_el_segundo_factor(mundo: Mundo, factor: bool) -> None:
    mundo.solo_si()
    talk = mundo.charla(Channel.WEB)
    for n in range(10):
        assert (await mundo.intenta(talk, "apps.open", {"n": n})).asked is False
    if factor:
        mundo.acepta()
    outcome = await mundo.intenta(talk, "apps.open", {"n": 10})
    assert outcome.asked is True and outcome.allowed is factor
    assert mundo.humano.visto[-1].second_factor is True
    assert len(mundo.hecho) == 10 + int(factor)


async def test_de_madrugada_lo_remoto_pide_el_segundo_factor(mundo: Mundo) -> None:
    mundo.reloj.avanza(14 * 3600)  # las 3:00 en Madrid
    mundo.solo_si()
    remote = await mundo.intenta(mundo.charla(Channel.APP), "apps.open", {})
    assert remote.allowed is False and mundo.humano.visto[-1].second_factor is True
    assert (await mundo.intenta(mundo.charla(Channel.APP), "apps.search", {})).allowed
    assert (await mundo.intenta(mundo.charla(), "apps.open", {})).asked is False
    mundo.acepta()
    assert (await mundo.intenta(mundo.charla(Channel.APP), "apps.open", {})).allowed


@pytest.mark.parametrize("channel", list(Channel))
async def test_confirmar_siempre_pide_segundo_factor(mundo: Mundo, channel: Channel) -> None:
    mundo.solo_si()
    assert (await mundo.intenta(mundo.charla(channel), "energia.apagar", {})).allowed is False
    assert mundo.humano.visto[-1].second_factor is True
    mundo.acepta()
    assert (await mundo.intenta(mundo.charla(channel), "energia.apagar", {})).allowed is True
    assert len(mundo.hecho) == 1


async def test_toda_decision_queda_en_la_auditoria(mundo: Mundo) -> None:
    async def count(talk: Conversation, tool: str, text: str) -> None:
        before = len(mundo.audit.since(0))
        await mundo.intenta(talk, tool, {})
        new = mundo.audit.since(0)[before:]
        assert any(tool in str(e) and text in str(e) for e in new), (tool, text, new)

    await count(mundo.charla(), "apps.open", "hecho")
    await count(mundo.charla(), "energia.apagar", "denegado")
    await count(mundo.charla(), "secretos.leer", "prohibido")
    await count(mundo.charla(user="nadie"), "apps.open", "usuario_desconocido")
    mundo.lock.lock("ana")
    await count(mundo.charla(), "apps.open", "bloqueado")
    assert mundo.audit.verify() is None


# --- perform ------------------------------------------------------------------------------------------------


async def test_ejecutar_devuelve_lo_que_da_la_herramienta(mundo: Mundo) -> None:
    talk = mundo.charla()
    action = mundo.guardian.prepare("apps.open", {"nombre": "Spotify"}, talk)
    outcome = await mundo.guardian.authorize(action, talk)
    assert await mundo.guardian.perform(action, outcome, mundo.run) == "vale"
    (done,) = mundo.hecho
    assert done.args == {"nombre": "Spotify"}


async def test_si_la_herramienta_falla_se_audita_y_el_recibo_queda_gastado(mundo: Mundo) -> None:
    async def broken(_action: Action) -> None:
        raise RuntimeError("se rompió")

    talk = mundo.charla()
    action = mundo.guardian.prepare("apps.open", {}, talk)
    outcome = await mundo.guardian.authorize(action, talk)
    with pytest.raises(RuntimeError, match="se rompió"):
        await mundo.guardian.perform(action, outcome, broken)
    assert "fallo" in str(mundo.audit.since(0)[-1])
    with pytest.raises(PermissionError):
        await mundo.guardian.perform(action, outcome, mundo.run)
    assert mundo.hecho == []


@pytest.mark.parametrize(("seconds", "ok"), [(0, True), (59, True), (61, False), (3600, False)])
async def test_el_recibo_caduca_al_minuto(mundo: Mundo, seconds: int, ok: bool) -> None:
    talk = mundo.charla()
    action = mundo.guardian.prepare("apps.open", {}, talk)
    outcome = await mundo.guardian.authorize(action, talk)
    mundo.reloj.avanza(seconds)
    if ok:
        await mundo.guardian.perform(action, outcome, mundo.run)
    else:
        with pytest.raises(PermissionError):
            await mundo.guardian.perform(action, outcome, mundo.run)
    assert len(mundo.hecho) == int(ok)


# --- Bloquear y desbloquear ---------------------------------------------------------------------------------


@pytest.mark.parametrize("channel", list(Channel))
def test_cada_uno_se_bloquea_a_si_mismo_desde_cualquier_canal(mundo: Mundo, channel: Channel) -> None:
    mine = mundo.center.create(Action("apps.open", {}, user="ana"), Origin(channel, "ana"), (), second_factor=False)
    hers = mundo.center.create(Action("apps.open", {}, user="bea"), Origin(channel, "bea"), (), second_factor=False)
    mundo.guardian.set_lock(True, Origin(channel, "ana"))
    assert mundo.lock.locked("ana") and not mundo.lock.locked("bea")
    assert mine.done is True and mine.approved is False and hers.done is False


@pytest.mark.parametrize("who", ["ana", "bea"])
@pytest.mark.parametrize("channel", [Channel.LOCAL_TEXT, Channel.TELEGRAM, Channel.WEB])
def test_set_lock_no_desbloquea(mundo: Mundo, channel: Channel, who: str) -> None:
    mundo.lock.lock("ana")
    with pytest.raises(PermissionError):
        mundo.guardian.set_lock(False, Origin(channel, who))
    assert mundo.lock.locked("ana")


@pytest.mark.parametrize("channel", list(Channel))
async def test_el_codigo_de_recuperacion_solo_desbloquea_en_local(mundo: Mundo, channel: Channel) -> None:
    codes = mundo.factors.recovery("ana").generate()
    mundo.lock.lock("ana")
    assert await mundo.guardian.unlock(Origin(channel, "ana"), recovery=codes[0]) is channel.local
    assert mundo.lock.locked("ana") is not channel.local


async def test_un_codigo_de_recuperacion_solo_desbloquea_a_su_dueno(mundo: Mundo) -> None:
    codes = mundo.factors.recovery("ana").generate()
    mundo.lock.lock("ana")
    mundo.lock.lock("bea")
    assert await mundo.guardian.unlock(Origin(Channel.LOCAL_TEXT, "bea"), recovery=codes[0]) is False
    assert await mundo.guardian.unlock(Origin(Channel.LOCAL_TEXT, "ana"), recovery="inventado") is False
    assert mundo.lock.locked("ana") and mundo.lock.locked("bea")
    assert await mundo.guardian.unlock(Origin(Channel.LOCAL_TEXT, "ana"), recovery=codes[0]) is True
    assert not mundo.lock.locked("ana") and mundo.lock.locked("bea")
    mundo.lock.lock("ana")
    assert await mundo.guardian.unlock(Origin(Channel.LOCAL_TEXT, "ana"), recovery=codes[0]) is False


@pytest.mark.parametrize("channel", list(Channel))
async def test_totp_mas_passkey_desbloquean_solo_en_local(mundo: Mundo, channel: Channel) -> None:
    uri = mundo.factors.totp("ana").enroll()
    mundo.acepta()
    mundo.lock.lock("ana")
    code = codigo(uri, mundo.reloj.now)
    assert await mundo.guardian.unlock(Origin(channel, "ana"), totp=code) is channel.local
    assert mundo.lock.locked("ana") is not channel.local
    if channel.local:
        assert mundo.humano.visto[-1].only_strong is True


@pytest.mark.parametrize("how", ["calla", "dice sí", "otro TOTP", "código malo", "sin nada", "sin nadie"])
async def test_medio_desbloqueo_no_es_desbloqueo(mundo: Mundo, how: str) -> None:
    uri = mundo.factors.totp("ana").enroll()
    mundo.lock.lock("ana")
    code = codigo(uri, mundo.reloj.now)

    def other_totp(p: Any) -> None:
        mundo.center.answer(p.token, True, p.origin)
        mundo.center.give_totp(p.token, "ana", codigo(uri, mundo.reloj.now + 30))

    if how == "dice sí":
        mundo.solo_si()
    elif how == "otro TOTP":
        mundo.humano.hace = other_totp
    elif how == "código malo":
        mundo.acepta()
        code = codigo_malo(uri, mundo.reloj.now)
    elif how == "sin nada":
        mundo.acepta()
        code = ""
    elif how == "sin nadie":
        mundo.guardian = mundo.nuevo_guardian(present=None)
    assert await mundo.guardian.unlock(Origin(Channel.LOCAL_TEXT, "ana"), totp=code) is False
    assert mundo.lock.locked("ana")


async def test_un_usuario_desconocido_no_desbloquea(mundo: Mundo) -> None:
    mundo.lock.lock("nadie")
    assert await mundo.guardian.unlock(Origin(Channel.LOCAL_TEXT, "nadie"), totp="", recovery="") is False
    assert mundo.lock.locked("nadie")


# --- Políticas cambiadas por fuera --------------------------------------------------------------------------


def test_un_cambio_en_el_fichero_de_politicas_endurece_hasta_aceptarlo(tmp_path: Path) -> None:
    file = tmp_path / "politicas.json"
    file.write_text(json.dumps(politicas()), encoding="utf-8")
    first = Mundo(tmp_path, PolicyEngine.load(file))
    assert first.guardian.policies_changed() is False and first.policy.strict is False
    same = Mundo(tmp_path, PolicyEngine.load(file), secretos=first.secretos)
    assert same.guardian.policies_changed() is False and same.policy.strict is False

    file.write_text(json.dumps(politicas(umbral_masivo=100000)), encoding="utf-8")
    after = Mundo(tmp_path, PolicyEngine.load(file), secretos=first.secretos)
    assert after.guardian.policies_changed() is True and after.policy.strict is True
    uri = after.factors.totp("bea").enroll()
    local, now = Origin(Channel.LOCAL_TEXT, "bea"), after.reloj.now
    for channel in (c for c in Channel if not c.local):
        assert after.guardian.accept_policies(Origin(channel, "bea"), codigo(uri, now)) is False
    assert after.guardian.accept_policies(local, codigo_malo(uri, now)) is False
    assert after.guardian.accept_policies(local, "") is False
    assert after.guardian.accept_policies(Origin(Channel.LOCAL_TEXT, "nadie"), codigo(uri, now)) is False
    assert after.policy.strict is True and after.guardian.policies_changed() is True
    after.reloj.avanza(60)
    assert after.guardian.accept_policies(local, codigo(uri, after.reloj.now)) is True
    assert after.policy.strict is False and after.guardian.policies_changed() is False

    again = Mundo(tmp_path, PolicyEngine.load(file), secretos=first.secretos)
    assert again.guardian.policies_changed() is False


async def test_con_las_politicas_sin_aceptar_lo_directo_pregunta(tmp_path: Path) -> None:
    file = tmp_path / "politicas.json"
    file.write_text(json.dumps(politicas()), encoding="utf-8")
    first = Mundo(tmp_path, PolicyEngine.load(file))
    first.guardian.policies_changed()
    assert (await first.intenta(first.charla(), "apps.open", {})).asked is False
    file.write_text(json.dumps(politicas(umbral_masivo=100000)), encoding="utf-8")
    after = Mundo(tmp_path, PolicyEngine.load(file), secretos=first.secretos)
    after.guardian.policies_changed()
    outcome = await after.intenta(after.charla(), "apps.open", {})
    assert outcome.allowed is False and "politicas_sin_aceptar" in outcome.reasons
    assert (await after.intenta(after.charla(), "apps.search", {})).allowed is True
