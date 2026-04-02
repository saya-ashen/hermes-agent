# Remote Commands Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement `POST /v1/commands` and route P0 slash commands to remote execution in CLI remote mode with strict contract validation, explicit compatibility errors, and session continuity.

**Architecture:** Add command transport in `RemoteSessionClient`, add server endpoint in API adapter, and gate CLI remote dispatch by rollout flag + kill switch before enabling P0 routing. Keep remote server authoritative for command side effects and structured errors; keep non-remote behavior unchanged.

**Tech Stack:** Python, aiohttp, pytest, existing Hermes command registry and gateway dispatch.

---

## Implementation Update (2026-04-02)

- Status: Completed and manually merged by user.
- Completed scope:
  - Added remote command client transport (`POST /v1/commands`) with compatibility mapping, deterministic `403` split handling, and response-union validation.
  - Added API endpoint `/v1/commands` with canonical `command_name` enforcement, alias rejection, platform validation, and session header continuity.
  - Added CLI remote-mode P0 command dispatch with rollout gate (`remote.commands.enabled`) and kill switch (`remote.commands.disable_dispatch`).
  - Added state synchronization handling (`state_patch`, `state_version`) and explicit guidance for `version_mismatch` / `stale_state`.
  - Added/updated tests across remote client, API server, and CLI routing paths.
- Implemented files:
  - `agent/remote_client.py`
  - `gateway/platforms/api_server.py`
  - `cli.py`
  - `hermes_cli/config.py`
  - `tests/agent/test_remote_client.py`
  - `tests/gateway/test_api_server.py`
  - `tests/test_cli_init.py`
- Verification snapshot:
  - `python -m pytest tests/agent/test_remote_client.py tests/test_cli_init.py tests/gateway/test_api_server.py -q` -> `151 passed`
  - `python -m pytest tests/gateway/ tests/test_model_tools.py -q` -> `1856 passed, 1 skipped`
  - `python -m pytest tests/test_cli_init.py -q` -> `32 passed`

### Task 1: Remote client command API (TDD)

**Files:**
- Modify: `agent/remote_client.py`
- Modify: `tests/agent/test_remote_client.py`

- [ ] **Step 1: Write failing tests for request shape and success path**
```python
def test_run_command_posts_expected_payload(...): ...
def test_run_command_includes_platform_cli_and_optional_request_id(...): ...
def test_run_command_updates_remote_session_id_from_response_header(...): ...
```

- [ ] **Step 2: Run tests to verify RED**
Run: `source venv/bin/activate && python -m pytest tests/agent/test_remote_client.py -q -k run_command`
Expected: FAIL for missing behavior.

- [ ] **Step 3: Write failing tests for compatibility and protocol validation**
```python
def test_run_command_raises_unavailable_for_404_405_501(...): ...
def test_run_command_handles_403_marker_split(...): ...
def test_run_command_raises_transport_error_on_timeout(...): ...
def test_run_command_raises_protocol_error_on_malformed_json(...): ...
def test_run_command_validates_union_required_fields(...): ...
def test_run_command_rejects_unknown_type(...): ...
```

- [ ] **Step 4: Run tests to verify RED for new cases**
Run: `source venv/bin/activate && python -m pytest tests/agent/test_remote_client.py -q -k "run_command and (404 or 405 or 501 or 403 or protocol or malformed or timeout or union or type)"`
Expected: FAIL for missing validation/mapping.

- [ ] **Step 5: Implement minimal `run_command(...)`**
```python
def run_command(self, command_name: str, args: str = "", raw_input: str | None = None, request_id: str | None = None) -> dict:
    # POST /v1/commands, include platform="cli"
    # include Authorization + X-Hermes-Session-Id headers
    # normalize compatibility/unavailable classes
    # validate discriminated response union
    # update remote_session_id from response header
```

- [ ] **Step 6: Run tests to verify GREEN**
Run: `source venv/bin/activate && python -m pytest tests/agent/test_remote_client.py -q`
Expected: PASS.


### Task 2: `/v1/commands` API endpoint + canonical enforcement (TDD)

**Files:**
- Modify: `gateway/platforms/api_server.py`
- Modify: `tests/gateway/test_api_server.py`

- [ ] **Step 1: Write failing endpoint tests**
```python
async def test_commands_missing_command_name_returns_400(...): ...
async def test_commands_rejects_non_cli_platform(...): ...
async def test_commands_alias_rejected_with_invalid_command_name(...): ...
async def test_commands_accepts_request_id_for_diagnostics(...): ...
async def test_commands_success_returns_ok_type_content_and_session_header(...): ...
async def test_commands_state_mutation_includes_state_version(...): ...
async def test_commands_malformed_handler_result_is_normalized_error(...): ...
```

- [ ] **Step 2: Run tests to verify RED**
Run: `source venv/bin/activate && python -m pytest tests/gateway/test_api_server.py -q -k commands`
Expected: FAIL before route/handler exists.

- [ ] **Step 3: Write failing tests for 403 split-path semantics**
```python
async def test_commands_403_with_marker_maps_to_remote_command_api_unavailable(...): ...
async def test_commands_403_without_marker_maps_to_forbidden(...): ...
```

- [ ] **Step 4: Run tests to verify RED for 403 behavior**
Run: `source venv/bin/activate && python -m pytest tests/gateway/test_api_server.py -q -k "commands and 403"`
Expected: FAIL for missing split-path handling.

- [ ] **Step 5: Implement `/v1/commands` handler**
```python
async def _handle_commands(self, request):
    # auth check + JSON parsing
    # validate command_name canonical slashless lowercase
    # reject aliases as invalid_command_name
    # validate platform == "cli"
    # accept optional request_id
    # dispatch via canonical gateway command path
    # return structured response + X-Hermes-Session-Id
```

- [ ] **Step 6: Run tests to verify GREEN**
Run: `source venv/bin/activate && python -m pytest tests/gateway/test_api_server.py -q -k commands`
Expected: PASS.


### Task 3: Add rollout flag + kill switch (TDD)

**Files:**
- Modify: `hermes_cli/config.py`
- Modify: `cli.py`
- Modify: `tests/test_cli_init.py`

- [ ] **Step 1: Write failing tests for routing gates**
```python
def test_remote_mode_p0_with_flag_off_uses_existing_behavior(...): ...
def test_remote_mode_p0_with_flag_on_uses_run_command(...): ...
def test_kill_switch_disables_remote_command_dispatch(...): ...
```

- [ ] **Step 2: Run tests to verify RED**
Run: `source venv/bin/activate && python -m pytest tests/test_cli_init.py -q -k "remote and (flag or kill)"`
Expected: FAIL before config and guard implementation.

- [ ] **Step 3: Implement config keys and precedence**
```python
# remote.commands.enabled
# remote.commands.disable_dispatch
# precedence: kill switch > enabled gate > dispatch eligibility
```

- [ ] **Step 4: Run tests to verify GREEN**
Run: `source venv/bin/activate && python -m pytest tests/test_cli_init.py -q -k "remote and (flag or kill)"`
Expected: PASS.


### Task 4: Route P0 commands remotely in CLI remote mode (TDD)

**Files:**
- Modify: `cli.py`
- Modify: `tests/test_cli_init.py`

- [ ] **Step 1: Write failing dispatch tests**
```python
@pytest.mark.parametrize("command_name", [
    "help", "commands", "status", "new", "title",
    "retry", "undo", "usage", "insights", "compress",
])
def test_p0_canonical_commands_dispatch_remotely(...): ...

def test_alias_input_dispatches_remote_with_canonical_command_name(...): ...
def test_non_p0_command_does_not_use_remote_command_path(...): ...
def test_remote_mode_command_api_unavailable_shows_explicit_message(...): ...
def test_non_remote_mode_keeps_existing_local_behavior(...): ...
```

- [ ] **Step 2: Run tests to verify RED**
Run: `source venv/bin/activate && python -m pytest tests/test_cli_init.py -q -k remote`
Expected: FAIL before P0 routing implementation.

- [ ] **Step 3: Implement gated P0 routing (no local fallback)**
```python
REMOTE_COMMAND_WAVE_P0 = {"help","commands","status","new","title","retry","undo","usage","insights","compress"}
if self.remote_mode and remote_commands_enabled and not remote_commands_killswitch and canonical in REMOTE_COMMAND_WAVE_P0:
    # call run_command and render response
```

- [ ] **Step 4: Run tests to verify GREEN**
Run: `source venv/bin/activate && python -m pytest tests/test_cli_init.py -q -k remote`
Expected: PASS.


### Task 5: State sync + structured errors continuity (TDD)

**Files:**
- Modify: `cli.py`
- Modify: `agent/remote_client.py`
- Modify: `gateway/platforms/api_server.py`
- Modify: `tests/test_cli_init.py`
- Modify: `tests/agent/test_remote_client.py`
- Modify: `tests/gateway/test_api_server.py`

- [ ] **Step 1: Write failing state-sync tests**
```python
def test_state_change_response_applies_state_patch_before_next_turn(...): ...
def test_version_mismatch_or_stale_state_shows_resync_guidance(...): ...
async def test_commands_echoes_or_generates_session_id(...): ...
```

- [ ] **Step 2: Write failing structured-error tests**
```python
async def test_commands_returns_structured_not_implemented_error(...): ...
async def test_commands_returns_structured_invalid_args_error(...): ...
```

- [ ] **Step 3: Run tests to verify RED**
Run: `source venv/bin/activate && python -m pytest tests/test_cli_init.py tests/agent/test_remote_client.py tests/gateway/test_api_server.py -q -k "state or stale_state or version_mismatch or not_implemented or invalid"`
Expected: FAIL before state/error implementation.

- [ ] **Step 4: Implement minimal state/error handling**
```python
# apply state_patch when present
# enforce state_version invariant for mutating success
# normalize {ok:false,type:"error",error:{code,message,details?}}
```

- [ ] **Step 5: Run tests to verify GREEN**
Run: `source venv/bin/activate && python -m pytest tests/test_cli_init.py tests/agent/test_remote_client.py tests/gateway/test_api_server.py -q -k "commands or run_command or remote"`
Expected: PASS.


### Task 6: Regression verification and spec alignment

**Files:**
- Modify (only if needed): `docs/superpowers/specs/2026-04-02-remote-commands-design.md`

- [ ] **Step 1: Run directly affected suites**
Run: `source venv/bin/activate && python -m pytest tests/agent/test_remote_client.py tests/test_cli_init.py tests/gateway/test_api_server.py -q`
Expected: PASS.

- [ ] **Step 2: Run broader sanity suites**
Run: `source venv/bin/activate && python -m pytest tests/gateway/ tests/test_model_tools.py -q`
Expected: PASS.

- [ ] **Step 3: Verify no non-remote behavior drift**
Run: `source venv/bin/activate && python -m pytest tests/test_cli_init.py -q`
Expected: PASS.

- [ ] **Step 4: Update spec only if contract changed in implementation**
```markdown
Keep spec and implementation exact-match for request fields, canonical enforcement, and compatibility markers.
```
