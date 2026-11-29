"""Proveedor para cualquier servidor compatible con OpenAI (`/chat/completions`): LM Studio, llama-server, vLLM, la nube."""

from __future__ import annotations

import ipaddress
import json
from typing import Any
from urllib.parse import urlsplit

import httpx

from core.llm.base import LLMError, LLMResponse, LLMUsage, Message, ToolCall, ToolSpec

NO_RESULT = "(sin resultado)"


def is_loopback(url: str) -> bool:
    """Si la URL apunta a este mismo equipo. Todo lo demás cuenta como nube, también la red de casa."""
    try:
        host = urlsplit(url).hostname or ""
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def to_wire(messages: list[Message]) -> list[dict[str, Any]]:
    """El protocolo exige que cada llamada tenga un id y exactamente una respuesta. Un resultado sin su llamada (historial
    recortado) se descarta: nunca se convierte en un mensaje del usuario, porque es contenido externo."""
    wire: list[dict[str, Any]] = []
    waiting: list[tuple[str, str]] = []  # (id, herramienta) sin responder
    count = 0

    def close() -> None:
        wire.extend({"role": "tool", "tool_call_id": i, "content": NO_RESULT} for i, _ in waiting)
        waiting.clear()

    for m in messages:
        if m.role == "tool":
            match = next((w for w in waiting if w[1] == m.tool_name), None)
            if match is not None:
                waiting.remove(match)
                wire.append({"role": "tool", "tool_call_id": match[0], "content": m.content})
            continue
        close()
        item: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.tool_calls:
            item["tool_calls"] = []
            for call in m.tool_calls:
                count += 1
                waiting.append((f"call_{count}", call.name))
                function = {"name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False)}
                item["tool_calls"].append({"id": f"call_{count}", "type": "function", "function": function})
        wire.append(item)
    close()
    return wire


def arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except json.JSONDecodeError:
            raise LLMError("El modelo mandó unos argumentos que no son JSON.") from None
    if not isinstance(raw, dict):
        raise LLMError("El modelo mandó unos argumentos que no son un objeto.")
    return raw


class OpenAICompatProvider:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        api_key: str = "",
        max_tokens: int = 512,
        temperature: float = 0.2,
        timeout: float = 120.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        if not is_loopback(self.base_url) and not self.base_url.lower().startswith("https://"):
            raise LLMError(f"{self.base_url}: fuera de este equipo solo se admite https.")
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._options = {"max_tokens": max_tokens, "temperature": temperature}
        # sin seguir redirecciones (la clave no puede acabar en otro servidor) ni usar el proxy o el .netrc del sistema
        self._client = client or httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False)

    async def chat(self, messages: list[Message], tools: list[ToolSpec]) -> LLMResponse:
        body: dict[str, Any] = {"model": self.model, "messages": to_wire(messages), "stream": False, **self._options}
        if tools:
            specs = [{"name": t.name, "description": t.description, "parameters": t.parameters} for t in tools]
            body["tools"] = [{"type": "function", "function": s} for s in specs]
        try:
            response = await self._client.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers)
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.base_url} no responde ({type(exc).__name__}).") from exc
        if response.status_code != 200:
            # sin el cuerpo: puede repetir la clave o el mensaje del usuario
            raise LLMError(f"{self.base_url} devolvió {response.status_code}.")
        try:
            data = response.json()
            message = data["choices"][0]["message"]
            calls = tuple(
                ToolCall(str(c["function"]["name"]), arguments(c["function"].get("arguments")))
                for c in message.get("tool_calls") or []
            )
            usage = data.get("usage") or {}
            spent = LLMUsage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
            return LLMResponse(str(message.get("content") or ""), calls, spent)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError(f"{self.base_url} respondió algo que no entiendo ({type(exc).__name__}).") from exc

    async def aclose(self) -> None:
        await self._client.aclose()
