"""El núcleo de seguridad, conectado: toda llamada a una herramienta pasa por `Guardian.perform`.

`GuardedTools` envuelve las manos, así que da igual quién proponga la acción (un modelo, una receta, un atajo, una vista
previa): no hay otro camino. Se suma a la puerta de intención y a las confirmaciones del agente; no las sustituye.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from core import literal
from core.llm.base import ToolSpec
from core.mcp_client import ToolBackend
from core.trust.approvals import TTL, ApprovalCenter, Pending
from core.trust.audit import Audit
from core.trust.factors import Factors
from core.trust.guardian import Conversation, Guardian, Outcome
from core.trust.identity import Channel, Origin, UserStore
from core.trust.limits import Limits
from core.trust.lock import Lock
from core.trust.policy import Action, Level, PolicyEngine, PolicyError
from core.trust.provenance import Source, said_by_user
from core.trust.secrets import SecretStore
from hands.apps.models import normalize
from hands.files import ALIASES

OWNER = "dueno"
CONFIG_DIR = Path("configuracion")
PATHS = ("ruta", "destino")
POWER_TOOL, POWER_ACTIONS = "system.power", ("apagar", "reiniciar", "suspender", "cancelar")
CONFIRMED = "confirmado"
MAX_TRIES = 3
COMMANDS = frozenset({"/factor", "/factor_nuevo", "/bloquear", "/desbloquear", "/politicas", "/auditoria"})
REASONS = {
    "herramienta_desconocida": "no conozco esa herramienta",
    "politicas_sin_aceptar": "las políticas han cambiado y no las has aceptado",
    "secreto": "lleva algo que parece una clave",
    "ruta_protegida": "esa ruta está protegida",
    "masivo": "afecta a muchas cosas a la vez",
    "para:bucle": "lo mismo demasiadas veces en un minuto",
    "para:ritmo": "demasiadas acciones en un minuto",
    "para:directo": "demasiadas acciones delicadas en una hora",
}
LITERAL: dict[str, Callable[[object, str], str | None]] = {
    "sitio": literal.site,
    "url": literal.url,
    "consulta": literal.stretch,
}
AskCode = Callable[[str], Awaitable[str]]
AskYes = Callable[[str, dict[str, Any]], Awaitable[bool]]


class KeyringSecrets(SecretStore):
    """El almacén de credenciales del sistema. Cada carpeta de datos tiene el suyo."""

    def __init__(self, data: Path) -> None:
        import keyring
        from keyring.backends import fail, null

        backend = keyring.get_keyring()
        if isinstance(backend, (fail.Keyring, null.Keyring)) or "plaintext" in type(backend).__name__.casefold():
            raise PolicyError("este sistema no tiene un almacén de credenciales seguro")
        self._api = keyring
        self._service = f"diogenes-{hashlib.sha256(str(data.resolve()).encode()).hexdigest()[:12]}"

    def get(self, name: str) -> str | None:
        return self._api.get_password(self._service, name)

    def set(self, name: str, value: str) -> None:
        self._api.set_password(self._service, name, value)

    def delete(self, name: str) -> None:
        if self.get(name) is not None:
            self._api.delete_password(self._service, name)


def clean(text: str) -> str:
    """Sin caracteres de control: lo que se enseña para aprobar no puede borrar ni disfrazar la pregunta."""
    return "".join(c if c.isprintable() else "·" for c in text)


def reason_text(reason: str) -> str:
    if reason.startswith("dato_externo:"):
        return f"{reason.partition(':')[2]} no lo has escrito tú y puede venir de algo que he leído"
    return REASONS.get(reason, reason.replace("_", " "))


def policies_file(directory: Path = CONFIG_DIR) -> Path:
    real = directory / "politicas.json"
    return real if real.is_file() else directory / "politicas.example.json"


def split_command(line: str) -> tuple[str, str]:
    word, *rest = line.split(maxsplit=1) or [""]
    return word.casefold(), (rest[0].strip() if rest else "")


def is_security_command(line: str) -> bool:
    return split_command(line)[0] in COMMANDS


class Gate:
    def __init__(
        self, policy: PolicyEngine, secrets: SecretStore, data: Path | None, ask: AskCode, home: Path | None = None
    ) -> None:
        self._ask = ask
        self.ask_yes: AskYes | None = (
            None  # un sí del dueño en este PC: tecleado, pulsado, o dicho con la tecla pulsada
        )
        self._home = home or Path.home()
        users = UserStore(data / "usuarios.db" if data else ":memory:")
        if users.get(OWNER) is None:
            users.create(OWNER, "Dueño", admin=True)
        self.factors = Factors(secrets, rp_id="localhost", origins=())  # sin passkeys hasta que exista la web
        self.guardian = Guardian(
            policy,
            ApprovalCenter(self.factors),
            users=users,
            secrets=secrets,
            lock=Lock(data / "bloqueo.json" if data else None),
            limits=Limits(policy.limits, policy.odd_hours),
            audit=Audit(data / "auditoria.jsonl" if data else None, secrets, "local"),
            present=self._present,
            known_secrets=lambda: tuple(t for t in (os.environ.get("HANDS_MCP_TOKEN", ""),) if t),
        )
        self.talk = Conversation(Origin(Channel.LOCAL_TEXT, OWNER))
        self._orders: list[str] = []
        self._found: set[str] = set()
        self.own: dict[str, str] = {}  # lo que el código cambió en la última llamada
        self.outgoing = False  # en este turno ha salido algo del PC después de leer algo de fuera

    @classmethod
    def load(cls, data: Path, ask: AskCode, directory: Path = CONFIG_DIR) -> Gate:
        data.mkdir(parents=True, exist_ok=True)
        return cls(PolicyEngine.load(policies_file(directory)), KeyringSecrets(data), data, ask)

    def warnings(self) -> list[str]:
        found = []
        if self.guardian.policy.strict:
            found.append("AVISO: las políticas han cambiado. Míralas y acéptalas con /politicas aceptar.")
        if (line := self.guardian.audit.verify()) is not None:
            found.append(f"AVISO: el registro de auditoría no cuadra desde la línea {line}.")
        if not self.factors.totp(OWNER).configured:
            found.append("Sin segundo factor: lo que lo pida no se hará. Ponlo con /factor.")
        if self.guardian.lock.locked(OWNER):
            found.append("Diogenes está bloqueado: /desbloquear.")
        return found

    # --- cada turno -----------------------------------------------------------------------------------------------------

    def begin(self, channel: Channel, text: str) -> None:
        """Empieza un turno. El origen lo pone quien recibe la orden; lo leído antes sigue contando."""
        fresh = Conversation(Origin(channel, OWNER))
        fresh.data, fresh.taint = self.talk.data, self.talk.taint
        self.talk = fresh
        self.outgoing = False
        self._orders = [*self._orders[-19:], text]
        fresh.taint.order(text)

    def clear(self) -> None:
        self.talk.clear()
        self._orders, self._found = [], set()

    def panic(self) -> None:
        self.guardian.approvals.cancel(OWNER)

    # --- cada acción ----------------------------------------------------------------------------------------------------

    def _canonical(self, tool: str, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """El nombre por el que se juzga y los argumentos sin ambigüedad (las rutas, absolutas como las entiende hands)."""
        args = dict(args)
        if tool.startswith("files."):
            for name in PATHS:
                if isinstance(args.get(name), str) and args[name]:
                    folder = ALIASES.get(normalize(args[name]), args[name]) if name == "destino" else args[name]
                    if folder.replace("\\", "/").startswith(
                        ("//", "/??")
                    ):  # red o dispositivo: tal cual, lo prohíbe el núcleo
                        args[name] = folder
                        continue
                    args[name] = str(self._home / folder)
        action = args.get("accion")
        if tool == POWER_TOOL and action in POWER_ACTIONS:
            return f"energia.{action}", args
        return tool, args

    def _said(self, arg: str, before: Any, value: Any) -> bool:
        """¿Sale este argumento de lo que pidió el usuario, aunque el código lo haya escrito de otra forma?"""
        if arg not in PATHS or not isinstance(value, str):
            return False
        if arg == "ruta" and value.casefold() in self._found:
            return True
        words = normalize(" ".join(self._orders)).split()
        folder = any(str(self._home / name).casefold() == value.casefold() for w in words if (name := ALIASES.get(w)))
        return (arg == "destino" and folder) or said_by_user(before, self._orders)

    def _remember_found(self, args: dict[str, Any], output: str, clean_before: bool) -> None:
        """Las rutas que salieron de una búsqueda pedida por el usuario: abrirlas o leerlas es seguir su orden."""
        if not clean_before and not said_by_user(args.get("nombre"), self._orders):
            return
        try:
            found = json.loads(output).get("archivos", [])
        except (ValueError, AttributeError):
            return
        self._found = {str(self._home / str(path)).casefold() for path in found}

    async def call(self, backend: ToolBackend, tool: str, args: dict[str, Any]) -> str:
        talk = self.talk  # el de este turno, aunque empiece otro mientras se pregunta
        before = dict(args)
        name, args = self._canonical(tool, args)
        # Tras leer algo de fuera, lo que sale es el trozo literal de la orden de este turno, no el texto del modelo: en un
        # «mochis» suyo caben caracteres invisibles con datos. Si no hay tal trozo, es externo y se pide código.
        kinds = self.guardian.policy.tool(name).sensitive if talk.taint.tainted else {}
        outgoing = [a for a, kind in kinds.items() if kind in ("texto_fuera", "url")]
        order = self._orders[-1] if self._orders else ""
        own = {a: text for a in outgoing if (text := LITERAL.get(a, literal.phrase)(args.get(a), order)) is not None}
        args.update(own)
        self.own = own
        self.outgoing = self.outgoing or bool(outgoing)
        action = self.guardian.prepare(name, args, talk)
        said = {a: Source.USER for a, v in action.args.items() if v == args[a] and self._said(a, before.get(a), v)}
        unsure = {
            a: Source.USER if a in own and action.args[a] == args[a] else Source.EXTERNAL for a in outgoing if a in args
        }
        action = replace(action, sources={**action.sources, **said, **unsure})
        clean_before = not talk.taint.tainted
        if (vouched := await self._owner_vouches(action, talk)) is False:
            return "DENEGADO: no se ha aprobado."
        if vouched:
            action = replace(action, sources=dict.fromkeys(action.sources, Source.USER))
        outcome = await self.guardian.authorize(action, talk)
        if not outcome.allowed:
            return self._refusal(outcome)
        if self.guardian.policy.tool(name).output != "local":
            talk.taint.saw(name)

        async def run(allowed: Any) -> str:
            sent = dict(allowed.args)
            if tool == POWER_TOOL and outcome.asked:
                sent[CONFIRMED] = True  # ya lo ha aprobado una persona, con su segundo factor
            return await backend.call(tool, sent)

        output = str(await self.guardian.perform(action, outcome, run))
        if tool == "files.search":
            self._remember_found(args, output, clean_before)
        return output

    async def _owner_vouches(self, action: Action, talk: Conversation) -> bool | None:
        """Si lo único que pasa es que un dato puede no ser del dueño, y está aquí, basta con que lo vea y diga que sí: se le
        enseña justo lo que va a salir. None: no es ese caso (decide el núcleo, con su segundo factor)."""
        decision = self.guardian.decide(action, talk)
        only_foreign = decision.level is Level.CONFIRMA and all(r.startswith("dato_externo:") for r in decision.reasons)
        if not only_foreign or not decision.reasons or not talk.origin.local or self.ask_yes is None:
            return None
        shown = {k: clean(str(v)) for k, v in action.args.items() if v not in ("", None) and k != CONFIRMED}
        return await self.ask_yes(action.tool, {**shown, "aviso": "esto no está en lo que has pedido"})

    def _refusal(self, outcome: Outcome) -> str:
        why = "; ".join(reason_text(r) for r in outcome.reasons)
        if outcome.code == "denegado":
            hint = "" if self.factors.totp(OWNER).configured else " Hace falta segundo factor: ponlo con /factor."
            return f"DENEGADO: no se ha aprobado{f' ({why})' if why else ''}.{hint}"
        text = {
            "prohibido": "Eso no lo hago nunca",
            "bloqueado": "Estoy bloqueado: /desbloquear",
            "limite": "Me paro por seguridad",
        }.get(outcome.code, "No puedo hacerlo")
        body = {"ok": False, "parar": outcome.stop, "mensaje": f"{text}{f' ({why})' if why else ''}."}
        return json.dumps(body, ensure_ascii=False)

    async def _present(self, pending: Pending) -> None:
        """Pide el código en el PC. Una rutina no tiene a nadie delante: no se pregunta."""
        totp = self.factors.totp(OWNER)
        center = self.guardian.approvals
        if not pending.origin.local or pending.only_strong or not totp.configured:
            center.answer(pending.token, False, pending.origin)
            return
        shown = ", ".join(f"{k}: {clean(str(v))}" for k, v in pending.action.args.items())
        why = "; ".join(reason_text(r) for r in pending.reasons) or "es delicado"
        question = f"{pending.action.tool} — {shown or 'sin datos'} ({why}). Código de tu app, o «no»:"
        center.answer(pending.token, True, pending.origin)
        for _ in range(MAX_TRIES):
            try:
                code = await asyncio.wait_for(self._ask(question), TTL)
            except TimeoutError:
                break
            if not re.fullmatch(r"\s*\d{3}[\s-]?\d{3}\s*", code):
                break
            if center.give_totp(pending.token, OWNER, code):
                return
            question = "Ese código no vale. Otro, o «no»:"
        center.answer(pending.token, False, pending.origin)

    # --- comandos: solo los que se escriben en la consola --------------------------------------------------------------

    def command(self, line: str) -> str | None:
        """Comandos de seguridad. Nunca llegan al modelo, y quien llama solo pasa lo escrito en la consola."""
        word, rest = split_command(line)
        origin = Origin(Channel.LOCAL_TEXT, OWNER)
        totp, recovery = self.factors.totp(OWNER), self.factors.recovery(OWNER)
        if word == "/factor":
            if totp.configured:
                return "Ya tienes segundo factor. Si has perdido el móvil: /factor_nuevo <código de recuperación>."
            return self._enroll()
        if word == "/factor_nuevo":
            if not recovery.use(rest):
                return "Ese código de recuperación no vale."
            totp.remove()
            return self._enroll()
        if word == "/bloquear":
            if not recovery.left:
                return "Antes pon un segundo factor con /factor: sin él no podrías desbloquearme."
            self.guardian.set_lock(True, origin)
            return "Bloqueado. Para desbloquear: /desbloquear <código de recuperación>."
        if word == "/politicas":
            action, _, code = rest.partition(" ")
            if action == "aceptar":
                done = self.guardian.accept_policies(origin, code)
                return "Políticas aceptadas." if done else "No: hace falta /politicas aceptar <código de tu app>."
            return f"Políticas: {policies_file()} · {'sin aceptar' if self.guardian.policy.strict else 'aceptadas'}."
        if word == "/auditoria":
            bad = self.guardian.audit.verify()
            return "El registro cuadra." if bad is None else f"El registro no cuadra desde la línea {bad}."
        return None

    async def unlock(self, code: str) -> str:
        done = await self.guardian.unlock(Origin(Channel.LOCAL_TEXT, OWNER), recovery=code)
        return "Desbloqueado." if done else "Sigo bloqueado: ese código de recuperación no vale."

    def _enroll(self) -> str:
        uri = self.factors.totp(OWNER).enroll()
        codes = self.factors.recovery(OWNER).generate()
        return (
            f"Añade esto a tu app de códigos (no lo enseñes a nadie):\n  {uri}\n"
            "Guarda en papel estos códigos de recuperación, de un solo uso:\n  " + "\n  ".join(codes)
        )


class GuardedTools:
    """Unas manos que solo se mueven con permiso del núcleo."""

    def __init__(self, backend: ToolBackend, gate: Gate) -> None:
        self._backend = backend
        self._gate = gate

    @property
    def own(self) -> dict[str, str]:
        """Los argumentos que se enviaron en vez de los del modelo en la última llamada."""
        return self._gate.own

    @property
    def outgoing(self) -> bool:
        return self._gate.outgoing

    async def tools(self) -> list[ToolSpec]:
        return await self._backend.tools()

    async def call(self, name: str, arguments: dict[str, Any]) -> str:
        return await self._gate.call(self._backend, name, arguments)
