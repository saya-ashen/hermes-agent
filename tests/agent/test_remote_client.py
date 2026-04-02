from unittest.mock import Mock

import pytest
import requests

from agent.remote_client import RemoteSessionClient, RemoteSessionError


def _resp(*, status=200, body=None, headers=None, iter_lines=None, text=""):
    r = Mock()
    r.status_code = status
    r.headers = headers or {}
    r.text = text
    if isinstance(body, Exception):
        r.json = Mock(side_effect=body)
    else:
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


def test_run_command_posts_expected_payload_and_headers():
    client = RemoteSessionClient(base_url="https://example.com", api_key="sk", model="m")
    client.remote_session_id = "sess-1"
    client._session.post = Mock(return_value=_resp(
        status=200,
        headers={"X-Hermes-Session-Id": "sess-2"},
        body={"ok": True, "type": "text", "content": "ok"},
    ))

    result = client.run_command("status", args="--json", raw_input="/status --json", request_id="req-123")

    assert result["ok"] is True
    assert client.remote_session_id == "sess-2"
    _, kwargs = client._session.post.call_args
    assert kwargs["json"] == {
        "command_name": "status",
        "args": "--json",
        "raw_input": "/status --json",
        "platform": "cli",
        "request_id": "req-123",
    }
    assert kwargs["headers"]["Authorization"] == "Bearer sk"
    assert kwargs["headers"]["X-Hermes-Session-Id"] == "sess-1"


def test_run_command_handles_404_405_501_as_unavailable():
    client = RemoteSessionClient(base_url="https://example.com")
    for code in (404, 405, 501):
        client._session.post = Mock(return_value=_resp(status=code, body={"error": {"message": "nope"}}))
        with pytest.raises(RemoteSessionError, match="remote_command_api_unavailable"):
            client.run_command("status")


def test_run_command_handles_403_marker_split():
    client = RemoteSessionClient(base_url="https://example.com")

    marker_header = _resp(
        status=403,
        headers={"X-Hermes-Error-Class": "remote_command_api_unavailable"},
        body={"error": {"message": "blocked"}},
    )
    client._session.post = Mock(return_value=marker_header)
    with pytest.raises(RemoteSessionError, match="remote_command_api_unavailable"):
        client.run_command("status")

    marker_body = _resp(
        status=403,
        body={"error": {"code": "remote_command_api_unavailable", "message": "blocked"}},
    )
    client._session.post = Mock(return_value=marker_body)
    with pytest.raises(RemoteSessionError, match="remote_command_api_unavailable"):
        client.run_command("status")

    forbidden = _resp(
        status=403,
        body={"error": {"code": "forbidden", "message": "denied"}},
    )
    client._session.post = Mock(return_value=forbidden)
    with pytest.raises(RemoteSessionError, match="forbidden"):
        client.run_command("status")


def test_run_command_raises_transport_error_on_timeout():
    client = RemoteSessionClient(base_url="https://example.com")
    client._session.post = Mock(side_effect=requests.Timeout("timed out"))
    with pytest.raises(RemoteSessionError, match="Remote request failed"):
        client.run_command("status")


def test_run_command_raises_protocol_error_on_malformed_json():
    client = RemoteSessionClient(base_url="https://example.com")
    client._session.post = Mock(return_value=_resp(status=200, body=ValueError("bad json")))
    with pytest.raises(RemoteSessionError, match="invalid JSON"):
        client.run_command("status")


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"ok": True, "type": "text", "content": "x"}, "x"),
        ({"ok": True, "type": "markdown", "content": "# x"}, "# x"),
        ({"ok": True, "type": "rich", "schema_version": "1", "rich_payload": {"k": "v"}}, None),
        ({"ok": True, "type": "state_change", "state_version": 1, "state_patch": {"messages": []}}, None),
    ],
)
def test_run_command_accepts_union_success_shapes(body, expected):
    client = RemoteSessionClient(base_url="https://example.com")
    client._session.post = Mock(return_value=_resp(status=200, body=body))
    result = client.run_command("status")
    assert result["type"] == body["type"]
    if expected is not None:
        assert result["content"] == expected


@pytest.mark.parametrize(
    "body",
    [
        {"ok": True, "type": "text"},
        {"ok": True, "type": "markdown"},
        {"ok": True, "type": "rich", "schema_version": "1"},
        {"ok": True, "type": "rich", "rich_payload": {}},
        {"ok": True, "type": "state_change", "state_version": 1},
        {"ok": True, "type": "state_change", "state_patch": {}},
        {"ok": True, "type": "wat"},
        {"ok": False, "type": "error"},
    ],
)
def test_run_command_rejects_invalid_union_shapes(body):
    client = RemoteSessionClient(base_url="https://example.com")
    client._session.post = Mock(return_value=_resp(status=200, body=body))
    with pytest.raises(RemoteSessionError, match="Invalid /v1/commands response"):
        client.run_command("status")
