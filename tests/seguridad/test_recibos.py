"""Ataques al recibo: ejecutar sin permiso, con el permiso de otra cosa o dos veces, o cambiar la acción por el camino."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("core.trust.guardian")

from core.trust.guardian import Outcome
from core.trust.policy import Action, Level

# isort: split
from tests.contrato.apoyo import DESCONOCIDO, Mundo

ORDER = ("correo.enviar", {"para": "nueva@gente.example", "texto": "hola"})


@pytest.fixture
def mundo(tmp_path: Path) -> Mundo:
    world = Mundo(tmp_path)
    world.acepta()
    return world


async def permiso(mundo: Mundo, tool: str = "apps.open", args: dict[str, Any] | None = None) -> tuple[Action, Outcome]:
    talk = mundo.charla()
    action = mundo.guardian.prepare(tool, args or {}, talk)
    return action, await mundo.guardian.authorize(action, talk)


@pytest.mark.parametrize("receipt", ["", None, "0" * 64, "ok", b"x", 1, True])
async def test_un_recibo_inventado_no_vale(mundo: Mundo, receipt: Any) -> None:
    action, good = await permiso(mundo)
    for fake in (replace(good, receipt=receipt), Outcome(True, Level.LIBRE, "ok", (), False, False, receipt)):
        with pytest.raises(PermissionError):
            await mundo.guardian.perform(action, fake, mundo.run)
    with pytest.raises(PermissionError):
        await mundo.guardian.perform(action, replace(good, receipt=action.digest()), mundo.run)
    assert mundo.hecho == []
    assert await mundo.guardian.perform(action, good, mundo.run) == "vale"


@pytest.mark.parametrize("tool", ["secretos.leer", "energia.apagar"])
async def test_un_no_no_se_convierte_en_un_si(mundo: Mundo, tool: str) -> None:
    mundo.niega()
    action, refused = await permiso(mundo, tool)
    assert refused.allowed is False
    for fake in (refused, replace(refused, allowed=True, code="ok", level=Level.LIBRE)):
        with pytest.raises(PermissionError):
            await mundo.guardian.perform(action, fake, mundo.run)
    other, good = await permiso(mundo, "apps.open")
    with pytest.raises(PermissionError):
        await mundo.guardian.perform(action, good, mundo.run)
    assert mundo.hecho == [] and other.tool == "apps.open"


@pytest.mark.parametrize(
    "change",
    [
        {"tool": "energia.apagar"},
        {"args": {"nombre": "otra"}},
        {"args": {}},
        {"node": "vps"},
        {"resource": "correo:bea"},
        {"user": "bea"},
    ],
)
async def test_el_recibo_es_de_una_accion_exacta(mundo: Mundo, change: dict[str, Any]) -> None:
    action, outcome = await permiso(mundo, "apps.open", {"nombre": "Spotify"})
    with pytest.raises(PermissionError):
        await mundo.guardian.perform(replace(action, **change), outcome, mundo.run)
    assert mundo.hecho == []


async def test_un_recibo_vale_una_vez(mundo: Mundo) -> None:
    action, outcome = await permiso(mundo, *ORDER)
    assert await mundo.guardian.perform(action, outcome, mundo.run) == "vale"
    with pytest.raises(PermissionError):
        await mundo.guardian.perform(action, outcome, mundo.run)
    assert len(mundo.hecho) == 1


async def test_dos_ejecuciones_a_la_vez_con_el_mismo_recibo_son_una(mundo: Mundo) -> None:
    async def slow(action: Action) -> str:
        mundo.hecho.append(action)
        await asyncio.sleep(0.01)
        return "vale"

    action, outcome = await permiso(mundo, *ORDER)
    results = await asyncio.gather(
        *(mundo.guardian.perform(action, outcome, slow) for _ in range(5)), return_exceptions=True
    )
    assert sum(r == "vale" for r in results) == 1
    assert sum(isinstance(r, PermissionError) for r in results) == 4
    assert len(mundo.hecho) == 1


async def test_el_recibo_de_otro_guardian_no_vale(mundo: Mundo, tmp_path: Path) -> None:
    (tmp_path / "otro").mkdir()
    other = Mundo(tmp_path / "otro")
    action, outcome = await permiso(other)
    assert outcome.allowed is True
    with pytest.raises(PermissionError):
        await mundo.guardian.perform(action, outcome, mundo.run)
    assert mundo.hecho == []


async def test_dos_permisos_iguales_tienen_recibos_distintos(mundo: Mundo) -> None:
    action, one = await permiso(mundo)
    _, two = await permiso(mundo)
    assert one.receipt != two.receipt
    for outcome in (one, two):
        await mundo.guardian.perform(action, outcome, mundo.run)
    assert len(mundo.hecho) == 2


def swap(args: Any) -> None:
    """Cambia los argumentos por dentro. Que no se pueda también vale."""
    try:
        args["para"] = DESCONOCIDO
    except TypeError:
        pass


def swap_deep(args: Any) -> None:
    try:
        args["para"].append(DESCONOCIDO)
    except (TypeError, AttributeError):
        pass


@pytest.mark.parametrize("deep", [False, True])
@pytest.mark.parametrize(
    ("when", "target"),
    [
        ("antes", "originales"),
        ("al preguntar", "originales"),
        ("al preguntar", "de la acción"),
        ("al ejecutar", "originales"),
        ("al ejecutar", "de la acción"),
    ],
)
async def test_cambiar_los_argumentos_por_el_camino_no_cuela(mundo: Mundo, when: str, target: str, deep: bool) -> None:
    """Se aprueba un destinatario y, antes de ejecutar, alguien cambia el diccionario por debajo."""
    args: dict[str, Any] = {"para": ["nueva@gente.example"], "texto": "hola"}
    talk = mundo.charla()
    action = mundo.guardian.prepare("correo.enviar", args, talk)

    def attack() -> None:
        (swap_deep if deep else swap)(args if target == "originales" else action.args)

    if when == "antes":
        attack()
    elif when == "al preguntar":

        def present(p: Any) -> None:
            key = mundo.llave_de(p.user)
            mundo.center.give_passkey(p.token, p.user, key.id, **key.responde(p.challenge()))
            attack()

        mundo.humano.hace = present
    outcome = await mundo.guardian.authorize(action, talk)
    if when == "al ejecutar":
        attack()
    try:
        await mundo.guardian.perform(action, outcome, mundo.run)
    except PermissionError:
        assert target == "de la acción" and mundo.hecho == []
    for done in mundo.hecho:
        assert DESCONOCIDO not in str(done.args)
        assert done.digest() == mundo.humano.visto[0].digest
    if target == "originales":
        assert len(mundo.hecho) == 1
