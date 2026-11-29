"""Aprobaciones: token de un solo uso con caducidad, atado a la acción exacta y al usuario, más su segundo factor."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets as random
import time
from dataclasses import dataclass, field

from core.trust.factors import Clock, Factors
from core.trust.identity import Channel, Origin
from core.trust.policy import Action

TTL = 120.0
# Además de donde se pidió, el mismo usuario puede contestar desde aquí.
ANSWERS_ANYWHERE = (Channel.WEB, Channel.APP)


@dataclass
class Pending:
    token: str
    digest: str
    action: Action
    origin: Origin
    reasons: tuple[str, ...]
    expires: float
    second_factor: bool
    only_strong: bool = False  # el TOTP no basta: passkey o dispositivo
    said_yes: bool = False
    has_factor: bool = False
    approved: bool = False
    closed: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def user(self) -> str:
        return self.origin.user

    @property
    def done(self) -> bool:
        return self.closed.is_set()

    def challenge(self) -> bytes:
        """Lo que se firma: la acción exacta y este token. Una firma no sirve para otra acción ni otra vez."""
        return hashlib.sha256(f"diogenes-aprobar-v1|{self.token}|{self.digest}".encode()).digest()


class ApprovalCenter:
    def __init__(self, factors: Factors, *, ttl: float = TTL, clock: Clock = time.time) -> None:
        self.factors = factors
        self._ttl = ttl
        self.clock = clock
        self._pending: dict[str, Pending] = {}

    def create(
        self,
        action: Action,
        origin: Origin,
        reasons: tuple[str, ...],
        *,
        second_factor: bool,
        only_strong: bool = False,
    ) -> Pending:
        token = random.token_urlsafe(24)
        expires = self.clock() + self._ttl
        pending = Pending(token, action.digest(), action, origin, reasons, expires, second_factor, only_strong)
        self._pending[token] = pending
        return pending

    def open(self, user: str) -> list[Pending]:
        return [p for p in list(self._pending.values()) if p.user == user and self._alive(p)]

    def cancel(self, user: str | None = None) -> None:
        for pending in list(self._pending.values()):
            if user is None or pending.user == user:
                self._close(pending, False)

    def discard(self, pending: Pending) -> None:
        """Cierra con no lo que siga abierto."""
        self._close(pending, False)

    def _alive(self, pending: Pending) -> bool:
        if not pending.done and self.clock() >= pending.expires:
            self._close(pending, False)
        return not pending.done

    def _close(self, pending: Pending, approved: bool) -> None:
        self._pending.pop(pending.token, None)
        if not pending.done:
            pending.approved = approved
            pending.closed.set()

    def _find(self, token: str, user: str) -> Pending | None:
        if not isinstance(token, str):
            return None
        wanted = token.encode(errors="replace")
        found = next((p for p in list(self._pending.values()) if hmac.compare_digest(p.token.encode(), wanted)), None)
        return found if found is not None and found.user == user and self._alive(found) else None

    def _settle(self, pending: Pending) -> bool:
        if pending.said_yes and (pending.has_factor or not pending.second_factor):
            self._close(pending, True)
        return True

    def answer(self, token: str, yes: bool, origin: Origin) -> bool:
        pending = self._find(token, origin.user)
        if pending is None or (origin.key != pending.origin.key and origin.channel not in ANSWERS_ANYWHERE):
            return False
        if yes is not True:
            self._close(pending, False)
            return True
        pending.said_yes = True
        return self._settle(pending)

    def give_totp(self, token: str, user: str, code: str) -> bool:
        pending = self._find(token, user)
        if pending is None or pending.only_strong or not self.factors.totp(user).verify(code):
            return False
        pending.has_factor = True
        return self._settle(pending)

    def give_passkey(
        self,
        token: str,
        user: str,
        credential_id: str,
        client_data: bytes,
        authenticator_data: bytes,
        signature: bytes,
    ) -> bool:
        pending = self._find(token, user)
        return pending is not None and self._strong(
            pending,
            self.factors.passkeys.verify(
                user,
                credential_id,
                challenge=pending.challenge(),
                client_data=client_data,
                authenticator_data=authenticator_data,
                signature=signature,
            ),
        )

    def give_device(self, token: str, user: str, device: str, signature: bytes) -> bool:
        pending = self._find(token, user)
        return pending is not None and self._strong(
            pending, self.factors.devices.verify(user, device, pending.challenge(), signature)
        )

    def _strong(self, pending: Pending, verified: bool) -> bool:
        """La passkey y el dispositivo son a la vez el Sí y el factor: quien firma ve lo que aprueba."""
        if verified:
            pending.said_yes = pending.has_factor = True
            self._settle(pending)
        return verified

    async def wait(self, pending: Pending) -> bool:
        try:
            while self._alive(pending):
                left = min(1.0, max(0.001, pending.expires - self.clock()))
                try:
                    await asyncio.wait_for(pending.closed.wait(), left)
                except TimeoutError:
                    continue
            return pending.approved
        finally:
            self._close(pending, False)
