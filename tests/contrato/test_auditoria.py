"""Contrato de core.trust.audit: un registro que no se puede retocar y que no cuenta lo privado."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("core.trust.audit")
pytest.importorskip("core.trust.guardian")

from core.trust.audit import Audit
from core.trust.identity import Channel, Origin
from core.trust.policy import Level

# isort: split
from tests.contrato.apoyo import SECRETO, Reloj, SecretosEspia, accion

ANA, BEA = Origin(Channel.TELEGRAM, "ana"), Origin(Channel.WEB, "bea")


class Registro:
    def __init__(self, folder: Path) -> None:
        self.file = folder / "auditoria.jsonl"
        self.reloj, self.secretos = Reloj(), SecretosEspia()
        self.audit = self.abre()

    def abre(self, secretos: SecretosEspia | None = None) -> Audit:
        return Audit(self.file, self.secretos if secretos is None else secretos, "pc", clock=self.reloj)

    def apunta(self, tool: str = "apps.open", origin: Origin = ANA, **kw: Any) -> dict[str, Any]:
        args = kw.pop("args", {})
        self.reloj.avanza(1)
        return self.audit.record(origin=origin, action=accion(tool, **args), level=Level.DIRECTO, result="hecho", **kw)

    def llena(self, many: int = 5) -> list[bytes]:
        for n in range(many):
            self.apunta(f"cosa.numero{n}", args={"n": n})
        return self.lineas()

    def lineas(self) -> list[bytes]:
        return self.file.read_bytes().splitlines(keepends=True)

    def escribe(self, lines: list[bytes]) -> None:
        self.file.write_bytes(b"".join(lines))

    @property
    def texto(self) -> str:
        return self.file.read_text(encoding="utf-8")


@pytest.fixture
def registro(tmp_path: Path) -> Registro:
    return Registro(tmp_path)


def test_cada_apunte_es_una_linea_json_y_la_cadena_cuadra(registro: Registro) -> None:
    assert registro.audit.verify() is None
    entry = registro.apunta("apps.open", args={"nombre": "Spotify"}, reasons=("motivo_x",))
    assert isinstance(entry, dict)
    registro.llena(4)
    lines = registro.lineas()
    assert len(lines) == 5 and all(isinstance(json.loads(line), dict) for line in lines)
    first = lines[0].decode()
    assert all(x in first for x in ("apps.open", "Spotify", "motivo_x", "hecho", "ana", "telegram"))
    assert registro.audit.verify() is None
    assert registro.abre().verify() is None


def test_tras_reiniciar_sigue_la_misma_cadena(registro: Registro) -> None:
    registro.llena(2)
    registro.audit = registro.abre()
    registro.llena(2)
    assert len(registro.lineas()) == 4
    assert registro.audit.verify() is None


def test_la_clave_publica_es_la_del_nodo_y_no_cambia(registro: Registro) -> None:
    key = registro.audit.public_key()
    assert isinstance(key, bytes) and len(key) == 32
    assert registro.abre().public_key() == key
    assert registro.abre(SecretosEspia()).public_key() != key


@pytest.mark.parametrize("bad", range(5))
def test_una_linea_cambiada_se_senala(registro: Registro, bad: int) -> None:
    lines = registro.llena()
    lines[bad] = lines[bad].replace(f"cosa.numero{bad}".encode(), b"cosa.inocente")
    registro.escribe(lines)
    assert registro.audit.verify() == bad + 1
    assert registro.abre().verify() == bad + 1


TAMPERS = {
    "borrar la primera": lambda x: x[1:],
    "borrar del medio": lambda x: x[:2] + x[3:],
    "borrar la ultima": lambda x: x[:-1],
    "borrar las dos ultimas": lambda x: x[:-2],
    "vaciar": lambda _x: [],
    "repetir": lambda x: x[:2] + [x[1]] + x[2:],
    "repetir la ultima": lambda x: [*x, x[-1]],
    "reordenar": lambda x: [x[1], x[0], *x[2:]],
    "meter basura": lambda x: [*x[:2], b"hola\n", *x[2:]],
    "meter JSON raro": lambda x: [*x[:2], b"[1, 2]\n", *x[2:]],
    "anadir al final": lambda x: [*x, b"{}\n"],
    "cortar una linea": lambda x: [*x[:-1], x[-1][:-5]],
    "bytes rotos": lambda x: [*x[:-1], b"\xff\xfe\n"],
    "otra firma": lambda x: [*x[:-1], swap_value(x[-1], x[0])],
}


def swap_value(line: bytes, donor: bytes) -> bytes:
    """Le pone a una línea los campos largos (firma y hash) de otra."""
    one, other = json.loads(line), json.loads(donor)
    mixed = {k: other.get(k, v) if isinstance(v, str) and len(v) >= 64 else v for k, v in one.items()}
    return json.dumps(mixed).encode() + b"\n"


@pytest.mark.parametrize("tamper", TAMPERS.values(), ids=TAMPERS.keys())
def test_cualquier_retoque_se_nota(registro: Registro, tamper: Any) -> None:
    lines = registro.llena()
    registro.escribe(tamper(lines))
    assert registro.audit.verify() is not None
    assert registro.abre().verify() is not None
    registro.escribe(lines)
    assert registro.audit.verify() is None


def test_borrar_el_fichero_se_nota(registro: Registro) -> None:
    registro.llena()
    registro.file.unlink()
    assert registro.audit.verify() is not None
    assert registro.abre().verify() is not None


def test_una_cadena_entera_de_otra_clave_no_vale(registro: Registro, tmp_path: Path) -> None:
    registro.llena()
    (tmp_path / "otro").mkdir()
    thief = Registro(tmp_path / "otro")
    thief.llena()
    assert thief.audit.verify() is None
    registro.escribe(thief.lineas())
    assert registro.abre().verify() is not None


PRIVATE = ("texto", "cuerpo", "contenido", "mensaje", "codigo", "consulta", "asunto", "nota")


@pytest.mark.parametrize("field", PRIVATE)
@pytest.mark.parametrize("shape", [lambda k, v: {k: v}, lambda k, v: {"datos": {k: v}}, lambda k, v: {"l": [{k: v}]}])
def test_los_textos_privados_no_se_guardan(registro: Registro, field: str, shape: Any) -> None:
    private = "perro tortuga"
    entry = registro.apunta("correo.enviar", args=shape(field, private))
    for text in (registro.texto, json.dumps(entry, ensure_ascii=False, default=str)):
        assert "perro" not in text and "tortuga" not in text
        assert hashlib.sha256(private.encode()).hexdigest() not in text
    assert "correo.enviar" in registro.texto


@pytest.mark.parametrize("name", ["nota", "mensaje"])
def test_tampoco_en_los_campos_de_mas(registro: Registro, name: str) -> None:
    registro.apunta(**{name: "perro tortuga"}, nodo_destino="nas")
    assert "perro" not in registro.texto and "nas" in registro.texto


def test_un_valor_largo_no_se_guarda_y_uno_corto_si(registro: Registro) -> None:
    registro.apunta(args={"nombre": "tortuga" + "x" * 80, "otro": "lechuza"})
    assert "tortuga" not in registro.texto and "lechuza" in registro.texto


def test_la_sal_del_hash_es_de_cada_nodo(registro: Registro, tmp_path: Path) -> None:
    (tmp_path / "otro").mkdir()
    other = Registro(tmp_path / "otro")

    def field(entry: dict[str, Any]) -> str:
        found = [v for k, v in walk(entry) if k == "texto"]
        assert found
        return json.dumps(found, sort_keys=True, default=str)

    one, two = (r.apunta(args={"texto": "perro tortuga"}) for r in (registro, other))
    assert field(one) != field(two)
    assert field(one) == field(registro.apunta(args={"texto": "perro tortuga"}))


def walk(data: Any) -> list[tuple[str, Any]]:
    if isinstance(data, dict):
        return [(k, v) for k, v in data.items()] + [x for v in data.values() for x in walk(v)]
    return [x for v in data for x in walk(v)] if isinstance(data, list | tuple) else []


def test_los_secretos_no_se_guardan(registro: Registro) -> None:
    shaped = "ghp_" + "aB3dE6gH9" * 4
    registro.apunta(args={"a": f"x {SECRETO}", "b": [SECRETO], "c": {"d": shaped}}, secrets_known=(SECRETO,))
    registro.apunta(reasons=(f"motivo {SECRETO}",), secrets_known=(SECRETO,), extra_x=SECRETO)
    assert SECRETO not in registro.texto and shaped not in registro.texto
    assert registro.audit.verify() is None


@pytest.mark.parametrize("field", ["url", "destino"])
def test_de_una_url_no_se_guarda_la_consulta(registro: Registro, field: str) -> None:
    registro.apunta("web.abrir", args={field: "https://example.com/pagina?q=perro&t=tortuga"})
    assert "example.com/pagina" in registro.texto
    assert "perro" not in registro.texto and "tortuga" not in registro.texto


def test_since_da_lo_posterior_y_de_quien_se_pide(registro: Registro) -> None:
    for n, origin in enumerate([ANA, BEA, ANA, BEA, BEA]):
        registro.apunta(f"cosa.numero{n}", origin)
    assert [f"cosa.numero{n}" in str(e) for n, e in enumerate(registro.audit.since(0))] == [True] * 5
    hers = registro.audit.since(0, user="bea")
    assert [f"cosa.numero{n}" in str(e) for n, e in zip((1, 3, 4), hers, strict=True)] == [True] * 3
    assert registro.audit.since(0, user="nadie") == []
    later = registro.audit.since(3)
    assert 2 <= len(later) <= 3 and "cosa.numero4" in str(later[-1])
    assert not any("cosa.numero0" in str(e) for e in later)


def test_podar_borra_lo_viejo_y_la_cadena_sigue_cuadrando(registro: Registro) -> None:
    registro.llena(3)
    registro.reloj.avanza(1000)
    cut = registro.reloj.now
    registro.llena(2)
    registro.apunta("cosa.ultima")
    assert registro.audit.prune(cut) == 3
    assert "cosa.numero2" not in registro.texto and "cosa.ultima" in registro.texto
    assert registro.audit.verify() is None
    assert registro.abre().verify() is None
    registro.apunta("cosa.despues")
    assert registro.audit.verify() is None
    assert registro.audit.prune(cut) == 0
    assert registro.audit.verify() is None


@pytest.mark.parametrize("cut", [lambda x: x[1:], lambda x: x[:-1], lambda x: [x[0], *x[2:]]])
def test_tras_podar_los_retoques_se_siguen_notando(registro: Registro, cut: Any) -> None:
    registro.llena(3)
    registro.reloj.avanza(1000)
    when = registro.reloj.now
    registro.llena(3)
    registro.audit.prune(when)
    registro.escribe(cut(registro.lineas()))
    assert registro.audit.verify() is not None
    assert registro.abre().verify() is not None
