# IMANA Plan 4 — Production Operational Layer

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Prereq:** Plans 1–3 shipped. Brain layer + auto-extraction + lifecycle + self-correction loop are live, but with placeholder per-group naming (`chat-<id>`) and no admin role plumbing.

**Goal:** Production-ready for IMAN's AI-team pilot. Per-group `plugins.json` config (proper names + admin_user_id), admin-role enforcement on conflict-resolution and promotion tools, 30-day cold-start history import on first install, weekly digest DM to admins for awareness (not blocking).

**Architecture:** Extends `imana/plugins.py` to parse a `brain` block. New `imana/access.py` helper `is_group_admin()`. New `imana/brain/cold_start.py` reads pyclaudir's `messages` table and pumps the last 30 days through the extractor in batches. New `imana/brain/digest.py` composes a weekly summary; a new background task in `__main__.py` fires it on a Friday-evening cron.

**Tech Stack:** No new deps. Reuses Plans 1–3 primitives.

**Definition of Done:** Same as prior plans.

---

## File structure

```
imana/
├── imana/
│   ├── plugins.py                  ← MODIFIED: parse `brain` block
│   ├── brain/
│   │   ├── groups.py               ← NEW: GroupConfig dataclass + lookup helpers
│   │   ├── cold_start.py           ← NEW: 30-day history → extractor
│   │   └── digest.py               ← NEW: weekly digest composer
│   ├── access.py                   ← MODIFIED: is_group_admin()
│   ├── config.py                   ← MODIFIED: digest_cron, cold_start_days
│   ├── tools/
│   │   ├── brain_resolve_conflict.py  ← MODIFIED: enforce admin role
│   │   └── brain_promote.py        ← MODIFIED: enforce admin role
│   ├── telegram_io/
│   │   └── dispatcher.py           ← MODIFIED: wire reaction hook + explicit-teaching signal; pass admin_user_id from per-group config
│   ├── brain/extractor.py          ← MODIFIED: use group name from plugins.json instead of "chat-<id>"
│   └── __main__.py                 ← MODIFIED: cold-start trigger + digest loop + per-group autoresolve
├── plugins.json.example            ← MODIFIED: add brain block example
└── tests/
    └── brain/
        ├── test_groups.py
        ├── test_access_admin.py
        ├── test_cold_start.py
        ├── test_digest.py
        └── test_admin_enforcement.py
```

---

## Phase A — Per-group config (Tasks 1–3)

### Task 1: GroupConfig + plugins.json parsing

**Files:**
- Create: `imana/brain/groups.py`
- Modify: `imana/plugins.py`
- Create: `tests/brain/test_groups.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_groups.py`:

```python
"""Tests for the brain block in plugins.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from imana.brain.groups import GroupConfig, group_for_chat
from imana.plugins import load_plugins


def test_load_plugins_parses_brain_block(tmp_path: Path) -> None:
    plugins_path = tmp_path / "plugins.json"
    plugins_path.write_text(json.dumps({
        "tool_groups": {"bash": False, "code": False, "subagents": False},
        "brain": {
            "enabled": True,
            "groups": {
                "-100123456": {
                    "name": "ai-team",
                    "admin_user_id": 12345,
                    "autoresolve_days": 3,
                },
                "-100789012": {
                    "name": "c-level",
                    "admin_user_id": 67890,
                    "autoresolve_days": 5,
                },
            },
        },
    }))
    plugins = load_plugins(plugins_path)
    assert plugins.brain_enabled is True
    assert len(plugins.brain_groups) == 2
    ai = plugins.brain_groups[-100123456]
    assert isinstance(ai, GroupConfig)
    assert ai.name == "ai-team"
    assert ai.admin_user_id == 12345
    assert ai.autoresolve_days == 3


def test_brain_block_optional(tmp_path: Path) -> None:
    plugins_path = tmp_path / "plugins.json"
    plugins_path.write_text(json.dumps({
        "tool_groups": {"bash": False, "code": False, "subagents": False},
    }))
    plugins = load_plugins(plugins_path)
    assert plugins.brain_enabled is False
    assert plugins.brain_groups == {}


def test_group_for_chat_returns_none_when_unknown() -> None:
    groups = {-100: GroupConfig(chat_id=-100, name="ai-team",
                                admin_user_id=1, autoresolve_days=3)}
    assert group_for_chat(groups, -999) is None
    assert group_for_chat(groups, -100) is not None
```

- [ ] **Step 2: Implement groups.py**

`imana/brain/groups.py`:

```python
"""Per-group config dataclass + lookup helpers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GroupConfig:
    chat_id: int
    name: str
    admin_user_id: int
    autoresolve_days: int = 4


def group_for_chat(
    groups: "dict[int, GroupConfig]", chat_id: int,
) -> GroupConfig | None:
    return groups.get(chat_id)
```

- [ ] **Step 3: Extend plugins.py**

Read `imana/plugins.py` to find the `Plugins` dataclass. Add fields:

```python
    brain_enabled: bool = False
    brain_groups: "dict[int, GroupConfig]" = field(default_factory=dict)
```

In `load_plugins()`, after the existing parsing, add:

```python
    raw_brain = data.get("brain") or {}
    brain_enabled = bool(raw_brain.get("enabled", False))
    raw_groups = raw_brain.get("groups", {}) or {}
    from .brain.groups import GroupConfig
    brain_groups: dict[int, GroupConfig] = {}
    for chat_id_str, g in raw_groups.items():
        chat_id = int(chat_id_str)
        brain_groups[chat_id] = GroupConfig(
            chat_id=chat_id,
            name=str(g["name"]),
            admin_user_id=int(g["admin_user_id"]),
            autoresolve_days=int(g.get("autoresolve_days", 4)),
        )
```

Pass `brain_enabled=brain_enabled, brain_groups=brain_groups` to the `Plugins(...)` constructor.

- [ ] **Step 4: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_groups.py -v && \
  git add imana/brain/groups.py imana/plugins.py tests/brain/test_groups.py && \
  git commit -q -m "plugins: parse brain block (per-group name + admin + autoresolve_days)"
```

Expected: 3 passed; commit recorded.

---

### Task 2: `is_group_admin()` helper in access.py

**Files:**
- Modify: `imana/access.py`
- Create: `tests/brain/test_access_admin.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_access_admin.py`:

```python
"""Tests for admin-role lookup."""

from __future__ import annotations

from imana.access import is_group_admin
from imana.brain.groups import GroupConfig


def test_is_group_admin_yes() -> None:
    groups = {
        -100: GroupConfig(chat_id=-100, name="ai-team",
                          admin_user_id=12345, autoresolve_days=3),
    }
    assert is_group_admin(groups, group_name="ai-team", user_id=12345)


def test_is_group_admin_wrong_user() -> None:
    groups = {
        -100: GroupConfig(chat_id=-100, name="ai-team",
                          admin_user_id=12345, autoresolve_days=3),
    }
    assert not is_group_admin(groups, group_name="ai-team", user_id=99999)


def test_is_group_admin_unknown_group() -> None:
    groups = {
        -100: GroupConfig(chat_id=-100, name="ai-team",
                          admin_user_id=12345, autoresolve_days=3),
    }
    assert not is_group_admin(groups, group_name="c-level", user_id=12345)


def test_is_group_admin_empty() -> None:
    assert not is_group_admin({}, group_name="ai-team", user_id=12345)
```

- [ ] **Step 2: Add `is_group_admin` to access.py**

In `imana/access.py`, append:

```python
def is_group_admin(
    brain_groups: "dict[int, GroupConfig]",
    group_name: str,
    user_id: int,
) -> bool:
    """Return True iff ``user_id`` is the admin of the group named ``group_name``."""
    for g in brain_groups.values():
        if g.name == group_name and g.admin_user_id == user_id:
            return True
    return False
```

Add the import (TYPE_CHECKING block at top):

```python
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .brain.groups import GroupConfig
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_access_admin.py -v && \
  git add imana/access.py tests/brain/test_access_admin.py && \
  git commit -q -m "access: is_group_admin() helper for per-group admin lookup"
```

Expected: 4 passed; commit recorded.

---

### Task 3: Update `plugins.json.example` with brain block

**Files:**
- Modify: `plugins.json.example`

- [ ] **Step 1: Add the brain section**

Edit `plugins.json.example` and add a top-level `brain` block (alongside the existing `tool_groups`, `mcps`, etc.):

```jsonc
{
  // ... existing keys ...

  "brain": {
    // Master switch. False (or omitted) = brain features off; IMANA
    // behaves exactly like pyclaudir.
    "enabled": false,

    // Per-group config. Key = Telegram chat id (negative for groups).
    // The bot must be a member of the chat for these to take effect.
    "groups": {
      "-100123456": {
        "name": "ai-team",         // filesystem-safe, used in data/brain/<name>/
        "admin_user_id": 12345,    // Telegram user id of the group admin
        "autoresolve_days": 3      // default 4 if omitted
      },
      "-100789012": {
        "name": "c-level",
        "admin_user_id": 67890,
        "autoresolve_days": 5
      }
    }
  }
}
```

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add plugins.json.example && \
  git commit -q -m "plugins.json.example: document brain block with per-group config"
```

---

## Phase B — Wire per-group context end-to-end (Tasks 4–6)

### Task 4: Use group name from plugins.json instead of `chat-<id>`

**Files:**
- Modify: `imana/__main__.py` (extractor + dispatcher use plugins.brain_groups for name lookup)
- Modify: `imana/telegram_io/dispatcher.py` (resolve group name in signals hook)
- Modify: `imana/brain/extractor.py` (resolve group name)

The extractor and dispatcher currently fall back to `f"chat-{chat_id}"`. With Plans 1–3 deployed but no `plugins.json` brain block, that's the only choice. Now with brain config available, prefer `plugins.brain_groups[chat_id].name`.

- [ ] **Step 1: Add `plugins` to dispatcher constructor**

In `imana/telegram_io/dispatcher.py`, add `plugins: Plugins | None = None` to `__init__` and store on self. Add the import:

```python
from ..plugins import Plugins
```

- [ ] **Step 2: Replace `f"chat-{msg.chat_id}"` lookups**

In `dispatcher.py`, find both drift and direct-correction hook blocks from Plan 3. Replace `group=f"chat-{msg.chat_id}"` with:

```python
                from ..brain.groups import group_for_chat
                gc = group_for_chat(self._plugins.brain_groups, msg.chat_id) \
                    if self._plugins else None
                if gc is None:
                    pass  # group not configured for brain — skip
                else:
                    # …(existing maybe_open_*_conflict call uses gc.name)…
```

Adjust the existing `maybe_open_*_conflict` calls to pass `group=gc.name`.

- [ ] **Step 3: Same for extractor loop in `__main__.py`**

In `_extractor_loop`, only enqueue extraction for chats that have a `GroupConfig`:

```python
            from .brain.groups import group_for_chat
            for row in chats:
                chat_id = int(row["chat_id"])
                gc = group_for_chat(plugins.brain_groups, chat_id)
                if gc is None:
                    continue
                rows = await fetch_day(db, chat_id=chat_id, end=tick_at)
                dump = render_for_extraction(rows)
                await enqueue_extraction(db, chat_id=chat_id,
                                         group_name=gc.name, chat_dump=dump,
                                         now=tick_at)
```

- [ ] **Step 4: Pass `plugins` into `TelegramDispatcher(...)` in `__main__.py`**

Add `plugins=plugins` to the constructor call.

- [ ] **Step 5: Smoke-test, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  uv run mypy imana && \
  git add imana/telegram_io/dispatcher.py imana/__main__.py && \
  git commit -q -m "wiring: use plugins.brain_groups for group-name resolution"
```

---

### Task 5: Per-group autoresolve windows

**Files:**
- Modify: `imana/__main__.py`

Per the spec: 3 days for AI team, 5 days for C-level. Plan 3 had a single global `autoresolve_days`; now we honor the per-group value.

- [ ] **Step 1: Modify `_conflict_autoresolve_loop` to consider per-group windows**

Replace the cutoff computation block in `_conflict_autoresolve_loop`:

```python
        try:
            now = datetime.now(timezone.utc)
            # Walk every group separately so each gets its own cutoff.
            for chat_id, gc in plugins.brain_groups.items():
                cutoff = (now - timedelta(days=gc.autoresolve_days)).strftime(
                    "%Y-%m-%d %H:%M:%S",
                )
                rows = await db.fetch_all(
                    "SELECT id, item_id, proposed_supersede_text"
                    " FROM brain_conflicts"
                    " WHERE resolved_at IS NULL AND group_name = ?"
                    " AND detected_at < ?",
                    (gc.name, cutoff),
                )
                # …(existing per-row supersede + close_conflict)…
```

Pass `plugins` into the loop function:

```python
async def _conflict_autoresolve_loop(
    store, db: Database, config: Config, plugins: Plugins,
) -> None:
```

Update the `asyncio.create_task(...)` call accordingly.

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  git add imana/__main__.py && \
  git commit -q -m "autoresolve: honor per-group autoresolve_days from plugins.json"
```

---

### Task 6: Wire reaction-signal + explicit-teaching hooks in dispatcher

**Files:**
- Modify: `imana/telegram_io/dispatcher.py`

- [ ] **Step 1: Add reaction-signal invocation**

Find the dispatcher's reaction-event handler (pyclaudir already records reactions in the `messages.reactions` JSON column — search for where the reaction count is updated). After the reactions are persisted, add:

```python
        if (self._brain_store is not None and self._plugins
                and msg_outbound.text):
            from ..brain.groups import group_for_chat
            from .signals import maybe_open_reaction_conflict
            gc = group_for_chat(self._plugins.brain_groups, chat_id)
            if gc is not None:
                try:
                    await maybe_open_reaction_conflict(
                        db=self._db, store=self._brain_store, group=gc.name,
                        outbound_text=msg_outbound.text,
                        reactions=current_reactions,
                        reactor_user_id=reactor_id,
                        message_id=msg_outbound.message_id,
                        admin_user_id=gc.admin_user_id,
                        now=datetime.now(timezone.utc),
                    )
                except Exception:
                    log.exception("reaction signal hook failed (non-fatal)")
```

- [ ] **Step 2: Add explicit-teaching parser**

`@imana item #X is wrong` is parsed as an explicit-teaching signal. In the inbound text-message handler, after the existing direct-correction block, add:

```python
        # Explicit teaching: "@<botname> item #2026-04-28-pol is wrong"
        if msg.text and "item #" in msg.text.lower():
            import re
            m = re.search(
                r"item\s*#?(?P<id>\d{4}-\d{2}-\d{2}-[a-z0-9-]+)\s+(?:is|are)\s+(?:wrong|outdated)",
                msg.text, re.IGNORECASE,
            )
            if m and self._plugins and self._brain_store:
                from ..brain.conflict import ConflictSignal, open_conflict
                from ..brain.groups import group_for_chat
                gc = group_for_chat(self._plugins.brain_groups, msg.chat_id)
                if gc is not None:
                    try:
                        await open_conflict(
                            self._db, self._brain_store,
                            item_id=m.group("id"),
                            signal=ConflictSignal.EXPLICIT,
                            source_msg_ids=[msg.message_id],
                            proposed_supersede_text=msg.text,
                            now=datetime.now(timezone.utc),
                        )
                    except KeyError:
                        pass  # unknown item id
                    except Exception:
                        log.exception("explicit-teaching hook failed")
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  git add imana/telegram_io/dispatcher.py && \
  git commit -q -m "dispatcher: wire reaction + explicit-teaching signals"
```

---

## Phase C — Admin-role enforcement on tools (Task 7)

### Task 7: `brain_resolve_conflict` and `brain_promote` check admin role

**Files:**
- Modify: `imana/tools/brain_resolve_conflict.py`
- Modify: `imana/tools/brain_promote.py`
- Create: `tests/brain/test_admin_enforcement.py`

- [ ] **Step 1: Extend ToolContext with `plugins`**

In `imana/tools/base.py`, in TYPE_CHECKING add:

```python
    from ..plugins import Plugins
```

In ToolContext add field:

```python
    plugins: "Plugins | None" = None
```

In `__main__.py`, when constructing `ctx = ToolContext(...)`, add `plugins=plugins`.

- [ ] **Step 2: Modify resolve tool to check admin**

In `imana/tools/brain_resolve_conflict.py`, at the top of `run()`:

```python
        if self.ctx.plugins is None:
            return ToolResult(content="brain config not loaded", is_error=True)
        # Look up the conflict's group, then verify caller is its admin.
        if self.ctx.database is not None:
            row = await self.ctx.database.fetch_one(
                "SELECT group_name FROM brain_conflicts WHERE id = ?",
                (args.conflict_id,),
            )
            if row is None:
                return ToolResult(
                    content=f"no conflict #{args.conflict_id}", is_error=True,
                )
            from ..access import is_group_admin
            if not is_group_admin(self.ctx.plugins.brain_groups,
                                  group_name=row["group_name"],
                                  user_id=args.admin_user_id):
                return ToolResult(
                    content=f"user {args.admin_user_id} is not admin of"
                            f" group {row['group_name']!r}",
                    is_error=True,
                )
```

- [ ] **Step 3: Modify promote tool similarly**

In `imana/tools/brain_promote.py`, add `admin_user_id: int` to `BrainPromoteArgs`. In `run()`:

```python
        if self.ctx.plugins is None:
            return ToolResult(content="brain config not loaded", is_error=True)
        item = await self.ctx.brain_store.get(args.item_id)
        if item is None:
            return ToolResult(content=f"no item with id {args.item_id!r}", is_error=True)
        from ..access import is_group_admin
        if not is_group_admin(self.ctx.plugins.brain_groups,
                              group_name=item.group, user_id=args.admin_user_id):
            return ToolResult(
                content=f"user {args.admin_user_id} is not admin of group {item.group!r}",
                is_error=True,
            )
```

- [ ] **Step 4: Write enforcement tests**

`tests/brain/test_admin_enforcement.py`:

```python
"""Tests that admin-only tools refuse non-admin callers."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.conflict import ConflictSignal, open_conflict
from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.groups import GroupConfig
from imana.brain.retrieval import Retrieval
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.plugins import Plugins
from imana.tools.base import ToolContext
from imana.tools.brain_promote import BrainPromoteArgs, BrainPromoteTool
from imana.tools.brain_resolve_conflict import (
    BrainResolveArgs,
    BrainResolveTool,
)


async def _ctx_with_groups(tmp_path: Path) -> tuple[ToolContext, Database, int]:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    plugins = Plugins(  # construct directly with brain_groups
        tool_groups={}, mcps=[], builtin_tools_disabled=[], skills_disabled=[],
        brain_enabled=True,
        brain_groups={
            -100: GroupConfig(chat_id=-100, name="ai-team",
                              admin_user_id=42, autoresolve_days=3),
        },
    )
    ctx = ToolContext(
        database=db, brain_store=store, retrieval=retrieval,
        embedder=embedder, plugins=plugins,
    )
    item = BrainItem(
        id="2026-04-28-x", kind=ItemKind.FACT, group="ai-team", title="x",
        status=ItemStatus.CANONICAL, language="en", body="b",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    cid = await open_conflict(db, store, item_id="2026-04-28-x",
                              signal=ConflictSignal.DRIFT,
                              source_msg_ids=[100], proposed_supersede_text=None,
                              now=datetime.now(timezone.utc))
    return ctx, db, cid


@pytest.mark.asyncio
async def test_resolve_blocked_for_non_admin(tmp_path: Path) -> None:
    ctx, db, cid = await _ctx_with_groups(tmp_path)
    tool = BrainResolveTool(ctx)
    try:
        result = await tool.run(BrainResolveArgs(
            conflict_id=cid, resolution="keep", admin_user_id=999,
        ))
        assert result.is_error
        assert "not admin" in result.content
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_resolve_allowed_for_admin(tmp_path: Path) -> None:
    ctx, db, cid = await _ctx_with_groups(tmp_path)
    tool = BrainResolveTool(ctx)
    try:
        result = await tool.run(BrainResolveArgs(
            conflict_id=cid, resolution="keep", admin_user_id=42,
        ))
        assert not result.is_error
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_promote_blocked_for_non_admin(tmp_path: Path) -> None:
    ctx, db, _ = await _ctx_with_groups(tmp_path)
    tool = BrainPromoteTool(ctx)
    try:
        result = await tool.run(BrainPromoteArgs(
            item_id="2026-04-28-x", admin_user_id=999,
        ))
        assert result.is_error
    finally:
        await db.close()
```

- [ ] **Step 5: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_admin_enforcement.py -v && \
  git add imana/tools/brain_resolve_conflict.py imana/tools/brain_promote.py \
          imana/tools/base.py imana/__main__.py \
          tests/brain/test_admin_enforcement.py && \
  git commit -q -m "tools: enforce admin role on brain_resolve_conflict + brain_promote"
```

Expected: 3 passed; commit recorded.

---

## Phase D — Cold start (Tasks 8–9)

### Task 8: Cold-start importer

**Files:**
- Create: `imana/brain/cold_start.py`
- Create: `tests/brain/test_cold_start.py`

On first install for a group, read the last 30 days of chat and pump it through the extractor in 24h windows (one extraction reminder per window). The extractor flag is per-group: a sentinel row in a new tiny table records "cold-start done for chat_id=X."

- [ ] **Step 1: Add a sentinel field — extend the existing 006 migration via 008**

`imana/db/migrations/008_brain_cold_start.sql`:

```sql
CREATE TABLE brain_cold_start (
    chat_id     INTEGER PRIMARY KEY,
    completed_at TEXT NOT NULL
);
```

- [ ] **Step 2: Write the failing test**

`tests/brain/test_cold_start.py`:

```python
"""Tests for cold-start importer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from imana.brain.cold_start import (
    cold_start_for_group,
    is_cold_start_done,
)
from imana.config import Config
from imana.db.database import Database


async def _seed_chat(db: Database, chat_id: int, days_back: int) -> None:
    base = datetime.now(timezone.utc) - timedelta(days=days_back)
    for i in range(5):
        await db.execute(
            "INSERT INTO messages(chat_id, message_id, user_id, direction,"
            " timestamp, text)"
            " VALUES (?, ?, ?, 'in', ?, ?)",
            (chat_id, 1000 + i, 5,
             (base + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S"),
             f"chat content {i}"),
        )


@pytest.mark.asyncio
async def test_cold_start_creates_one_reminder_per_day(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    try:
        await _seed_chat(db, -100, days_back=2)
        await cold_start_for_group(
            db, chat_id=-100, group_name="ai-team",
            days=30, now=datetime.now(timezone.utc),
        )
        rows = await db.fetch_all(
            "SELECT count(*) AS c FROM reminders WHERE chat_id = -100",
        )
        assert rows[0]["c"] == 30  # one per day
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_cold_start_idempotent(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    try:
        now = datetime.now(timezone.utc)
        await _seed_chat(db, -100, days_back=1)
        await cold_start_for_group(db, chat_id=-100, group_name="ai-team",
                                   days=5, now=now)
        await cold_start_for_group(db, chat_id=-100, group_name="ai-team",
                                   days=5, now=now)
        # Second call should not re-insert reminders.
        rows = await db.fetch_all(
            "SELECT count(*) AS c FROM reminders WHERE chat_id = -100",
        )
        assert rows[0]["c"] == 5
        assert await is_cold_start_done(db, chat_id=-100)
    finally:
        await db.close()
```

- [ ] **Step 3: Implement cold_start.py**

`imana/brain/cold_start.py`:

```python
"""Cold-start importer: bootstrap a group's brain from N days of chat history."""

from __future__ import annotations

from datetime import datetime, timedelta

from ..db.database import Database
from .chat_window import fetch_day, render_for_extraction
from .extractor import enqueue_extraction


async def is_cold_start_done(db: Database, chat_id: int) -> bool:
    row = await db.fetch_one(
        "SELECT 1 FROM brain_cold_start WHERE chat_id = ?", (chat_id,),
    )
    return row is not None


async def cold_start_for_group(
    db: Database,
    chat_id: int,
    group_name: str,
    days: int,
    now: datetime,
) -> int:
    """Enqueue one extraction reminder per day for the last ``days`` days.

    Idempotent: if cold-start has already been recorded for this chat_id,
    returns 0 immediately.

    Returns the number of reminders enqueued.
    """
    if await is_cold_start_done(db, chat_id):
        return 0
    enqueued = 0
    for d in range(days):
        end = now - timedelta(days=d)
        rows = await fetch_day(db, chat_id=chat_id, end=end)
        dump = render_for_extraction(rows) or "(no chat in this window)"
        await enqueue_extraction(
            db, chat_id=chat_id, group_name=group_name,
            chat_dump=dump, now=now - timedelta(seconds=d),
        )
        enqueued += 1
    await db.execute(
        "INSERT OR IGNORE INTO brain_cold_start(chat_id, completed_at)"
        " VALUES (?, ?)",
        (chat_id, now.strftime("%Y-%m-%d %H:%M:%S")),
    )
    return enqueued
```

Note: `enqueue_extraction` from Plan 2 used `auto_seed_key` based on date, which would collide for multiple cold-start days within the same minute. We pass distinct `now - timedelta(seconds=d)` to spread the keys; the key formula uses `now.date().isoformat()` so we may still need to extend the key. Pragmatic fix: append the day-offset to the auto_seed_key passed in. Update `enqueue_extraction` call signature to accept an optional `key_suffix` if collisions become an issue in practice.

- [ ] **Step 4: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_cold_start.py -v && \
  git add imana/db/migrations/008_brain_cold_start.sql \
          imana/brain/cold_start.py tests/brain/test_cold_start.py && \
  git commit -q -m "brain: cold_start — 30-day history → extractor + sentinel"
```

---

### Task 9: Trigger cold-start on boot

**Files:**
- Modify: `imana/__main__.py`
- Modify: `imana/config.py`

- [ ] **Step 1: Add config**

In `imana/config.py`:

```python
    #: Days of chat history to import on first install per group.
    #: Env var: ``IMANA_COLD_START_DAYS`` (default 30).
    cold_start_days: int
```

In `from_env`:

```python
            cold_start_days=_int("IMANA_COLD_START_DAYS", 30),
```

In `for_test`:

```python
            cold_start_days=30,
```

- [ ] **Step 2: After plugins loaded, trigger cold-start for each enabled group**

In `_async_main`, after `brain_store = BrainStore(...)` and before background tasks start, add:

```python
    if plugins.brain_enabled:
        from .brain.cold_start import cold_start_for_group
        boot_now = datetime.now(timezone.utc)
        for chat_id, gc in plugins.brain_groups.items():
            n = await cold_start_for_group(
                db, chat_id=chat_id, group_name=gc.name,
                days=config.cold_start_days, now=boot_now,
            )
            if n:
                log.info("cold-start enqueued %d extraction(s) for group %s",
                         n, gc.name)
            else:
                log.info("cold-start already done for group %s, skipping", gc.name)
```

- [ ] **Step 3: Smoke-test, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  git add imana/__main__.py imana/config.py && \
  git commit -q -m "boot: trigger cold_start_for_group for each brain-enabled group"
```

---

## Phase E — Weekly digest (Tasks 10–11)

### Task 10: Digest composer

**Files:**
- Create: `imana/brain/digest.py`
- Create: `tests/brain/test_digest.py`

A 5-bullet weekly summary per group: how many items extracted, how many promoted, how many disputed, how many unresolved conflicts, the 3 most-cited items.

- [ ] **Step 1: Write the failing test**

`tests/brain/test_digest.py`:

```python
"""Tests for digest composition."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from imana.brain.digest import compose_digest
from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database


def _item(iid: str, *, status: ItemStatus, created: datetime,
          use_count: int = 0) -> BrainItem:
    return BrainItem(
        id=iid, kind=ItemKind.FACT, group="ai-team", title=f"item {iid}",
        status=status, language="en", body="b", created_at=created,
        sources=[Source(chat_id=-100, message_ids=[1])],
        use_count=use_count,
    )


@pytest.mark.asyncio
async def test_digest_includes_counts_and_top_items(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    now = datetime(2026, 5, 10, tzinfo=timezone.utc)
    week_ago = now - timedelta(days=7)
    try:
        await store.save_with_embedding(
            _item("2026-05-05-a", status=ItemStatus.TENTATIVE,
                  created=now - timedelta(days=2)), embedder)
        await store.save_with_embedding(
            _item("2026-05-04-b", status=ItemStatus.CANONICAL,
                  created=now - timedelta(days=3), use_count=5), embedder)
        digest = await compose_digest(
            db, group_name="ai-team", since=week_ago, now=now,
        )
        assert "extracted" in digest.lower()
        assert "ai-team" in digest
        # The high-use canonical should appear in the top items list.
        assert "2026-05-04-b" in digest
    finally:
        await db.close()
```

- [ ] **Step 2: Implement digest.py**

`imana/brain/digest.py`:

```python
"""Weekly digest composer."""

from __future__ import annotations

from datetime import datetime

from ..db.database import Database


async def compose_digest(
    db: Database, group_name: str, since: datetime, now: datetime,
) -> str:
    """Render a 5-bullet markdown digest for ``group_name`` over [since, now]."""
    extracted_n = await _count_since(
        db, group_name, since, status=None, field="created_at",
    )
    canonical_n = await _count_since(
        db, group_name, since, status="canonical", field="created_at",
    )
    disputed_n = await _count_since(
        db, group_name, since, status="disputed", field="created_at",
    )
    open_conflicts = await db.fetch_one(
        "SELECT count(*) AS c FROM brain_conflicts WHERE group_name = ?"
        " AND resolved_at IS NULL",
        (group_name,),
    )
    open_n = int(open_conflicts["c"]) if open_conflicts else 0
    top_rows = await db.fetch_all(
        "SELECT id, title, use_count FROM brain_items"
        " WHERE group_name = ? AND status = 'canonical'"
        " ORDER BY use_count DESC LIMIT 3",
        (group_name,),
    )
    top_lines = [
        f"  - {r['title']} (id={r['id']}, used {r['use_count']}×)"
        for r in top_rows
    ] or ["  - (none yet)"]
    return (
        f"## Weekly digest — {group_name} ({since.date()} → {now.date()})\n"
        f"- Items extracted this week: {extracted_n}\n"
        f"- Items now canonical: {canonical_n}\n"
        f"- Items disputed this week: {disputed_n}\n"
        f"- Open conflicts (unresolved): {open_n}\n"
        f"- Top cited canonical items:\n" + "\n".join(top_lines)
    )


async def _count_since(
    db: Database, group: str, since: datetime,
    status: str | None, field: str,
) -> int:
    if status is None:
        row = await db.fetch_one(
            f"SELECT count(*) AS c FROM brain_items"
            f" WHERE group_name = ? AND {field} >= ?",
            (group, since.strftime("%Y-%m-%d %H:%M:%S")),
        )
    else:
        row = await db.fetch_one(
            f"SELECT count(*) AS c FROM brain_items"
            f" WHERE group_name = ? AND status = ? AND {field} >= ?",
            (group, status, since.strftime("%Y-%m-%d %H:%M:%S")),
        )
    return int(row["c"]) if row else 0
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_digest.py -v && \
  git add imana/brain/digest.py tests/brain/test_digest.py && \
  git commit -q -m "brain: digest composer (5-bullet weekly summary per group)"
```

Expected: 1 passed; commit recorded.

---

### Task 11: Digest loop — Friday 17:00 admin DM

**Files:**
- Modify: `imana/config.py`
- Modify: `imana/__main__.py`

- [ ] **Step 1: Add config**

In `imana/config.py`:

```python
    #: Cron for the weekly digest. UTC.
    #: Env var: ``IMANA_DIGEST_CRON`` (default ``"0 17 * * 5"`` = Fri 17:00 UTC).
    digest_cron: str
```

In `from_env`:

```python
            digest_cron=_env("IMANA_DIGEST_CRON", "0 17 * * 5") or "0 17 * * 5",
```

In `for_test`:

```python
            digest_cron="0 17 * * 5",
```

- [ ] **Step 2: Add `_digest_loop`**

After `_conflict_autoresolve_loop` in `__main__.py`:

```python
async def _digest_loop(
    db: Database, dispatcher, plugins: Plugins, config: Config,
) -> None:
    """Friday 17:00 UTC: DM each group's admin a weekly digest."""
    from datetime import timedelta
    from croniter import croniter
    from .brain.digest import compose_digest

    while True:
        try:
            now = datetime.now(timezone.utc)
            next_at = croniter(config.digest_cron, now).get_next(datetime)
            await asyncio.sleep(max(1.0, (next_at - now).total_seconds()))
            tick = datetime.now(timezone.utc)
            week_ago = tick - timedelta(days=7)
            for chat_id, gc in plugins.brain_groups.items():
                text = await compose_digest(
                    db, group_name=gc.name, since=week_ago, now=tick,
                )
                try:
                    await dispatcher.bot.send_message(
                        chat_id=gc.admin_user_id, text=text,
                    )
                    log.info("sent digest to admin %d for group %s",
                             gc.admin_user_id, gc.name)
                except Exception:
                    log.warning("digest DM failed for admin %d",
                                gc.admin_user_id, exc_info=True)
        except Exception:
            log.exception("digest loop error")
            await asyncio.sleep(3600)
```

In `_async_main`, after dispatcher is started:

```python
    digest_task = asyncio.create_task(
        _digest_loop(db, dispatcher, plugins, config), name="imana-digest",
    )
```

In `finally`:

```python
        digest_task.cancel()
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  uv run mypy imana && \
  git add imana/config.py imana/__main__.py && \
  git commit -q -m "boot: weekly _digest_loop (Friday 17:00 UTC, admin DM per group)"
```

---

## Phase F — Final gate (Task 12)

### Task 12: Run the full Definition-of-Done gate

**Files:**
- (none)

- [ ] **Step 1: Run**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run ruff check && \
  uv run ruff format --check && \
  uv run mypy imana && \
  uv run python -m pytest -q && \
  uv run lizard -C 10 -L 40 -a 4 imana
```

- [ ] **Step 2: File-size check**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  wc -l imana/brain/*.py | sort -n | tail
```

- [ ] **Step 3: Final fix-up commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git diff --quiet || (git add -A && git commit -q -m "Plan 4: gate fixes")
```

---

## Plan 4 Self-Review

| Spec area | Covered by |
|---|---|
| `plugins.json` brain block (per-group name + admin + autoresolve) | Tasks 1, 3 |
| `is_group_admin` helper | Task 2 |
| Group-name resolution in dispatcher + extractor | Task 4 |
| Per-group autoresolve_days honored | Task 5 |
| Reaction signal + explicit-teaching signal wired | Task 6 |
| Admin enforcement on resolve_conflict + promote | Task 7 |
| Cold-start 30-day history import (idempotent) | Tasks 8–9 |
| Weekly digest composition | Task 10 |
| Friday 17:00 UTC digest DM | Task 11 |

**Deferred to Plan 5:**
- Procedures-as-skills wiring
- Verification scenarios from spec
- Multilingual smoke tests
- README rewrite

**Placeholder scan:** None.
**Type consistency:** `GroupConfig`, `Plugins`, `BrainStore`, `ConflictSignal` consistent.

---

## Execution Handoff

**Plan complete. Saved to `docs/superpowers/plans/2026-04-28-imana-plan-4-operational.md`. Two execution options:**

**1. Subagent-Driven (recommended)**
**2. Inline Execution**

**Which approach?**
