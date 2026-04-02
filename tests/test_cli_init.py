"""Tests for HermesCLI initialization -- catches configuration bugs
that only manifest at runtime (not in mocked unit tests)."""

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _make_cli(env_overrides=None, config_overrides=None, **kwargs):
    """Create a HermesCLI instance with minimal mocking."""
    import importlib

    _clean_config = {
        "model": {
            "default": "anthropic/claude-opus-4.6",
            "base_url": "https://openrouter.ai/api/v1",
            "provider": "auto",
        },
        "display": {"compact": False, "tool_progress": "all"},
        "agent": {},
        "terminal": {"env_type": "local"},
    }
    if config_overrides:
        _clean_config.update(config_overrides)
    clean_env = {"LLM_MODEL": "", "HERMES_MAX_ITERATIONS": ""}
    if env_overrides:
        clean_env.update(env_overrides)
    prompt_toolkit_stubs = {
        "prompt_toolkit": MagicMock(),
        "prompt_toolkit.history": MagicMock(),
        "prompt_toolkit.styles": MagicMock(),
        "prompt_toolkit.patch_stdout": MagicMock(),
        "prompt_toolkit.application": MagicMock(),
        "prompt_toolkit.layout": MagicMock(),
        "prompt_toolkit.layout.processors": MagicMock(),
        "prompt_toolkit.filters": MagicMock(),
        "prompt_toolkit.layout.dimension": MagicMock(),
        "prompt_toolkit.layout.menus": MagicMock(),
        "prompt_toolkit.widgets": MagicMock(),
        "prompt_toolkit.key_binding": MagicMock(),
        "prompt_toolkit.completion": MagicMock(),
        "prompt_toolkit.formatted_text": MagicMock(),
        "prompt_toolkit.auto_suggest": MagicMock(),
    }
    with patch.dict(sys.modules, prompt_toolkit_stubs), \
         patch.dict("os.environ", clean_env, clear=False):
        import cli as _cli_mod
        _cli_mod = importlib.reload(_cli_mod)
        with patch.object(_cli_mod, "get_tool_definitions", return_value=[]), \
             patch.dict(_cli_mod.__dict__, {"CLI_CONFIG": _clean_config}):
            return _cli_mod.HermesCLI(**kwargs)


class TestMaxTurnsResolution:
    """max_turns must always resolve to a positive integer, never None."""

    def test_default_max_turns_is_integer(self):
        cli = _make_cli()
        assert isinstance(cli.max_turns, int)
        assert cli.max_turns == 90

    def test_explicit_max_turns_honored(self):
        cli = _make_cli(max_turns=25)
        assert cli.max_turns == 25

    def test_none_max_turns_gets_default(self):
        cli = _make_cli(max_turns=None)
        assert isinstance(cli.max_turns, int)
        assert cli.max_turns == 90

    def test_env_var_max_turns(self):
        """Env var is used when config file doesn't set max_turns."""
        cli_obj = _make_cli(env_overrides={"HERMES_MAX_ITERATIONS": "42"})
        assert cli_obj.max_turns == 42

    def test_legacy_root_max_turns_is_used_when_agent_key_exists_without_value(self):
        cli_obj = _make_cli(config_overrides={"agent": {}, "max_turns": 77})
        assert cli_obj.max_turns == 77

    def test_max_turns_never_none_for_agent(self):
        """The value passed to AIAgent must never be None (causes TypeError in run_conversation)."""
        cli = _make_cli()
        assert isinstance(cli.max_turns, int) and cli.max_turns == 90


class TestVerboseAndToolProgress:
    def test_default_verbose_is_bool(self):
        cli = _make_cli()
        assert isinstance(cli.verbose, bool)

    def test_tool_progress_mode_is_string(self):
        cli = _make_cli()
        assert isinstance(cli.tool_progress_mode, str)
        assert cli.tool_progress_mode in ("off", "new", "all", "verbose")


class TestBusyInputMode:
    def test_default_busy_input_mode_is_interrupt(self):
        cli = _make_cli()
        assert cli.busy_input_mode == "interrupt"

    def test_busy_input_mode_queue_is_honored(self):
        cli = _make_cli(config_overrides={"display": {"busy_input_mode": "queue"}})
        assert cli.busy_input_mode == "queue"

    def test_unknown_busy_input_mode_falls_back_to_interrupt(self):
        cli = _make_cli(config_overrides={"display": {"busy_input_mode": "bogus"}})
        assert cli.busy_input_mode == "interrupt"

    def test_queue_command_works_while_busy(self):
        """When agent is running, /queue should still put the prompt in _pending_input."""
        cli = _make_cli()
        cli._agent_running = True
        cli.process_command("/queue follow up")
        assert cli._pending_input.get_nowait() == "follow up"

    def test_queue_command_works_while_idle(self):
        """When agent is idle, /queue should still queue (not reject)."""
        cli = _make_cli()
        cli._agent_running = False
        cli.process_command("/queue follow up")
        assert cli._pending_input.get_nowait() == "follow up"

    def test_queue_mode_routes_busy_enter_to_pending(self):
        """In queue mode, Enter while busy should go to _pending_input, not _interrupt_queue."""
        cli = _make_cli(config_overrides={"display": {"busy_input_mode": "queue"}})
        cli._agent_running = True
        # Simulate what handle_enter does for non-command input while busy
        text = "follow up"
        if cli.busy_input_mode == "queue":
            cli._pending_input.put(text)
        else:
            cli._interrupt_queue.put(text)
        assert cli._pending_input.get_nowait() == "follow up"
        assert cli._interrupt_queue.empty()

    def test_interrupt_mode_routes_busy_enter_to_interrupt(self):
        """In interrupt mode (default), Enter while busy goes to _interrupt_queue."""
        cli = _make_cli()
        cli._agent_running = True
        text = "redirect"
        if cli.busy_input_mode == "queue":
            cli._pending_input.put(text)
        else:
            cli._interrupt_queue.put(text)
        assert cli._interrupt_queue.get_nowait() == "redirect"
        assert cli._pending_input.empty()


class TestSingleQueryState:
    def test_voice_and_interrupt_state_initialized_before_run(self):
        """Single-query mode calls chat() without going through run()."""
        cli = _make_cli()
        assert cli._voice_tts is False
        assert cli._voice_mode is False
        assert cli._voice_tts_done.is_set()
        assert hasattr(cli, "_interrupt_queue")
        assert hasattr(cli, "_pending_input")


class TestRemoteModeConfig:
    def test_remote_mode_uses_remote_runtime_values(self):
        cli_obj = _make_cli(
            remote_url="https://remote.example",
            remote_key="rk-1234",
        )

        assert cli_obj.remote_mode is True
        assert cli_obj.provider == "remote"
        assert cli_obj.requested_provider == "remote"
        assert cli_obj.base_url == "https://remote.example"
        assert cli_obj.api_key == "rk-1234"

    def test_remote_mode_blocks_local_config_command(self):
        cli_obj = _make_cli(remote_url="https://remote.example")

        with patch.object(cli_obj, "show_config") as mock_show_config, patch("cli._cprint") as mock_cprint:
            result = cli_obj.process_command("/config")

        assert result is True
        mock_show_config.assert_not_called()
        if mock_cprint.called:
            rendered = " ".join(str(call.args[0]) for call in mock_cprint.call_args_list if call.args)
            assert "remote mode" in rendered.lower()

    def test_remote_mode_blocks_local_resume_command(self):
        cli_obj = _make_cli(remote_url="https://remote.example")

        with patch.object(cli_obj, "_handle_resume_command") as mock_resume:
            result = cli_obj.process_command("/resume abc")

        assert result is True
        mock_resume.assert_not_called()

    def test_new_session_resets_remote_session_id(self):
        cli_obj = _make_cli(remote_url="https://remote.example")
        assert cli_obj.remote_client is not None
        cli_obj.remote_client.remote_session_id = "remote-session-1"

        cli_obj.new_session(silent=True)

        assert cli_obj.remote_client.remote_session_id is None


class TestHistoryDisplay:
    def test_history_numbers_only_visible_messages_and_summarizes_tools(self, capsys):
        cli = _make_cli()
        cli.conversation_history = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "Hello"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "call_1"}, {"id": "call_2"}],
            },
            {"role": "tool", "content": "tool output 1"},
            {"role": "tool", "content": "tool output 2"},
            {"role": "assistant", "content": "All set."},
            {"role": "user", "content": "A" * 250},
        ]

        cli.show_history()
        output = capsys.readouterr().out

        assert "[You #1]" in output
        assert "[Hermes #2]" in output
        assert "(requested 2 tool calls)" in output
        assert "[Tools]" in output
        assert "(2 tool messages hidden)" in output
        assert "[Hermes #3]" in output
        assert "[You #4]" in output
        assert "[You #5]" not in output
        assert "A" * 250 in output
        assert "A" * 250 + "..." not in output


class TestRootLevelProviderOverride:
    """Root-level provider/base_url in config.yaml must NOT override model.provider."""

    def test_model_provider_wins_over_root_provider(self, tmp_path, monkeypatch):
        """model.provider takes priority — root-level provider is only a fallback."""
        import yaml

        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        monkeypatch.setenv("HERMES_HOME", str(hermes_home))

        config_path = hermes_home / "config.yaml"
        config_path.write_text(yaml.safe_dump({
            "provider": "opencode-go",  # stale root-level key
            "model": {
                "default": "google/gemini-3-flash-preview",
                "provider": "openrouter",  # correct canonical key
            },
        }))

        import cli
        monkeypatch.setattr(cli, "_hermes_home", hermes_home)
        cfg = cli.load_cli_config()

        assert cfg["model"]["provider"] == "openrouter"

    def test_root_provider_ignored_when_default_model_provider_exists(self, tmp_path, monkeypatch):
        """Even when model.provider is the default 'auto', root-level provider is ignored."""
        import yaml

        hermes_home = tmp_path / ".hermes"
        hermes_home.mkdir()
        monkeypatch.setenv("HERMES_HOME", str(hermes_home))

        config_path = hermes_home / "config.yaml"
        config_path.write_text(yaml.safe_dump({
            "provider": "opencode-go",  # stale root key
            "model": {
                "default": "google/gemini-3-flash-preview",
                # no explicit model.provider — defaults provide "auto"
            },
        }))

        import cli
        monkeypatch.setattr(cli, "_hermes_home", hermes_home)
        cfg = cli.load_cli_config()

        # Root-level "opencode-go" must NOT leak through
        assert cfg["model"]["provider"] != "opencode-go"

    def test_normalize_root_model_keys_moves_to_model(self):
        """_normalize_root_model_keys migrates root keys into model section."""
        from hermes_cli.config import _normalize_root_model_keys

        config = {
            "provider": "opencode-go",
            "base_url": "https://example.com/v1",
            "model": {
                "default": "some-model",
            },
        }
        result = _normalize_root_model_keys(config)
        # Root keys removed
        assert "provider" not in result
        assert "base_url" not in result
        # Migrated into model section
        assert result["model"]["provider"] == "opencode-go"
        assert result["model"]["base_url"] == "https://example.com/v1"

    def test_normalize_root_model_keys_does_not_override_existing(self):
        """Existing model.provider is never overridden by root-level key."""
        from hermes_cli.config import _normalize_root_model_keys

        config = {
            "provider": "stale-provider",
            "model": {
                "default": "some-model",
                "provider": "correct-provider",
            },
        }
        result = _normalize_root_model_keys(config)
        assert result["model"]["provider"] == "correct-provider"
        assert "provider" not in result  # root key still cleaned up


class TestProviderResolution:
    def test_api_key_is_string_or_none(self):
        cli = _make_cli()
        assert cli.api_key is None or isinstance(cli.api_key, str)

    def test_base_url_is_string(self):
        cli = _make_cli()
        assert isinstance(cli.base_url, str)
        assert cli.base_url.startswith("http")

    def test_model_is_string(self):
        cli = _make_cli()
        assert isinstance(cli.model, str)
        assert isinstance(cli.model, str) and '/' in cli.model


class TestRemoteCommandRouting:
    def _make_remote_cli(self, monkeypatch, config_overrides=None):
        cfg = {
            "remote": {
                "commands": {
                    "enabled": True,
                    "disable_dispatch": False,
                }
            }
        }
        if config_overrides:
            cfg.update(config_overrides)
        return _make_cli(remote_url="https://example.com", remote_key="sk-test", config_overrides=cfg)

    def test_remote_p0_command_uses_run_command_when_enabled(self, monkeypatch):
        cli = self._make_remote_cli(monkeypatch)
        cli.show_help = MagicMock()
        cli.remote_client.run_command = MagicMock(return_value={
            "ok": True,
            "type": "text",
            "content": "remote help",
        })

        cli.process_command("/help")

        cli.remote_client.run_command.assert_called_once_with(
            "help",
            args="",
            raw_input="/help",
            request_id=None,
        )
        cli.show_help.assert_not_called()

    def test_remote_flag_off_keeps_existing_local_behavior(self, monkeypatch):
        cli = self._make_remote_cli(
            monkeypatch,
            config_overrides={"remote": {"commands": {"enabled": False, "disable_dispatch": False}}},
        )
        cli.show_help = MagicMock()
        cli.remote_client.run_command = MagicMock()

        cli.process_command("/help")

        cli.show_help.assert_called_once()
        cli.remote_client.run_command.assert_not_called()

    def test_remote_kill_switch_disables_remote_dispatch(self, monkeypatch):
        cli = self._make_remote_cli(
            monkeypatch,
            config_overrides={"remote": {"commands": {"enabled": True, "disable_dispatch": True}}},
        )
        cli.show_help = MagicMock()
        cli.remote_client.run_command = MagicMock()

        cli.process_command("/help")

        cli.show_help.assert_called_once()
        cli.remote_client.run_command.assert_not_called()

    def test_alias_is_sent_as_canonical_command_name(self, monkeypatch):
        cli = self._make_remote_cli(monkeypatch)
        cli.remote_client.run_command = MagicMock(return_value={
            "ok": True,
            "type": "state_change",
            "state_version": 1,
            "state_patch": {},
        })

        cli.process_command("/reset")

        cli.remote_client.run_command.assert_called_once()
        args, kwargs = cli.remote_client.run_command.call_args
        assert args[0] == "new"
        assert kwargs["raw_input"] == "/reset"

    def test_non_p0_command_stays_local(self, monkeypatch):
        cli = self._make_remote_cli(monkeypatch)
        cli.show_config = MagicMock()
        cli.remote_client.run_command = MagicMock()

        cli.process_command("/config")

        cli.show_config.assert_called_once()
        cli.remote_client.run_command.assert_not_called()

    def test_unavailable_remote_command_api_shows_explicit_message(self, monkeypatch, capsys):
        cli = self._make_remote_cli(monkeypatch)
        cli.remote_client.run_command = MagicMock(side_effect=Exception("remote_command_api_unavailable"))
        printed = []
        monkeypatch.setitem(cli.process_command.__globals__, "_cprint", lambda text: printed.append(str(text)))

        cli.process_command("/help")
        output = "\n".join(printed).lower()
        assert "remote" in output and "unavailable" in output

    def test_state_patch_applies_before_next_turn(self, monkeypatch):
        cli = self._make_remote_cli(monkeypatch)
        cli.conversation_history = [{"role": "user", "content": "old"}]
        cli.remote_client.run_command = MagicMock(return_value={
            "ok": True,
            "type": "state_change",
            "content": "reset",
            "state_version": 2,
            "state_patch": {
                "conversation_history": [{"role": "assistant", "content": "fresh"}],
                "session_id": "remote-session-2",
            },
        })

        cli.process_command("/new")

        assert cli.conversation_history == [{"role": "assistant", "content": "fresh"}]
        assert cli.session_id == "remote-session-2"

    def test_version_mismatch_error_shows_resync_guidance(self, monkeypatch, capsys):
        cli = self._make_remote_cli(monkeypatch)
        cli.remote_client.run_command = MagicMock(return_value={
            "ok": False,
            "type": "error",
            "error": {"code": "version_mismatch", "message": "stale client state"},
        })
        printed = []
        monkeypatch.setitem(cli.process_command.__globals__, "_cprint", lambda text: printed.append(str(text)))

        cli.process_command("/undo")
        output = "\n".join(printed).lower()
        assert "version_mismatch" in output
        assert "/new" in output
