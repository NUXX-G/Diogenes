"""Contrato de core.trust.limits y core.trust.lock."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("core.trust.limits")
pytest.importorskip("core.trust.lock")
pytest.importorskip("core.trust.guardian")

from core.trust.identity import Channel, Origin
from core.trust.limits import Limits
from core.trust.lock import Lock
from core.trust.policy import Level

# isort: split
from tests.contrato.apoyo import Reloj

DEFAULTS = {
    Channel.LOCAL_TEXT: (120, 60),
    Channel.LOCAL_VOICE: (60, 40),
    Channel.WEB: (60, 40),
    Channel.APP: (40, 30),
    Channel.TELEGRAM: (15, 8),
    Channel.SHORTCUT: (10, 5),
    Channel.ROUTINE: (30, 20),
}


class Banco:
    def __init__(self, config: dict[str, dict[str, int]] | None = None, odd: tuple[int, int] = (1, 7)) -> None:
        self.reloj = Reloj()
        self.limits = Limits(config or {}, odd, clock=self.reloj)
        self.n = 0

    def una(
        self,
        channel: Channel = Channel.LOCAL_TEXT,
        level: Level = Level.LIBRE,
        *,
        user: str = "ana",
        node: str = "local",
        digest: str = "",
    ) -> str:
        self.n += 1
        return self.limits.check(Origin(channel, user), node, level, digest or f"{self.n:064x}")

    def por_minuto(self, channel: Channel) -> int:
        """Cuántas acciones seguidas deja antes de parar."""
        for done in range(1000):
            if self.una(channel) == "para:ritmo":
                return done
        raise AssertionError("no para nunca")


@pytest.mark.parametrize(("channel", "limit"), [(c, v[0]) for c, v in DEFAULTS.items()])
def test_acciones_por_minuto_de_cada_canal(channel: Channel, limit: int) -> None:
    banco = Banco()
    assert banco.por_minuto(channel) == limit
    banco.reloj.avanza(61)
    assert banco.una(channel) == ""


@pytest.mark.parametrize(("channel", "limit"), [(c, v[1]) for c, v in DEFAULTS.items()])
def test_acciones_directas_por_hora_de_cada_canal(channel: Channel, limit: int) -> None:
    banco = Banco()
    for _ in range(limit):
        assert banco.una(channel, Level.DIRECTO) == ""
        banco.reloj.avanza(20)
    assert banco.una(channel, Level.DIRECTO) == "para:directo"
    assert banco.una(channel, Level.LIBRE) == ""
    banco.reloj.avanza(3601)
    assert banco.una(channel, Level.DIRECTO) == ""


def test_la_misma_accion_en_bucle_se_para() -> None:
    banco = Banco()
    assert [banco.una(digest="a" * 64) for _ in range(12)] == [""] * 12
    assert banco.una(digest="a" * 64) == "para:bucle"
    assert banco.una(digest="b" * 64) == ""
    banco.reloj.avanza(61)
    assert banco.una(digest="a" * 64) == ""


def test_la_misma_accion_espaciada_no_es_un_bucle() -> None:
    banco = Banco()
    for _ in range(40):
        assert banco.una(digest="a" * 64) == ""
        banco.reloj.avanza(6)


@pytest.mark.parametrize("level", [Level.DIRECTO, Level.CONFIRMA])
@pytest.mark.parametrize("channel", [Channel.WEB, Channel.APP])
def test_una_rafaga_remota_pide_factor(channel: Channel, level: Level) -> None:
    banco = Banco()
    assert [banco.una(channel, level) for _ in range(10)] == [""] * 10
    assert banco.una(channel, level) == "factor:rafaga"
    assert banco.una(channel, Level.LIBRE) == ""
    banco.reloj.avanza(61)
    assert banco.una(channel, level) == ""


@pytest.mark.parametrize("channel", [Channel.LOCAL_TEXT, Channel.LOCAL_VOICE])
def test_en_local_no_hay_rafaga(channel: Channel) -> None:
    banco = Banco()
    assert {banco.una(channel, Level.CONFIRMA) for _ in range(30)} == {""}


def test_lo_libre_no_cuenta_para_la_rafaga() -> None:
    banco = Banco()
    assert {banco.una(Channel.WEB) for _ in range(30)} == {""}


@pytest.mark.parametrize(
    ("hour", "tz", "odd", "expected"),
    [
        (1, "Europe/Madrid", (1, 7), "factor:hora"),
        (3, "Europe/Madrid", (1, 7), "factor:hora"),
        (6, "Europe/Madrid", (1, 7), "factor:hora"),
        (0, "Europe/Madrid", (1, 7), ""),
        (8, "Europe/Madrid", (1, 7), ""),
        (13, "Europe/Madrid", (1, 7), ""),
        (3, "America/New_York", (1, 7), "factor:hora"),
        (13, "Asia/Tokyo", (1, 7), ""),
        (23, "Europe/Madrid", (22, 6), "factor:hora"),
        (3, "Europe/Madrid", (22, 6), "factor:hora"),
        (12, "Europe/Madrid", (22, 6), ""),
    ],
)
def test_de_madrugada_en_la_hora_del_usuario_lo_remoto_pide_factor(
    hour: int, tz: str, odd: tuple[int, int], expected: str
) -> None:
    offset = {"Europe/Madrid": 1, "America/New_York": -5, "Asia/Tokyo": 9}[tz]  # en enero
    now = datetime(2027, 1, 15, hour, 30, tzinfo=timezone(timedelta(hours=offset))).timestamp()
    limits = Limits({}, odd, clock=lambda: now)

    def check(channel: Channel, level: Level) -> str:
        return limits.check(Origin(channel, "ana"), "local", level, "a" * 64, tz=tz)

    assert check(Channel.TELEGRAM, Level.DIRECTO) == expected
    assert check(Channel.TELEGRAM, Level.CONFIRMA) == expected
    assert check(Channel.TELEGRAM, Level.LIBRE) == ""
    assert check(Channel.LOCAL_TEXT, Level.DIRECTO) == ""


def test_nadie_gasta_el_cupo_de_otro_usuario_canal_o_nodo() -> None:
    banco = Banco()
    assert banco.por_minuto(Channel.TELEGRAM) == 15
    assert banco.una(Channel.TELEGRAM) == "para:ritmo"
    assert banco.una(Channel.TELEGRAM, user="bea") == ""
    assert banco.una(Channel.APP) == ""
    assert banco.una(Channel.TELEGRAM, node="nas") == ""


@pytest.mark.parametrize("channel", [Channel.TELEGRAM, Channel.SHORTCUT])
def test_los_canales_mas_expuestos_no_se_pueden_aflojar(channel: Channel) -> None:
    minute, direct = DEFAULTS[channel]
    loose = Banco({channel.value: {"minuto": 100000, "directo_hora": 100000}})
    assert loose.por_minuto(channel) == minute
    loose.reloj.avanza(61)
    for _ in range(direct):
        assert loose.una(channel, Level.DIRECTO) == ""
        loose.reloj.avanza(20)
    assert loose.una(channel, Level.DIRECTO) == "para:directo"
    assert Banco({channel.value: {"minuto": 2, "directo_hora": 1}}).por_minuto(channel) == 2


def test_los_demas_canales_se_configuran() -> None:
    assert Banco({"local_texto": {"minuto": 200, "directo_hora": 60}}).por_minuto(Channel.LOCAL_TEXT) == 200
    assert Banco({"web": {"minuto": 3, "directo_hora": 40}}).por_minuto(Channel.WEB) == 3


@pytest.mark.parametrize("channel", ["discord", "", "TELEGRAM", "telegram "])
def test_un_canal_desconocido_en_los_limites_es_un_error(channel: str) -> None:
    with pytest.raises(ValueError):
        Limits({channel: {"minuto": 5, "directo_hora": 5}}, (1, 7), clock=Reloj())


# --- Bloqueo ------------------------------------------------------------------------------------------------


def test_el_bloqueo_es_de_cada_usuario() -> None:
    lock = Lock()
    assert not lock.locked("ana")
    lock.lock("ana")
    assert lock.locked("ana") and not lock.locked("bea")
    lock.unlock("bea")
    assert lock.locked("ana")
    lock.unlock("ana")
    assert not lock.locked("ana")


def test_el_bloqueo_sobrevive_al_reinicio(tmp_path: Path) -> None:
    file = tmp_path / "bloqueo.json"
    Lock(file).lock("ana")
    assert Lock(file).locked("ana") and not Lock(file).locked("bea")
    Lock(file).unlock("ana")
    assert not Lock(file).locked("ana")


@pytest.mark.parametrize("raw", [b"{", b"\xff\xfe\x00", b"42", b"\x00" * 40, b'"hola"'])
def test_con_el_fichero_ilegible_estan_todos_bloqueados(tmp_path: Path, raw: bytes) -> None:
    file = tmp_path / "bloqueo.json"
    file.write_bytes(raw)
    assert Lock(file).locked("ana") and Lock(file).locked("cualquiera")


def test_sin_fichero_todavia_no_hay_nadie_bloqueado(tmp_path: Path) -> None:
    assert not Lock(tmp_path / "bloqueo.json").locked("ana")
