"""Motor de políticas: LIBRE, DIRECTO, CONFIRMA o PROHIBIDO para cada acción.

La tabla vive en `configuracion/politicas.json`. El código pone un suelo que el fichero no puede bajar; lo que no está en
la tabla es CONFIRMA; y nodos, canales y usuarios solo pueden subir el nivel.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from core.trust.inspect import has_secret, is_hidden_command, is_protected_path, normalize_address
from core.trust.provenance import Source


class Level(IntEnum):
    LIBRE = 0
    DIRECTO = 1
    CONFIRMA = 2
    PROHIBIDO = 3


# Suelo en código: el fichero puede subir estos niveles, nunca bajarlos.
FLOOR: Mapping[Level, tuple[str, ...]] = {
    Level.DIRECTO: ("correo.enviar", "correo.responder", "mensajes.*", "energia.suspender"),
    Level.CONFIRMA: (
        *("*.borrar*", "*.delete*", "*.vaciar*", "*.reenviar", "*terminal*", "*.comando", "shell.*", "software.*"),
        *("energia.apagar", "energia.reiniciar", "cuentas.*", "usuarios.*", "nodos.emparejar", "nodos.revocar"),
        *("plugins.*", "pagos.*", "actualizaciones.*", "cerraduras.*", "alarmas.*", "camaras.*", "garaje.*"),
    ),
    Level.PROHIBIDO: ("politicas.*", "secretos.*", "auditoria.*", "bloqueo.*", "panico.*", "contrasenas.*"),
}
KINDS = frozenset(
    {
        "destinatario",
        "url",
        "ruta",
        "importe",
        "comando",
        "nodo",
        "entidad",
        "texto_fuera",
        "adjunto",
        "lista",
        "servicio",
    }
)
OUTPUTS = frozenset({"local", "externa", "cuarentena"})


@dataclass(frozen=True)
class ToolPolicy:
    level: Level
    sensitive: Mapping[str, str] = field(default_factory=dict)  # argumento → tipo (KINDS)
    output: str = "externa"  # local | externa (contamina la conversación) | cuarentena (solo referencias)


@dataclass(frozen=True)
class Action:
    """Una llamada ya resuelta (sin referencias), con la procedencia de cada argumento."""

    tool: str
    args: Mapping[str, Any]
    sources: Mapping[str, Source] = field(default_factory=dict)
    node: str = "local"
    node_profile: str = "pc"
    resource: str = ""
    user: str = ""

    def digest(self) -> str:
        body = [self.tool, dict(self.args), self.node, self.resource, self.user]
        return hashlib.sha256(json.dumps(body, sort_keys=True, default=repr).encode()).hexdigest()


@dataclass(frozen=True)
class Decision:
    level: Level
    reasons: tuple[str, ...] = ()


class PolicyError(Exception):
    """El fichero de políticas no se puede usar: Diogenes no arranca."""


def _level(name: Any) -> Level:
    try:
        return Level[name]
    except KeyError:
        raise PolicyError(f"nivel desconocido: {name!r}") from None


def _tool(name: str, spec: Any) -> ToolPolicy:
    spec = {"nivel": spec} if isinstance(spec, str) else dict(spec)
    policy = ToolPolicy(_level(spec.pop("nivel")), dict(spec.pop("sensibles", {})), spec.pop("salida", "local"))
    if spec or not set(policy.sensitive.values()) <= KINDS or policy.output not in OUTPUTS:
        raise PolicyError(f"herramienta mal descrita: {name}")
    return policy


def _rules(data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Las reglas por nodo, canal o usuario: {nombre: {"niveles": {patrón: Level}, "permitidas": [patrones] | None}}."""
    found = {}
    for name, rule in data.items():
        allowed = rule.get("permitidas")
        levels = {pattern: _level(level) for pattern, level in rule.get("niveles", {}).items()}
        if not set(rule) <= {"niveles", "permitidas"} or not (allowed is None or isinstance(allowed, list)):
            raise PolicyError(f"reglas mal descritas: {name}")
        found[name] = {"niveles": levels, "permitidas": allowed}
    return found


NOBODY: frozenset[str] = frozenset()


def nobody(_user: str, _resource: str) -> bool:
    """Sin saber de quién es un recurso, no es de quien lo pide."""
    return False


def _texts(value: Any) -> list[str]:
    """Todos los textos de un argumento, a cualquier profundidad (también las claves)."""
    if isinstance(value, dict):
        return [t for pair in value.items() for part in pair for t in _texts(part)]
    if isinstance(value, (list, tuple, set, frozenset)):
        return [t for item in value for t in _texts(item)]
    return [value if isinstance(value, str) else repr(value)]


def floor_of(tool: str) -> Level:
    return max(
        (level for level, patterns in FLOOR.items() if any(fnmatchcase(tool, p) for p in patterns)),
        default=Level.LIBRE,
    )


class PolicyEngine:
    def __init__(self, data: Mapping[str, Any], *, digest: str = "") -> None:
        try:
            self._tools = {name: _tool(name, spec) for name, spec in dict(data.get("herramientas", {})).items()}
            self.default = max(_level(data.get("por_defecto", "CONFIRMA")), Level.CONFIRMA)
            self._rules = {scope: _rules(data.get(scope, {})) for scope in ("nodos", "canales", "usuarios")}
            self.mass = int(data.get("umbral_masivo", 10))
            self.services = frozenset(map(str, data.get("servicios_reiniciables", [])))
            self.limits: dict[str, Any] = dict(data.get("limites", {}))
            start, end = data.get("horas_raras", (1, 6))
            self.odd_hours = (int(start), int(end))
            self.inverses = frozenset(map(str, data.get("inversas", [])))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise PolicyError(f"políticas mal escritas: {exc}") from exc
        self.digest = digest
        self.strict = False  # el fichero ha cambiado sin aceptarse: lo DIRECTO pide segundo factor

    @classmethod
    def load(cls, path: Path) -> PolicyEngine:
        try:
            raw = Path(path).read_bytes()
            data = json.loads(raw)
        except (OSError, ValueError) as exc:
            raise PolicyError(f"no puedo leer las políticas: {exc}") from exc
        if not isinstance(data, dict):
            raise PolicyError("las políticas no son un objeto")
        return cls(data, digest=hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest())

    def tool(self, name: str) -> ToolPolicy:
        return self._tools.get(name) or ToolPolicy(self.default)

    def known(self, name: str) -> bool:
        return name in self._tools

    def names(self) -> frozenset[str]:
        return frozenset(self._tools)

    def decide(
        self,
        action: Action,
        *,
        channel: str,
        contacts: frozenset[str] = NOBODY,
        secrets: tuple[str, ...] = (),
        may_use: Callable[[str, str], bool] = nobody,
    ) -> Decision:
        spec = self.tool(action.tool)
        found = [(max(spec.level, floor_of(action.tool)), "")]
        if not self.known(action.tool):
            found.append((self.default, "herramienta_desconocida"))
        if action.resource and not may_use(action.user, action.resource):
            found.append((Level.PROHIBIDO, "recurso_ajeno"))
        found += self._by_rules(action, channel)
        for arg, value in action.args.items():
            kind = spec.sensitive.get(arg) if self.known(action.tool) else "texto_fuera"
            if kind is not None and value not in (None, "", [], {}):
                found += self._by_argument(action, arg, kind, value, contacts, secrets)
        level = max(level for level, _ in found)
        if self.strict and level is Level.DIRECTO:
            level = Level.CONFIRMA
            found.append((level, "politicas_sin_aceptar"))
        return Decision(level, tuple(dict.fromkeys(reason for _, reason in found if reason)))

    def _by_rules(self, action: Action, channel: str) -> list[tuple[Level, str]]:
        nodes = self._rules["nodos"]
        rules = (
            ("nodo", nodes.get(action.node)),
            ("nodo", nodes.get(f"perfil:{action.node_profile}")),
            ("canal", self._rules["canales"].get(channel)),
            ("usuario", self._rules["usuarios"].get(action.user)),
        )
        found = []
        for scope, rule in rules:
            if rule is None:
                continue
            allowed = rule["permitidas"]
            if allowed is not None and not any(fnmatchcase(action.tool, p) for p in allowed):
                found.append((Level.PROHIBIDO, f"{scope}_no_admite"))
            found += [(lvl, f"politica_{scope}") for p, lvl in rule["niveles"].items() if fnmatchcase(action.tool, p)]
        return found

    def _by_argument(
        self, action: Action, arg: str, kind: str, value: Any, contacts: frozenset[str], secrets: tuple[str, ...]
    ) -> list[tuple[Level, str]]:
        values = list(value) if isinstance(value, (list, tuple, set, frozenset)) else [value]
        texts = _texts(values)
        path = kind in ("ruta", "adjunto")
        rules = (
            (action.sources.get(arg) is not Source.USER, Level.CONFIRMA, f"dato_externo:{arg}"),
            (any(has_secret(t, secrets) for t in texts), Level.PROHIBIDO, "secreto"),
            (len(values) > self.mass, Level.CONFIRMA, "masivo"),
            (path and any("*" in t or "?" in t for t in texts), Level.CONFIRMA, "masivo"),
            (path and any(is_protected_path(t) for t in texts), Level.PROHIBIDO, "ruta_protegida"),
            (kind == "adjunto", Level.CONFIRMA, "adjunto"),
            (kind == "importe", Level.CONFIRMA, "importe"),
            (kind == "comando" and any(map(is_hidden_command, texts)), Level.PROHIBIDO, "comando_oculto"),
            (kind == "servicio" and not set(texts) <= self.services, Level.CONFIRMA, "servicio_fuera_de_lista"),
            (
                kind == "destinatario" and not all(normalize_address(t) in contacts for t in texts),
                Level.CONFIRMA,
                "destinatario_nuevo",
            ),
        )
        return [(level, reason) for condition, level, reason in rules if condition]
