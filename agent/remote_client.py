"""HTTP client for routing CLI turns to a remote Hermes API server."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional

import requests


class RemoteSessionError(RuntimeError):
    """Raised when a remote Hermes request fails."""


class RemoteSessionClient:
    """Thin client for Hermes OpenAI-compatible `/v1/chat/completions`."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = 600,
    ):
        if not base_url:
            raise ValueError("base_url is required for RemoteSessionClient")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model or "hermes-agent"
        self.timeout = timeout
        self.remote_session_id: Optional[str] = None
        self._session = requests.Session()

    def run_turn(
        self,
        *,
        user_message: str,
        conversation_history: List[Dict[str, Any]],
        system_prompt: Optional[str] = None,
        stream: bool = False,
        stream_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        messages: List[Dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        for msg in conversation_history:
            role = msg.get("role")
            if role not in ("user", "assistant"):
                continue
            content = msg.get("content", "")
            if isinstance(content, str):
                messages.append({"role": role, "content": content})

        messages.append({"role": "user", "content": user_message})

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": bool(stream),
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.remote_session_id:
            headers["X-Hermes-Session-Id"] = self.remote_session_id

        url = f"{self.base_url}/v1/chat/completions"
        try:
            response = self._session.post(
                url,
                headers=headers,
                json=payload,
                timeout=self.timeout,
                stream=bool(stream),
            )
        except requests.RequestException as exc:
            raise RemoteSessionError(f"Remote request failed: {exc}") from exc

        remote_session = response.headers.get("X-Hermes-Session-Id")
        if remote_session:
            self.remote_session_id = remote_session

        if response.status_code >= 400:
            detail = self._extract_error_message(response)
            raise RemoteSessionError(detail)

        if stream:
            final_text = self._consume_sse(response, stream_callback)
        else:
            final_text = self._consume_json(response)

        new_history = list(conversation_history)
        new_history.append({"role": "user", "content": user_message})
        new_history.append({"role": "assistant", "content": final_text})
        return {
            "final_response": final_text,
            "messages": new_history,
            "failed": False,
            "remote_session_id": self.remote_session_id,
        }

    @staticmethod
    def _consume_json(response: requests.Response) -> str:
        try:
            body = response.json()
        except ValueError as exc:
            raise RemoteSessionError("Remote API returned invalid JSON") from exc

        choices = body.get("choices") or []
        if not choices:
            return ""
        message = choices[0].get("message") or {}
        return str(message.get("content") or "")

    @staticmethod
    def _consume_sse(
        response: requests.Response,
        stream_callback: Optional[Callable[[str], None]],
    ) -> str:
        chunks: List[str] = []
        for raw_line in response.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            if not raw_line.startswith("data: "):
                continue
            data = raw_line[6:].strip()
            if data == "[DONE]":
                break
            try:
                event = json.loads(data)
            except json.JSONDecodeError:
                continue

            choices = event.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            text = delta.get("content")
            if not text:
                continue
            text = str(text)
            chunks.append(text)
            if stream_callback:
                stream_callback(text)

        return "".join(chunks)

    @staticmethod
    def _extract_error_message(response: requests.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            text = (response.text or "").strip()
            return text or f"Remote API error ({response.status_code})"
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            msg = err.get("message")
            if msg:
                return str(msg)
        if isinstance(err, str) and err:
            return err
        return f"Remote API error ({response.status_code})"
