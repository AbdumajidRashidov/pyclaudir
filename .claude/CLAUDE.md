# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Limits (enforced by CI)
- Files: ≤300 lines
- Functions: ≤40 lines, ≤4 params, complexity ≤10
- Nesting: ≤4 levels
- If a limit blocks the task, stop and ask.

## Documentation
- Update README.md and docs/documentation.md if needed. Keep documentation direct, concise, and short. 
- README.md should be human readable, don't use difficult termins/words.

## Style
- Type hints on every signature. `from __future__ import annotations`.
- Dataclass/pydantic for 3+ related values. No dict-passing.
- Pure functions; I/O at module edges.
- Early returns, no nested ifs.
- No `utils.py`/`helpers.py` dumping grounds. Group by domain.
- `logging`, never `print`. No bare `except`.

## Definition of done
Run before declaring complete: `ruff check`, `ruff format --check`, `mypy`, `pytest`, `lizard -C 10 -L 40 -a 4`.
Then list: files changed + line counts, any limit violations, new deps.
Fix violations in the same session.

## New code
Write signature + docstring first. If a function passes 40 lines or a file passes 300 while writing, stop and split. No speculative code.

## Refactor passes (do in order, one per session, tests green between each)
0. **Safety net**: run `lizard` + `tokei`, save top offenders. Write characterization tests for anything untested before touching it.
1. **Split files** >300 lines by responsibility. Pure relocation, no body changes.
2. **Shrink functions** >40 lines or complexity >10. Extract named helpers. Early returns.
3. **Rename + dead code**. Run `vulture`/`ruff F401,F841`. Delete commented code.
4. **Dedupe**. Only lift real duplication, not coincidental similarity.
5. **Tighten types**. `mypy --strict` clean. Dataclasses for grouped values.

Don't bundle passes. Don't fix things outside the current pass — note them for later.

## Commands

- Run the bot locally: `uv run python -m pyclaudir`
- Tail Claude's I/O: `uv run python -m pyclaudir.scripts.trace --follow` (add `--session <id>` to pin one)
- Run all tests: `uv run python -m pytest -q`
- Run a single test file: `uv run python -m pytest tests/test_engine_debouncer.py -q`
- Run by name substring: `uv run python -m pytest -k "name_substring" -q`
- Lint / format / typecheck (the gate from "Definition of done"): `uv run ruff check`, `uv run ruff format --check`, `uv run mypy`, `uv run lizard -C 10 -L 40 -a 4`
- Docker dev loop: `docker compose up -d --build && docker compose logs -f`
- Inspect SQLite state: `sqlite3 data/pyclaudir.db`
- Resume the bot's CC session interactively: `claude --resume $(cat data/session_id) --fork-session`

## Architecture

**Process model.** Telegram listener → Engine (debounce + bundle) → CcWorker (subprocess) → `claude` CLI ↔ local MCP server. The engine handles **one turn at a time** — a long task in chat A blocks chat B until done.

**Engine** (`pyclaudir/engine/engine.py`, class `Engine`). Buffers messages for `debounce_ms` (default 1000ms), formats them as XML, hands the batch to the worker. New messages arriving mid-turn are injected into the running turn via `Engine.inject()` rather than queued for a new turn. State containers: `TypingState`, `TurnState` (same module).

**Claude worker** (`pyclaudir/cc_worker/worker.py`, `pyclaudir/cc_worker/spec.py`). Spawns `claude` via `asyncio.create_subprocess_exec` with argv built by `build_argv(spec)`. Argv enforces a deny list (`DEFAULT_DISALLOWED_TOOLS` in `spec.py`) and an allow list (`mcp__pyclaudir`, `WebFetch`, `WebSearch`); `--dangerously-skip-permissions` is forbidden. Crash recovery: exponential backoff (2s→64s), respawn with same session id; `CrashLoop` raised after 10 crashes / 10 min. Liveness monitor kills+restarts the subprocess if no event in `liveness_timeout_seconds` (default 300s). Tool-error circuit breaker aborts the turn after 3 consecutive errors.

**Telegram dispatcher** (`pyclaudir/telegram_io/dispatcher.py`). Persists every inbound message to SQLite *before* the engine sees it. Owner-only commands (`/kill`, `/health`, `/access`, `/allow`, `/deny`, `/policy`, `/audit`) check `effective_user.id == PYCLAUDIR_OWNER_ID`.

**Tools + local MCP server** (`pyclaudir/mcp_server.py`, `pyclaudir/tools/base.py`). On boot, `discover_tool_classes()` walks `pyclaudir/tools/` with `pkgutil.iter_modules` and imports every concrete `BaseTool` subclass. Each tool defines `name`, `description`, `args_model: type[BaseModel]`, and `async run(args) -> ToolResult`. The MCP server wraps each into a flat-parameter FastMCP tool, boots uvicorn on a random localhost port, and writes a temp `--mcp-config` JSON for the CC subprocess. **To add a tool: drop a new file in `pyclaudir/tools/` — no registry edits.**

**`plugins.json` is the capability surface** (`pyclaudir/plugins.py`). Four blocks, parsed at boot, restart to apply: `tool_groups` (bash/code/subagents — all off by default; flip to true to pass `enable_*` flags into `build_argv`), `mcps[]` (external MCP servers, stdio/http/sse, with `${VAR}` env interpolation; an MCP whose required var is empty is silently skipped), `builtin_tools_disabled` (filtered at MCP registration so the model literally can't see them), `skills_disabled` (skill directory names hidden from discovery).

**Config** (`pyclaudir/config.py`). All env vars centralised on `Config`; `Config.from_env()` for prod, `Config.for_test(path)` for tests (used heavily by the test suite — no shared conftest). Key thresholds: `liveness_timeout_seconds`, `crash_*`, `tool_error_*`, `progress_notify_seconds`, `rate_limit_per_min` (20 DMs/min, owner exempt).

**Storage** (`pyclaudir/storage/`, `pyclaudir/db/`). `db/database.py` runs `migrations/NNN_*.sql` automatically on open. Tables: `schema_migrations`, `messages`, `tool_calls`, `reminders`. `storage/memory.py` writes user-owned markdown under `data/memories/` with path hardening, a 64 KiB per-file cap, and read-before-write enforcement. `storage/attachments.py` maps Telegram photo file_ids to local paths; `storage/render.py` caches HTML/LaTeX renders.

**Skills** (`pyclaudir/skills_store.py`, `skills/*/SKILL.md`). Read-only loader for the [Agent Skills spec](https://agentskills.io/specification). Validates frontmatter, name regex `[a-z0-9-]+`, 256 KiB cap. Surfaced to the agent via `pyclaudir/tools/skills.py`.

**Data dir layout** (`PYCLAUDIR_DATA_DIR`, default `./data`):
- `pyclaudir.db` — SQLite (messages, tool_calls, reminders)
- `session_id` — current CC session UUID (one line, used for resume across restarts)
- `memories/` — user markdown notes
- `attachments/` — inbound Telegram media
- `cc_logs/<session>.stream.jsonl` — raw CC wire log
- `renders/` — cached render outputs
- `access.json` — allowlist (hot-reloaded; also at repo root in older deployments)

**Persona vs. code separation.** `prompts/system.md` is shipped (generic pyclaudir behaviour, git-tracked). `prompts/project.md` is the operator overlay (gitignored, name/voice/house rules). Don't hardcode persona into `pyclaudir/`.

**Docs index** (jump points for deeper reading):
- `docs/documentation.md` — full technical manual
- `docs/tools.md` — tool-group + plugins.json schema
- `docs/deployment.md` — deployment walkthrough
- `docs/reference-architectures.md` — patterns this descends from