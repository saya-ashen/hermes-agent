# Remote Commands Temporary Changelog

Date: 2026-04-02
Status: Temporary implementation log

## What was completed

- Added remote command transport in `agent/remote_client.py`:
  - New `run_command(...)` against `/v1/commands`
  - Sends `command_name`, `args`, `platform="cli"`, optional `raw_input`, optional `request_id`
  - Maintains `X-Hermes-Session-Id` continuity
  - Normalizes compatibility failures (`404/405/501` and deterministic `403` split)
  - Validates response discriminated union (`text|markdown|rich|state_change|error`)

- Added command API endpoint in `gateway/platforms/api_server.py`:
  - Registered `POST /v1/commands`
  - Validates request shape and `platform == "cli"`
  - Enforces canonical slashless lowercase `command_name`
  - Rejects aliases/non-canonical names with `error.code="invalid_command_name"`
  - Returns structured response and session header

- Added remote P0 command dispatch in `cli.py`:
  - P0 set: `help`, `commands`, `status`, `new`, `title`, `retry`, `undo`, `usage`, `insights`, `compress`
  - Dispatch gate: `remote_mode && remote.commands.enabled && !remote.commands.disable_dispatch`
  - No silent local fallback for unavailable remote command API
  - Explicit user-facing handling for `remote_command_api_unavailable`, `forbidden`, generic errors
  - Applies returned `state_patch` and checks mutating-command `state_version`
  - Provides resync guidance for `version_mismatch` / `stale_state`

- Added config defaults and migration in `hermes_cli/config.py`:
  - `remote.commands.enabled: false`
  - `remote.commands.disable_dispatch: false`
  - Config version bump `11 -> 12`

## Test coverage added/updated

- `tests/agent/test_remote_client.py`
  - Added `run_command` contract/compat/protocol/union tests

- `tests/gateway/test_api_server.py`
  - Added `/v1/commands` endpoint tests (validation, canonical enforcement, marker handling)

- `tests/test_cli_init.py`
  - Added remote routing tests (gate/kill switch/P0/alias/state patch/resync guidance)

## Verification snapshot

- `python -m pytest tests/agent/test_remote_client.py tests/test_cli_init.py tests/gateway/test_api_server.py -q`
  - Result: `151 passed`

- `python -m pytest tests/gateway/ tests/test_model_tools.py -q`
  - Result: `1856 passed, 1 skipped`

- `python -m pytest tests/test_cli_init.py -q`
  - Result: `32 passed`

## Notes

- This is a temporary changelog for quick review visibility.
- User has manually completed merge for this work.
