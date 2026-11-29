"""La puerta única: toda acción, venga del modelo, de una receta, de un atajo o de otro nodo, pasa por aquí.

accion = guardian.prepare(herramienta, argumentos, conversacion)
permiso = await guardian.authorize(accion, conversacion)
if permiso.allowed:
    resultado = await guardian.perform(accion, permiso, ejecutar)
"""

from __future__ import annotations

import copy
import hmac
import secrets as random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from core.trust.approvals import ApprovalCenter, Pending
from core.trust.audit import Audit
from core.trust.identity import Origin, UserStore
from core.trust.inspect import normalize_address
from core.trust.limits import Limits
from core.trust.lock import Lock
from core.trust.policy import Action, Decision, Level, PolicyEngine
from core.trust.provenance import DataStore, Source, Taint
from core.trust.secrets import SecretStore

RECEIPT_SECONDS = 60.0
POLICY_DIGEST = "politicas_huella"
UNLOCK = "bloqueo.quitar"


class Conversation:
    """Lo que la seguridad recuerda de una conversación. El origen se fija al crearla y no cambia."""

    def __init__(self, origin: Origin) -> None:
        self.origin = origin
        self.data = DataStore()
        self.taint = Taint()

    def clear(self) -> None:
        self.data.clear()
        self.taint.clear()


@dataclass(frozen=True)
class Outcome:
    allowed: bool
    level: Level
    code: str  # ok, prohibido, bloqueado, limite, denegado, usuario_desconocido
    reasons: tuple[str, ...] = ()
    asked: bool = False  # hubo que preguntar
    stop: bool = False  # se corta el turno: no se busca otro camino
    receipt: str = ""


@dataclass(frozen=True)
class _Permit:
    action: Action
    expires: float
    origin: Origin
    outcome: Outcome = field(repr=False)


Present = Callable[[Pending], Awaitable[None]]


def _nobody(_user: str) -> frozenset[str]:
    return frozenset()


def _no_secrets() -> tuple[str, ...]:
    return ()


class Guardian:
    def __init__(
        self,
        policy: PolicyEngine,
        approvals: ApprovalCenter,
        *,
        users: UserStore,
        secrets: SecretStore,
        lock: Lock,
        limits: Limits,
        audit: Audit,
        contacts: Callable[[str], frozenset[str]] = _nobody,
        present: Present | None = None,
        known_secrets: Callable[[], tuple[str, ...]] = _no_secrets,
    ) -> None:
        self.policy = policy
        self.approvals = approvals
        self.users = users
        self.lock = lock
        self.limits = limits
        self.audit = audit
        self.present = present
        self._secrets = secrets
        self._contacts = contacts
        self._known = known_secrets
        self._clock = approvals.clock
        self._permits: dict[str, _Permit] = {}
        self.policies_changed()

    # --- decidir -------------------------------------------------------------------------------------------------------

    def prepare(
        self,
        tool: str,
        args: Mapping[str, Any],
        talk: Conversation,
        *,
        node: str = "local",
        profile: str = "pc",
        resource: str = "",
    ) -> Action:
        """Resuelve las referencias y etiqueta la procedencia de cada argumento."""
        args = copy.deepcopy(dict(args))  # que nadie lo cambie por debajo entre decidir y ejecutar
        resolved: dict[str, Any] = {}
        sources: dict[str, Source] = {}
        for name, value in args.items():
            resolved[name], source = talk.data.resolve(value)
            resolved[name] = copy.deepcopy(resolved[name])
            sources[name] = talk.taint.of(value, source)
        return Action(tool, resolved, sources, node, profile, resource, talk.origin.user)

    def decide(self, action: Action, talk: Conversation) -> Decision:
        if action.user != talk.origin.user:
            return Decision(Level.PROHIBIDO, ("usuario_distinto",))
        return self.policy.decide(
            action,
            channel=talk.origin.channel.value,
            contacts=frozenset(normalize_address(c) for c in self._contacts(action.user)) - {""},
            secrets=self._known(),
            may_use=self.users.may_use,
        )

    async def authorize(self, action: Action, talk: Conversation) -> Outcome:
        origin = talk.origin
        action = copy.deepcopy(action)  # se decide, se pregunta y se ejecuta sobre esta copia
        user = self.users.get(origin.user)
        if user is None:
            return self._refuse(action, origin, Level.PROHIBIDO, "usuario_desconocido", (), stop=True)
        decision = self.decide(action, talk)
        level, reasons = decision.level, decision.reasons
        if level is Level.PROHIBIDO:
            return self._refuse(action, origin, level, "prohibido", reasons, stop=True)
        if self.lock.locked(origin.user) and (not origin.local or level >= Level.DIRECTO):
            return self._refuse(action, origin, level, "bloqueado", reasons, stop=True)
        verdict = self.limits.check(origin, action.node, level, action.digest(), user.tz)
        if verdict.startswith("para:"):
            return self._refuse(action, origin, level, "limite", (*reasons, verdict), stop=True)
        if verdict:
            level, reasons = Level.CONFIRMA, (*reasons, verdict)
        asked = level is Level.CONFIRMA
        if asked and not await self._confirm(action, origin, reasons):
            return self._refuse(action, origin, level, "denegado", reasons, asked=True)
        if asked and self.lock.locked(origin.user):  # alguien ha bloqueado mientras se preguntaba
            return self._refuse(action, origin, level, "bloqueado", reasons, asked=True, stop=True)
        receipt = random.token_urlsafe(24)
        outcome = Outcome(True, level, "ok", reasons, asked, receipt=receipt)
        now = self._clock()
        self._permits = {k: p for k, p in self._permits.items() if p.expires > now}
        self._permits[receipt] = _Permit(action, now + RECEIPT_SECONDS, origin, outcome)
        self._record(action, origin, level, "autorizada", reasons)
        return outcome

    async def _confirm(self, action: Action, origin: Origin, reasons: tuple[str, ...], *, strong: bool = False) -> bool:
        if self.present is None:
            return False
        pending = self.approvals.create(action, origin, reasons, second_factor=True, only_strong=strong)
        try:
            await self.present(pending)
            return await self.approvals.wait(pending)
        finally:
            self.approvals.discard(pending)

    def _refuse(
        self,
        action: Action,
        origin: Origin,
        level: Level,
        code: str,
        reasons: tuple[str, ...],
        *,
        asked: bool = False,
        stop: bool = False,
    ) -> Outcome:
        self._record(action, origin, level, code, reasons)
        return Outcome(False, level, code, reasons, asked, stop)

    def _record(self, action: Action, origin: Origin, level: Level, result: str, reasons: tuple[str, ...]) -> None:
        self.audit.record(
            origin=origin, action=action, level=level, result=result, reasons=reasons, secrets_known=self._known()
        )

    # --- ejecutar ------------------------------------------------------------------------------------------------------

    async def perform(self, action: Action, outcome: Outcome, run: Callable[[Action], Awaitable[Any]]) -> Any:
        """La única forma de ejecutar: con un recibo recién dado para esta acción exacta, que se gasta aquí."""
        permit = self._permits.pop(outcome.receipt, None)
        if (
            permit is None
            or not hmac.compare_digest(permit.action.digest(), action.digest())
            or self._clock() >= permit.expires
        ):
            raise PermissionError("acción sin autorizar")
        level, reasons = permit.outcome.level, permit.outcome.reasons
        try:
            result = await run(permit.action)
        except BaseException:
            self._record(permit.action, permit.origin, level, "fallo", reasons)
            raise
        self._record(permit.action, permit.origin, level, "hecho", reasons)
        return result

    # --- bloquear ------------------------------------------------------------------------------------------------------

    def set_lock(self, locked: bool, origin: Origin) -> None:
        """Bloquear, desde cualquier canal, solo lo propio. También anula lo autorizado y lo que estaba preguntándose.
        Por aquí no se desbloquea: para eso está `unlock`."""
        if locked is not True:
            raise PermissionError("para desbloquear, unlock()")
        self.lock.lock(origin.user)
        self.approvals.cancel(origin.user)
        self._permits = {k: p for k, p in self._permits.items() if p.origin.user != origin.user}
        self._record(Action("bloqueo.poner", {}, user=origin.user), origin, Level.LIBRE, "hecho", ())

    async def unlock(self, origin: Origin, *, totp: str = "", recovery: str = "") -> bool:
        """En local: con un código de recuperación, o con el TOTP más una passkey (o el dispositivo) del mismo usuario."""
        action = Action(UNLOCK, {}, user=origin.user)
        factors = self.approvals.factors
        ok = False
        if origin.local and self.users.get(origin.user) is not None:
            if recovery:
                ok = factors.recovery(origin.user).use(recovery)
            elif totp and factors.totp(origin.user).verify(totp):
                ok = await self._confirm(action, origin, ("desbloquear",), strong=True)
        if ok:
            self.lock.unlock(origin.user)
        self._record(action, origin, Level.CONFIRMA, "hecho" if ok else "denegado", ())
        return ok

    # --- integridad de las políticas -----------------------------------------------------------------------------------

    def policies_changed(self) -> bool:
        """La primera vez se apunta la huella; si luego cambia sin aceptarse, lo DIRECTO pide segundo factor."""
        known = self._secrets.get(POLICY_DIGEST)
        if known is None:
            self._secrets.set(POLICY_DIGEST, self.policy.digest)
        self.policy.strict = known is not None and known != self.policy.digest
        return self.policy.strict

    def accept_policies(self, origin: Origin, code: str) -> bool:
        user = self.users.get(origin.user)
        if not origin.local or user is None or not self.approvals.factors.totp(origin.user).verify(code):
            return False
        self._secrets.set(POLICY_DIGEST, self.policy.digest)
        self.policy.strict = False
        self._record(Action("politicas.aceptar", {}, user=origin.user), origin, Level.CONFIRMA, "hecho", ())
        return True
