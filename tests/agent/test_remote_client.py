from unittest.mock import Mock

import pytest

from agent.remote_client import RemoteSessionClient, RemoteSessionError


def _resp(*, status=200, body=None, headers=None, iter_lines=None, text=""):
    r = Mock()
    r.status_code = status
    r.headers = headers or {}
    r.text = text
    r.json = Mock(return_value=body or {})
    if iter_lines is None:
        r.iter_lines = Mock(return_value=[])
    else:
        r.iter_lines = Mock(return_value=iter_lines)
    return r


def test_run_turn_non_stream_updates_remote_session_and_history():
    client = RemoteSessionClient(base_url="https://example.com", api_key="k", model="m")
    client._session.post = Mock(return_value=_resp(
        headers={"X-Hermes-Session-Id": "remote-1"},
        body={"choices": [{"message": {"content": "hello"}}]},
    ))

    result = client.run_turn(
        user_message="hi",
        conversation_history=[],
        stream=False,
    )

    assert result["final_response"] == "hello"
    assert result["remote_session_id"] == "remote-1"
    assert result["messages"][-2:] == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]


def test_run_turn_stream_consumes_sse_and_invokes_callback():
    client = RemoteSessionClient(base_url="https://example.com")
    stream_lines = [
        'data: {"choices":[{"delta":{"role":"assistant"}}]}',
        'data: {"choices":[{"delta":{"content":"he"}}]}',
        'data: {"choices":[{"delta":{"content":"llo"}}]}',
        "data: [DONE]",
    ]
    client._session.post = Mock(return_value=_resp(iter_lines=stream_lines))
    seen = []

    result = client.run_turn(
        user_message="hi",
        conversation_history=[],
        stream=True,
        stream_callback=seen.append,
    )

    assert result["final_response"] == "hello"
    assert seen == ["he", "llo"]


def test_run_turn_raises_remote_error_message_from_error_body():
    client = RemoteSessionClient(base_url="https://example.com")
    client._session.post = Mock(return_value=_resp(
        status=401,
        body={"error": {"message": "bad key"}},
    ))

    with pytest.raises(RemoteSessionError, match="bad key"):
        client.run_turn(user_message="hi", conversation_history=[])
