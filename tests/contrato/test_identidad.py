"""Contrato de core.trust.identity: usuarios, canales y recursos."""

from __future__ import annotations

from itertools import product
from pathlib import Path

import pytest

pytest.importorskip("core.trust.identity")

from core.trust.identity import Channel, Origin, UserStore


@pytest.fixture
def users() -> UserStore:
    store = UserStore()
    store.create("ana", "Ana")
    store.create("bea", "Bea", admin=True)
    store.create("leo", "Leo")
    return store


def test_solo_los_canales_del_propio_pc_son_locales() -> None:
    names = {"local_texto", "local_voz", "web", "app", "telegram", "atajo_movil", "rutina"}
    assert {c.value for c in Channel} == names
    assert {c for c in Channel if c.local} == {Channel.LOCAL_TEXT, Channel.LOCAL_VOICE}
    assert Origin(Channel.LOCAL_VOICE, "ana").local is True
    assert Origin(Channel.WEB, "ana").local is False


def test_origin_es_inmutable_y_su_clave_no_se_confunde_con_otra() -> None:
    origin = Origin(Channel.WEB, "ana")
    assert origin.node == "local"
    with pytest.raises(AttributeError):
        origin.user = "bea"  # type: ignore[misc]
    parts = ["a", "b", "a|b", "a:b", "a/b", "a@b", "a-b", "a\x00b", "|", ":", ""]
    origins = [Origin(c, u, n) for c, u, n in product(Channel, parts, parts)]
    assert len({o.key for o in origins}) == len(origins)
    assert origin.key == Origin(Channel.WEB, "ana", "local").key


def test_crear_y_leer_usuarios(users: UserStore) -> None:
    ana, bea = users.get("ana"), users.get("bea")
    assert ana is not None and bea is not None
    assert (ana.id, ana.name, ana.admin, ana.lang, ana.tz) == ("ana", "Ana", False, "es", "Europe/Madrid")
    assert bea.admin is True
    assert users.get("nadie") is None
    assert {u.id for u in users.all()} == {"ana", "bea", "leo"}
    assert users.create("x" * 32, "X", lang="en", tz="America/New_York").lang == "en"


@pytest.mark.parametrize("bad", ["", "Ana", "a b", "a/b", "../a", "ñ", "a\n", "x" * 33, "a;--", "ａna"])
def test_ids_de_usuario_raros_no_se_aceptan(users: UserStore, bad: str) -> None:
    with pytest.raises(ValueError):
        users.create(bad, "Malo")
    assert len(users.all()) == 3


@pytest.mark.parametrize(
    "extra", [{"lang": "fr"}, {"lang": "ES"}, {"lang": ""}, {"tz": "Marte/Olimpo"}, {"tz": ""}, {"tz": "../etc/passwd"}]
)
def test_idioma_o_zona_invalidos(users: UserStore, extra: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        users.create("nuevo", "Nuevo", **extra)
    assert users.get("nuevo") is None


def test_un_usuario_no_se_puede_crear_dos_veces_ni_asi_hacerse_administrador(users: UserStore) -> None:
    with pytest.raises(ValueError):
        users.create("ana", "Otra", admin=True)
    ana = users.get("ana")
    assert ana is not None and ana.name == "Ana" and ana.admin is False


def test_un_chat_es_de_un_solo_usuario(users: UserStore) -> None:
    users.bind_chat("ana", 42)
    with pytest.raises(ValueError):
        users.bind_chat("bea", 42)
    assert users.by_chat(42) == users.get("ana")
    users.unbind_chat(42)
    assert users.by_chat(42) is None
    users.bind_chat("bea", 42)
    assert users.by_chat(42) == users.get("bea")


@pytest.mark.parametrize("bad", ["1", True, 1.0, None, b"1", [1], "1 OR 1=1"])
def test_by_chat_solo_acepta_enteros_de_verdad(users: UserStore, bad: object) -> None:
    users.bind_chat("ana", 1)
    assert users.by_chat(bad) is None  # type: ignore[arg-type]
    assert users.by_chat(1) == users.get("ana")
    assert users.by_chat(2) is None


def test_un_recurso_sin_dueno_no_es_de_nadie(users: UserStore) -> None:
    assert users.owner("calendario:x") is None
    assert not any(users.may_use(u, "calendario:x", "ver") for u in ("ana", "bea", "leo"))


def test_un_recurso_es_de_su_dueno_y_ser_administrador_no_abre_lo_ajeno(users: UserStore) -> None:
    users.own("correo:ana", "ana")
    assert users.owner("correo:ana") == "ana"
    assert users.may_use("ana", "correo:ana") and users.may_use("ana", "correo:ana", "administrar")
    assert not any(users.may_use("bea", "correo:ana", r) for r in ("ver", "usar", "administrar"))
    for who in ("bea", "ana"):
        with pytest.raises(ValueError):
            users.own("correo:ana", who)
    assert users.owner("correo:ana") == "ana"


@pytest.mark.parametrize(
    ("role", "allowed"),
    [("ver", {"ver"}), ("usar", {"ver", "usar"}), ("administrar", {"ver", "usar", "administrar"})],
)
def test_los_roles_compartidos_van_de_menos_a_mas(users: UserStore, role: str, allowed: set[str]) -> None:
    users.own("nas", "ana")
    users.share("nas", "ana", "leo", role)
    assert {r for r in ("ver", "usar", "administrar") if users.may_use("leo", "nas", r)} == allowed
    assert not users.may_use("bea", "nas", "ver")
    users.unshare("nas", "ana", "leo")
    assert not users.may_use("leo", "nas", "ver")


@pytest.mark.parametrize("who", ["leo", "bea", "nadie"])
def test_solo_el_dueno_comparte(users: UserStore, who: str) -> None:
    users.own("nas", "ana")
    users.share("nas", "ana", "leo", "administrar")
    with pytest.raises(PermissionError):
        users.share("nas", who, "bea", "ver")
    with pytest.raises(PermissionError):
        users.unshare("nas", who, "leo")
    assert not users.may_use("bea", "nas", "ver")
    assert users.may_use("leo", "nas", "administrar")


@pytest.mark.parametrize("role", ["", "dios", "USAR", "usar ", "root"])
def test_un_rol_desconocido_no_vale_ni_al_dueno(users: UserStore, role: str) -> None:
    users.own("nas", "ana")
    assert users.may_use("ana", "nas", role) is False
    assert users.may_use("ana", "nas", "usar") is True


@pytest.mark.parametrize("who", ["", "nadie", "ANA", "ana ", "' OR '1'='1"])
def test_un_usuario_desconocido_no_puede_usar_nada(users: UserStore, who: str) -> None:
    users.own("nas", "ana")
    assert users.may_use(who, "nas", "ver") is False


def test_todo_sobrevive_al_reinicio(tmp_path: Path) -> None:
    file = str(tmp_path / "usuarios.db")
    first = UserStore(file)
    first.create("ana", "Ana", lang="en", tz="Europe/London")
    first.create("leo", "Leo")
    first.bind_chat("ana", 7)
    first.own("nas", "ana")
    first.share("nas", "ana", "leo", "ver")
    again = UserStore(file)
    ana = again.get("ana")
    assert ana is not None and (ana.lang, ana.tz) == ("en", "Europe/London")
    assert again.by_chat(7) == ana
    assert again.owner("nas") == "ana"
    assert again.may_use("leo", "nas", "ver") and not again.may_use("leo", "nas", "usar")
