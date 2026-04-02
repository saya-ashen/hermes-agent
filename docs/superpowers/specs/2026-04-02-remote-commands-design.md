# Remote Slash Commands in CLI Remote Mode

## Context and Goal

Hermes CLI recently added remote chat mode (`remote_url` + `RemoteSessionClient`) that routes user turns to a remote `/v1/chat/completions` endpoint. In this mode, many slash commands are still executed locally in `HermesCLI.process_command()`, while a small set is blocked as local-only.

The goal of this design is to make common slash commands execute as true remote commands in remote mode, with deterministic behavior and session continuity, instead of local emulation.

## Problem Statement

Current remote mode has three gaps:

1. **Command locality mismatch**: high-frequency commands can still execute locally, creating behavior drift from remote runtime state.
2. **No dedicated command transport**: there is no first-class API contract for remote slash-command execution.
3. **Inconsistent operator experience**: users cannot rely on remote mode to represent the remote server as source of truth for command behavior.

## Scope

### In Scope

- Add a first-class remote command API (`POST /v1/commands`).
- Route prioritized slash commands from CLI to remote server when `remote_mode=True`.
- Preserve session continuity through `X-Hermes-Session-Id`.
- Define structured error semantics for network, command, and compatibility failures.
- Add tests for client behavior, CLI dispatch behavior, and API command handling.

### Out of Scope (Current Phase)

- Re-architecting all slash command implementations.
- Permanent classification of all CLI-only commands.
- Non-CLI platform command UX redesign.

### Deferred Candidates (Post P1/P2 Evaluation)

The following commands are deferred for later evaluation after P1/P2 stabilization, and are not classified as permanently local:

- `/clear`, `/config`, `/tools`, `/toolsets`, `/skills`
- `/platforms`, `/plugins`, `/browser`, `/paste`, `/skin`

Each deferred command will be evaluated using:

- remote implementability,
- user value in remote mode,
- security/permission boundary implications.

## Proposed Architecture

### API Contract

Add a new endpoint on the remote Hermes service:

- **Method/Path**: `POST /v1/commands`
- **Headers**:
  - `Authorization: Bearer <key>` (optional, same as existing remote mode)
  - `X-Hermes-Session-Id: <id>` (optional on first request, required for continuity)
- **Request Body**:
  - `command_name`: slashless lowercase canonical command ID (e.g., `"status"`)
  - Aliases are not accepted on this endpoint; non-canonical names MUST return `ok=false`, `type="error"`, `error.code="invalid_command_name"`.
  - `args`: argument tail (string)
  - `raw_input`: optional original user command string for diagnostics/audit
  - `platform`: fixed `"cli"`
  - `request_id`: optional trace ID
- **Response Body (discriminated union)**:
  - Common fields:
    - `ok`: boolean
    - `type`: `"text" | "markdown" | "rich" | "state_change" | "error"`
    - `remote_session_id`: optional echoed value
    - `state_version`: required for any state-mutating command success
    - `state_patch`: optional on any success type when client reconciliation is required
  - For `type="text"` or `type="markdown"`:
    - `content`: string (required)
  - For `type="rich"`:
    - `schema_version`: string (required)
    - `rich_payload`: object (required)
  - For `type="state_change"`:
    - `content`: optional human-readable summary
    - `state_patch`: object (required)
    - `state_version`: integer (required)
  - For failures (`ok=false`, `type="error"`):
    - `error`: `{ code, message, details? }` (required)

The response should also include `X-Hermes-Session-Id` header for consistency with `/v1/chat/completions`.

### CLI Routing

In `HermesCLI.process_command()`:

- Continue resolving aliases to canonical command names via `hermes_cli.commands.resolve_command()`.
- In remote mode, if command is in the remote-eligible set, call `RemoteSessionClient.run_command(...)`.
- Local execution path remains unchanged for non-eligible commands.
- No silent fallback to local execution when remote command API is unavailable or unsupported.

### State Authority and Synchronization Contract

Remote mode uses a **server-authoritative state model**.

- The remote server is the source of truth for session history and command side effects.
- `POST /v1/commands` may mutate session state and should return `state_version` and `state_patch` when relevant.
- CLI remote command handling must apply `state_patch` locally before allowing the next turn.
- On version conflicts, server returns `error.code="version_mismatch"` (or `"stale_state"`); CLI asks the user to resync (`/new`) or retries with server-provided recovery metadata.
- Invariant: for any command that mutates server session state, response MUST include `state_version`; if client-local reconciliation is needed, response MUST include `state_patch` regardless of `type`.

Transition note: existing `run_turn(...)` currently includes local conversation history; rollout should converge to server-authoritative continuity keyed by `X-Hermes-Session-Id` and server-side history.

### Remote Client

Extend `agent/remote_client.py`:

- Add `run_command(...)` method with request/response behavior parallel to `run_turn(...)`.
- Reuse shared session state (`self.remote_session_id`) and update from response header.
- Normalize errors into `RemoteSessionError` with stable, user-actionable messages.

### Server-side Command Dispatch

Implement remote command handler by reusing existing canonical command dispatch principles already used in gateway command routing (canonical resolution + centralized handlers), so behavior remains aligned and command logic is not duplicated.

## Command Prioritization

### P0 (First Wave)

- `/help`, `/commands`, `/status`, `/new`, `/title`
- `/retry`, `/undo`, `/usage`, `/insights`, `/compress`

Rationale: highest-frequency and session/observability-critical commands.

### P1 (Second Wave)

- `/provider`, `/personality`, `/reasoning`, `/yolo`, `/verbose`, `/voice`

Rationale: runtime behavior toggles that should be server-authoritative in remote mode.

### P2 (Third Wave)

- `/background`, `/btw`, `/rollback`, `/stop`, `/reload-mcp`, `/resume`

Rationale: higher operational complexity and stronger coupling to remote orchestration/runtime controls.

## Compatibility and Fallback Rules

1. **Remote command API unavailable**: if `POST /v1/commands` returns HTTP `404`, `405`, or `501`, CLI surfaces explicit upgrade guidance under one user-facing class: `remote_command_api_unavailable`.
2. **Proxy/policy rejection path**: HTTP `403` is mapped to `remote_command_api_unavailable` only when either header `X-Hermes-Error-Class=remote_command_api_unavailable` or body `error.code="remote_command_api_unavailable"` is present. Otherwise treat as policy denial (`forbidden`) and keep raw diagnostics.
3. **Not implemented command**: server returns structured `error.code="not_implemented"`; CLI prints clear unsupported-command message.
4. **No local shadow execution**: command remains failed in remote mode instead of falling back locally.
5. **Non-remote mode**: existing local command behavior remains unchanged.

## Error Handling Model

### Error Classes

- **Transport errors**: timeout, connection reset, TLS issues.
- **Protocol errors**: malformed response, missing required fields.
- **Command errors**: invalid args, unauthorized, denied, not implemented.

### User-facing Behavior

- Always provide concise human-readable message.
- Include stable machine code in debug logs/output when available.
- Suggest next action for recoverable failures (retry, upgrade remote service, check permissions).

## Security and Policy Considerations

- Risky commands (`/stop`, `/rollback`, `/yolo`) must continue to obey remote-side policy and approval controls.
- CLI in remote mode acts as transport + UX layer, not policy authority.
- Authorization model should mirror existing remote chat mode token handling.

### Command Policy Categories

- **Allowed by default**: informational/session-safe commands (e.g., `/help`, `/status`, `/usage`).
- **Requires approval**: high-impact operational commands (e.g., `/stop`, `/rollback`) when remote policy requires confirmation.
- **Denied**: command not allowed for current caller or deployment policy.

Standardized error codes for policy outcomes:

- `unauthorized`: missing/invalid credentials
- `forbidden`: authenticated but not permitted
- `approval_required`: approval workflow needed before execution

CLI rendering rules:

- `unauthorized`: prompt to check remote key/token.
- `forbidden`: show policy-denied message without retry loop.
- `approval_required`: present actionable approval instructions that map to remote workflow.

## Testing Strategy

### Unit Tests

- `agent/remote_client.py`:
  - `run_command` success path
  - `run_command` HTTP 404 behavior
  - network timeout/error path
  - malformed JSON path
  - session header propagation/update path

### CLI Tests

- In remote mode, P0 commands call remote client command API and do not invoke local handlers.
- Unsupported or 404 responses produce explicit error messages.
- Non-remote mode behavior unchanged.

### API/Gateway Tests

- `/v1/commands` route validates payload.
- Canonical name + alias resolution parity.
- Canonical-name enforcement test: non-canonical/alias `command_name` is rejected with `error.code="invalid_command_name"`.
- `X-Hermes-Session-Id` roundtrip behavior.
- Structured error contract for `not_implemented` and invalid arguments.
- HTTP 403 split-path tests:
  - with `remote_command_api_unavailable` marker -> compatibility guidance path
  - without marker -> `forbidden` path

## Rollout Plan

1. Implement endpoint + client + CLI routing for P0 only, behind a feature flag.
2. Verify parity and reliability via tests and telemetry gates.
3. Expand to P1, then P2 incrementally (wave flags per command set).
4. Revisit deferred candidates after P1/P2 stabilization.

### Rollout Gates and Guardrails

- Command success rate meets target before next wave.
- Timeout/error budget remains within threshold.
- `version_mismatch`/state-sync error incidence remains below threshold.
- End-to-end gate: each promoted command wave passes "remote command then chat turn" continuity tests.
- Kill switch available to disable remote command dispatch and return to current remote-mode behavior.

## Success Criteria

- P0 commands in remote mode execute remotely with no local shadow behavior.
- Session continuity is preserved across command and chat calls.
- Failure modes are explicit, structured, and actionable.
- Existing non-remote command behavior remains backward compatible.

## Risks and Mitigations

- **Risk**: command handler drift between gateway and remote API.
  - **Mitigation**: shared canonical dispatch path and tests.
- **Risk**: user confusion when remote command API is missing.
  - **Mitigation**: first-class 404 upgrade messaging.
- **Risk**: partial migration creates inconsistent UX.
  - **Mitigation**: explicit P0/P1/P2 matrix and deterministic handling for unsupported commands.
