# IMANA Plan 2 — Auto-extraction + Lifecycle

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Prereq:** Plan 1 (`docs/superpowers/plans/2026-04-28-imana-plan-1-foundation.md`) shipped. The brain layer (markdown + SQLite + sqlite-vec + retrieval + `brain_teach` + `brain_query`) is in place and the IMANA fork is live.

**Goal:** IMANA learns from chat without anyone typing `@imana remember…`. Nightly extractor reads each watched group's day-of-chat, extracts atomic candidate items into the brain as `tentative`. A separate lifecycle loop promotes items to `canonical` after they're cited in answers without correction, and demotes never-used items to `dormant`.

**Architecture:** Two new background tasks added to `imana/__main__.py` mirroring the existing `_reminder_loop` pattern. The extractor invokes Claude (the same `CcWorker` subprocess) with an extraction prompt + serialized chat, and Claude calls a new MCP tool `brain_extract_candidates` to write each found item. A new `brain_promote` MCP tool also exists for the rare case an admin wants to fast-track a tentative item. The lifecycle loop is pure SQLite — no LLM calls, just bookkeeping.

**Tech Stack:** Same as Plan 1. No new dependencies.

**Definition of Done:** `ruff check`, `ruff format --check`, `mypy`, `pytest`, `lizard -C 10 -L 40 -a 4` clean. Files ≤300 lines, functions ≤40 lines, complexity ≤10, params ≤4.

---

## File structure

All paths relative to `/Users/abdumajidrashidov/Desktop/Other Projects/imana/` (the fork from Plan 1).

```
imana/
├── imana/
│   ├── brain/
│   │   ├── extractor.py            ← NEW: nightly extraction orchestration
│   │   ├── lifecycle.py            ← NEW: promote/demote rules + background runner
│   │   ├── chat_window.py          ← NEW: pull a group's day-of-messages from SQLite
│   │   └── store.py                ← MODIFIED: count_uses_since() helper for promotion
│   ├── tools/
│   │   ├── brain_extract_candidates.py  ← NEW: MCP tool Claude calls during extraction
│   │   └── brain_promote.py        ← NEW: admin-driven manual promotion
│   ├── config.py                   ← MODIFIED: extractor_cron, lifecycle_poll_seconds, promotion_uses, promotion_age_days, dormancy_days
│   └── __main__.py                 ← MODIFIED: wire _extractor_loop and _lifecycle_loop
├── prompts/
│   └── extraction.md               ← NEW: the extraction prompt Claude reads each run
└── tests/
    └── brain/
        ├── test_chat_window.py
        ├── test_extractor.py
        ├── test_lifecycle.py
        ├── test_brain_extract_candidates_tool.py
        └── test_brain_promote_tool.py
```

---

## Phase A — Chat windowing (Tasks 1–2)

The extractor needs a clean way to pull "today's chat" for a group. Pyclaudir's `messages` table already has `(chat_id, timestamp, text, user_id, direction)`. We add one helper that returns the day's messages as a serialized string.

### Task 1: chat_window.fetch_day — pull a 24h slice for a group

**Files:**
- Create: `imana/brain/chat_window.py`
- Test: `tests/brain/test_chat_window.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_chat_window.py`:

```python
"""Tests for the chat_window helper."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from imana.brain.chat_window import fetch_day, render_for_extraction
from imana.config import Config
from imana.db.database import Database


async def _seed(tmp_path: Path) -> Database:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    base = datetime(2026, 4, 28, 9, 0, 0, tzinfo=timezone.utc)
    msgs = [
        (-100, 1, 5, "alice", "Alice", "in", base.strftime("%Y-%m-%d %H:%M:%S"),
         "we should switch to pgvector"),
        (-100, 2, 6, "bob",   "Bob",   "in", (base + timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M:%S"),
         "agreed, simpler ops"),
        (-200, 3, 7, "carol", "Carol", "in", base.strftime("%Y-%m-%d %H:%M:%S"),
         "should not appear (other chat)"),
        (-100, 4, 5, "alice", "Alice", "in", (base - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),
         "should not appear (too old)"),
    ]
    for m in msgs:
        await db.execute(
            "INSERT INTO messages(chat_id, message_id, user_id, username, first_name,"
            " direction, timestamp, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            m,
        )
    return db


@pytest.mark.asyncio
async def test_fetch_day_filters_by_chat_and_time(tmp_path: Path) -> None:
    db = await _seed(tmp_path)
    try:
        end = datetime(2026, 4, 29, 0, 0, 0, tzinfo=timezone.utc)
        rows = await fetch_day(db, chat_id=-100, end=end)
        ids = sorted(r["message_id"] for r in rows)
        assert ids == [1, 2]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_render_for_extraction_includes_author_and_text(tmp_path: Path) -> None:
    db = await _seed(tmp_path)
    try:
        end = datetime(2026, 4, 29, 0, 0, 0, tzinfo=timezone.utc)
        rows = await fetch_day(db, chat_id=-100, end=end)
        text = render_for_extraction(rows)
        assert "alice" in text
        assert "pgvector" in text
        assert "bob" in text
        assert "msg=1" in text  # rendered with message ids for citation
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_render_handles_empty(tmp_path: Path) -> None:
    assert render_for_extraction([]) == ""
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_chat_window.py -v
```

Expected: ImportError on `imana.brain.chat_window`.

- [ ] **Step 3: Implement chat_window.py**

`imana/brain/chat_window.py`:

```python
"""Pull a group's 24h chat slice and render it for the extractor prompt."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Sequence

import aiosqlite

from ..db.database import Database

WINDOW_HOURS = 24


async def fetch_day(
    db: Database, chat_id: int, end: datetime,
) -> list[aiosqlite.Row]:
    """Return inbound messages for ``chat_id`` in the 24h window ending at ``end``."""
    start = end - timedelta(hours=WINDOW_HOURS)
    return await db.fetch_all(
        "SELECT message_id, user_id, username, first_name, timestamp, text"
        " FROM messages"
        " WHERE chat_id = ? AND direction = 'in'"
        " AND timestamp >= ? AND timestamp < ?"
        " ORDER BY timestamp, message_id",
        (chat_id,
         start.strftime("%Y-%m-%d %H:%M:%S"),
         end.strftime("%Y-%m-%d %H:%M:%S")),
    )


def render_for_extraction(rows: Sequence[aiosqlite.Row]) -> str:
    """Compact, deterministic plain-text rendering — the extractor prompt eats this."""
    if not rows:
        return ""
    lines = []
    for r in rows:
        author = r["username"] or r["first_name"] or f"user{r['user_id']}"
        ts = r["timestamp"]
        msg_id = r["message_id"]
        text = (r["text"] or "").replace("\n", " ").strip()
        lines.append(f"[{ts}] msg={msg_id} {author}: {text}")
    return "\n".join(lines)
```

- [ ] **Step 4: Run, then commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_chat_window.py -v && \
  git add imana/brain/chat_window.py tests/brain/test_chat_window.py && \
  git commit -q -m "brain: chat_window — fetch + render day-of-chat for extraction"
```

Expected: 3 passed; commit recorded.

---

## Phase B — Extraction prompt + tool (Tasks 2–4)

### Task 2: Extraction prompt file

**Files:**
- Create: `prompts/extraction.md`

- [ ] **Step 1: Write the prompt**

`prompts/extraction.md`:

```markdown
# Knowledge extraction — IMANA

You are scanning the last 24 hours of a team's chat. Your job is to find
**atomic claims** that should be remembered: decisions made, procedures
followed, facts stated, and people-knowledge revealed.

## Rules

1. **Atomic**: one claim per item. "We use pgvector and have weekly retros"
   is two items, not one.
2. **Cite sources**: every item must carry the `message_ids` it came from.
3. **Prefer literal**: keep the team's own wording in the body when possible.
4. **Skip noise**: greetings, jokes, coordination ("on it", "deploying now"),
   and questions with no resolution are NOT items.
5. **Preserve language**: if the chat is in Russian, the body is in Russian.
   Set `language` to `"ru"`, `"uz"`, `"en"`, or `"mixed"`.
6. **Default status**: every extracted item is `status: tentative`. Do NOT
   propose canonical items here — promotion happens later by use.

## How to write items

For each candidate, call `brain_extract_candidates` with one or more entries.
The tool accepts a batch — prefer one call per logical group of items.

Item kinds:
- `decision`: a one-time choice with reasoning. *"We chose pgvector because…"*
- `procedure`: a how-to or repeatable workflow. *"To onboard a new engineer…"*
- `fact`: a stable piece of state. *"Our prod cluster is in eu-west-3."*
- `person`: knowledge about who does what. *"Aziz handles backend deploys."*

## Granularity heuristics

- A decision and its reasoning go in **one** item (body explains why).
- A procedure with multiple steps is **one** item (body lists the steps).
- A fact about person X and a different fact about person Y are **two** items.
- An "open question" that wasn't resolved → skip. Not an item until resolved.

## Output

You will not write text directly. Call `brain_extract_candidates` for each
batch you find. When done, call it once more with `done: true` and an
empty `items` list to signal completion. If no items at all, call it once
with `done: true` immediately.
```

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add prompts/extraction.md && \
  git commit -q -m "prompts: extraction prompt for the nightly knowledge harvester"
```

---

### Task 3: `brain_extract_candidates` MCP tool

**Files:**
- Create: `imana/tools/brain_extract_candidates.py`
- Test: `tests/brain/test_brain_extract_candidates_tool.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_extract_candidates_tool.py`:

```python
"""Tests for the brain_extract_candidates MCP tool."""

from __future__ import annotations

from pathlib import Path

import pytest

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.retrieval import Retrieval
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.tools.base import ToolContext
from imana.tools.brain_extract_candidates import (
    BrainExtractArgs,
    BrainExtractCandidatesTool,
    CandidateItem,
    CandidateSource,
)


async def _ctx(tmp_path: Path) -> tuple[Database, ToolContext]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    return db, ToolContext(
        database=db, brain_store=store, retrieval=retrieval, embedder=embedder,
    )


@pytest.mark.asyncio
async def test_extract_writes_tentative_items(tmp_path: Path) -> None:
    db, ctx = await _ctx(tmp_path)
    tool = BrainExtractCandidatesTool(ctx)
    try:
        result = await tool.run(BrainExtractArgs(
            group="ai-team",
            items=[
                CandidateItem(
                    kind="decision", title="Use pgvector",
                    body="We chose pgvector over Pinecone (cheaper, simpler).",
                    language="en",
                    sources=[CandidateSource(chat_id=-100, message_ids=[1, 2])],
                ),
            ],
        ))
        assert not result.is_error
        rows = await db.fetch_all("SELECT id, status FROM brain_items")
        assert len(rows) == 1
        assert rows[0]["status"] == "tentative"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_extract_done_with_empty_items(tmp_path: Path) -> None:
    db, ctx = await _ctx(tmp_path)
    tool = BrainExtractCandidatesTool(ctx)
    try:
        result = await tool.run(BrainExtractArgs(
            group="ai-team", items=[], done=True,
        ))
        assert not result.is_error
        assert "extraction complete" in result.content.lower()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_extract_dedups_same_id(tmp_path: Path) -> None:
    db, ctx = await _ctx(tmp_path)
    tool = BrainExtractCandidatesTool(ctx)
    try:
        item = CandidateItem(
            kind="fact", title="Prod is in eu-west-3",
            body="Our prod cluster lives in eu-west-3.",
            language="en",
            sources=[CandidateSource(chat_id=-100, message_ids=[5])],
        )
        await tool.run(BrainExtractArgs(group="ai-team", items=[item]))
        await tool.run(BrainExtractArgs(group="ai-team", items=[item]))
        rows = await db.fetch_all("SELECT count(*) AS c FROM brain_items")
        assert rows[0]["c"] == 1  # idempotent on same id
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_extract_candidates_tool.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement the tool**

`imana/tools/brain_extract_candidates.py`:

```python
"""``brain_extract_candidates`` — Claude's hook for writing extracted items.

Called by the LLM during the nightly extraction run. Each invocation
writes zero or more tentative items. The ``done`` flag signals the
extractor that the LLM has finished; the boot-side extractor watches for
this to know when to stop.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import List, Literal

from pydantic import BaseModel, Field

from ..brain.paths import make_item_id
from ..brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from .base import BaseTool, ToolContext, ToolResult


class CandidateSource(BaseModel):
    chat_id: int
    message_ids: List[int] = Field(default_factory=list)


class CandidateItem(BaseModel):
    kind: Literal["decision", "procedure", "fact", "person"]
    title: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1)
    language: Literal["en", "ru", "uz", "mixed"] = "en"
    sources: List[CandidateSource] = Field(default_factory=list)
    participants: List[str] = Field(default_factory=list)


class BrainExtractArgs(BaseModel):
    group: str = Field(..., description="Group these items belong to.")
    items: List[CandidateItem] = Field(default_factory=list)
    done: bool = Field(default=False,
                       description="Set true on your final call to signal completion.")


class BrainExtractCandidatesTool(BaseTool):
    name = "brain_extract_candidates"
    description = (
        "Write a batch of candidate knowledge items extracted from chat. "
        "Items land as 'tentative' — they get promoted to canonical later "
        "via the chat-as-validator loop. Call once per logical batch and "
        "once more with done=true to signal you've finished extraction."
    )
    args_model = BrainExtractArgs

    async def run(self, args: BrainExtractArgs) -> ToolResult:
        if self.ctx.brain_store is None or self.ctx.embedder is None:
            return ToolResult(content="brain_store/embedder unavailable", is_error=True)
        written = 0
        skipped = 0
        for cand in args.items:
            try:
                item = self._build_item(args.group, cand)
            except ValueError:
                skipped += 1
                continue
            existing = await self.ctx.brain_store.get(item.id)
            if existing is not None:
                skipped += 1
                continue
            await self.ctx.brain_store.save_with_embedding(item, self.ctx.embedder)
            written += 1
        suffix = " (extraction complete)" if args.done else ""
        return ToolResult(
            content=f"wrote {written} tentative item(s), skipped {skipped}{suffix}",
        )

    @staticmethod
    def _build_item(group: str, cand: CandidateItem) -> BrainItem:
        return BrainItem(
            id=make_item_id(date.today(), cand.title),
            kind=ItemKind(cand.kind),
            group=group,
            title=cand.title,
            status=ItemStatus.TENTATIVE,
            language=cand.language,
            body=cand.body,
            created_at=datetime.now(timezone.utc),
            sources=[Source(chat_id=s.chat_id, message_ids=s.message_ids)
                     for s in cand.sources],
            participants=list(cand.participants),
        )
```

- [ ] **Step 4: Run, then commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_extract_candidates_tool.py -v && \
  git add imana/tools/brain_extract_candidates.py \
          tests/brain/test_brain_extract_candidates_tool.py && \
  git commit -q -m "tools: brain_extract_candidates — Claude writes tentative items"
```

Expected: 3 passed; commit recorded.

---

## Phase C — Extractor orchestration (Tasks 4–5)

### Task 4: Extractor module — wraps the per-group invocation

**Files:**
- Create: `imana/brain/extractor.py`
- Test: `tests/brain/test_extractor.py`

The extractor's job is to: (a) read a group's day-of-chat, (b) format an extraction request for IMANA via the engine, (c) wait for completion (signaled by the `done=true` call to `brain_extract_candidates`).

We do NOT block on Claude here — instead the extractor enqueues a *synthetic reminder* (same mechanism pyclaudir uses for its self-reflection skill) that contains the chat dump + reference to the extraction prompt. The engine processes it like any other turn. Completion is observed indirectly: on the next extractor cycle, items written in the prior turn are already in `brain_items`.

- [ ] **Step 1: Write the failing test**

`tests/brain/test_extractor.py`:

```python
"""Tests for the extractor's enqueue-a-reminder behavior."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.extractor import enqueue_extraction
from imana.config import Config
from imana.db.database import Database


@pytest.mark.asyncio
async def test_enqueue_inserts_a_reminder_with_skill_envelope(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    try:
        await enqueue_extraction(
            db,
            chat_id=-100,
            group_name="ai-team",
            chat_dump="[2026-04-28 09:00:00] msg=1 alice: pgvector",
            now=datetime(2026, 4, 28, 2, 0, 0, tzinfo=timezone.utc),
        )
        rows = await db.fetch_all(
            "SELECT chat_id, text FROM reminders WHERE chat_id = ?", (-100,),
        )
        assert len(rows) == 1
        assert "<extract" in rows[0]["text"]
        assert "ai-team" in rows[0]["text"]
        assert "pgvector" in rows[0]["text"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_enqueue_skips_when_dump_is_empty(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    try:
        await enqueue_extraction(
            db, chat_id=-100, group_name="ai-team", chat_dump="",
            now=datetime(2026, 4, 28, tzinfo=timezone.utc),
        )
        rows = await db.fetch_all("SELECT count(*) AS c FROM reminders")
        assert rows[0]["c"] == 0
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_extractor.py -v
```

Expected: ImportError on `imana.brain.extractor`.

- [ ] **Step 3: Implement extractor.py**

`imana/brain/extractor.py`:

```python
"""Nightly extractor: enqueues a synthetic message asking IMANA to extract
candidate items from a group's day-of-chat.

Uses the existing reminder loop's injection path — the extractor doesn't
talk to the engine directly. Each extraction is a one-shot reminder with
trigger_at = now (so the reminder loop fires it on its next 60s tick).
"""

from __future__ import annotations

from datetime import datetime

from ..db.database import Database
from ..db.reminders import insert_auto_seeded_reminder

EXTRACTION_KEY_PREFIX = "extract-"


async def enqueue_extraction(
    db: Database,
    chat_id: int,
    group_name: str,
    chat_dump: str,
    now: datetime,
) -> None:
    """Drop a reminder that asks IMANA to extract candidates for one group."""
    if not chat_dump.strip():
        return
    envelope = (
        f'<extract group="{group_name}" chat_id="{chat_id}">\n'
        f'Read the extraction prompt at prompts/extraction.md, then '
        f'extract atomic candidate items from the chat below. Call '
        f'brain_extract_candidates with batches and finish with done=true.\n\n'
        f'<chat>\n{chat_dump}\n</chat>\n'
        f'</extract>'
    )
    await insert_auto_seeded_reminder(
        db,
        auto_seed_key=f"{EXTRACTION_KEY_PREFIX}{group_name}-{now.date().isoformat()}",
        chat_id=chat_id,
        user_id=-1,  # synthetic pseudo-user
        text=envelope,
        trigger_at=now.strftime("%Y-%m-%d %H:%M:%S"),
        cron_expr=None,  # one-shot
    )
```

- [ ] **Step 4: Run, then commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_extractor.py -v && \
  git add imana/brain/extractor.py tests/brain/test_extractor.py && \
  git commit -q -m "brain: extractor.enqueue_extraction (synthetic-reminder injection)"
```

Expected: 2 passed; commit recorded.

---

### Task 5: Boot wiring — `_extractor_loop` in `__main__.py`

**Files:**
- Modify: `imana/config.py` (add `extractor_cron`, default `"0 2 * * *"`)
- Modify: `imana/__main__.py` (add `_extractor_loop` task)

The loop wakes on cron, walks every group with brain enabled (Plan 1's wiring runs all groups under one config; Plan 4 will add `plugins.json` per-group config — until then we walk every chat that's appeared in `messages`), and calls `enqueue_extraction` for each.

- [ ] **Step 1: Add config field**

In `imana/config.py`, add the field:

```python
    #: Cron expression for the nightly extractor. UTC.
    #: Env var: ``IMANA_EXTRACTOR_CRON`` (default ``"0 2 * * *"``).
    extractor_cron: str
```

In `from_env`:

```python
            extractor_cron=_env("IMANA_EXTRACTOR_CRON", "0 2 * * *") or "0 2 * * *",
```

In `for_test`:

```python
            extractor_cron="0 2 * * *",
```

- [ ] **Step 2: Add the loop in `__main__.py`**

After the `_reminder_loop` definition in `imana/__main__.py`, add:

```python
async def _extractor_loop(db: Database, config: Config) -> None:
    """Cron-driven nightly extractor.

    Sleeps until the next cron tick, walks distinct chat_ids from the last
    24h of messages, and enqueues a one-shot extraction reminder for each.
    The reminder loop picks them up on its next 60s poll.
    """
    from croniter import croniter  # local import: optional dep guard

    from .brain.chat_window import fetch_day, render_for_extraction
    from .brain.extractor import enqueue_extraction

    while True:
        try:
            now = datetime.now(timezone.utc)
            next_at = croniter(config.extractor_cron, now).get_next(datetime)
            sleep_for = max(1.0, (next_at - now).total_seconds())
            log.info("extractor: next run at %s UTC (%.0fs)",
                     next_at.strftime("%Y-%m-%d %H:%M:%S"), sleep_for)
            await asyncio.sleep(sleep_for)
            tick_at = datetime.now(timezone.utc)
            chats = await db.fetch_all(
                "SELECT DISTINCT chat_id FROM messages"
                " WHERE direction = 'in' AND timestamp >= ?",
                ((tick_at - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S"),),
            )
            for row in chats:
                chat_id = int(row["chat_id"])
                rows = await fetch_day(db, chat_id=chat_id, end=tick_at)
                dump = render_for_extraction(rows)
                # Group name fallback: "chat-<id>". Plan 4 introduces
                # per-group `plugins.json` config with proper names.
                group_name = f"chat-{chat_id}"
                await enqueue_extraction(db, chat_id=chat_id,
                                         group_name=group_name, chat_dump=dump,
                                         now=tick_at)
        except Exception:
            log.exception("extractor loop error")
            await asyncio.sleep(60)
```

Add to the imports near the top of `__main__.py`:

```python
from datetime import timedelta
```

In `_async_main`, after the `reminder_task = asyncio.create_task(...)` line, add:

```python
    extractor_task = asyncio.create_task(
        _extractor_loop(db, config), name="imana-extractor",
    )
```

In the `finally` block, add (alongside `reminder_task.cancel()`):

```python
        extractor_task.cancel()
```

- [ ] **Step 3: Smoke-test boot still parses; suite still green**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -c "import imana.__main__; print('ok')" && \
  uv run python -m pytest -q && \
  uv run mypy imana
```

Expected: `ok`, tests green, mypy clean.

- [ ] **Step 4: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/config.py imana/__main__.py && \
  git commit -q -m "boot: nightly _extractor_loop (cron-driven, per-group)"
```

---

## Phase D — Lifecycle: promotion + dormancy (Tasks 6–9)

### Task 6: Store helper — `count_uses_since`

**Files:**
- Modify: `imana/brain/store.py`
- Modify: `tests/brain/test_store.py`

Promotion needs to know how many times an item has been "used" (cited in a bot answer) since it was created. Plan 1's `BrainStore.touch` bumps `use_count` and `last_used_at`. We need a helper that surfaces those.

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_store.py`:

```python
@pytest.mark.asyncio
async def test_count_uses_since(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item())
        when_a = datetime(2026, 5, 1, 12, 0, 0, tzinfo=timezone.utc)
        when_b = datetime(2026, 5, 1, 13, 0, 0, tzinfo=timezone.utc)
        await store.touch("2026-04-28-pgvector", when=when_a)
        await store.touch("2026-04-28-pgvector", when=when_b)
        # Plan-2 view of "uses since" = use_count, since touch is monotonic.
        n = await store.count_uses("2026-04-28-pgvector")
        assert n == 2
    finally:
        await db.close()
```

- [ ] **Step 2: Add `count_uses` to `BrainStore`**

Append to `imana/brain/store.py`:

```python
    async def count_uses(self, item_id: str) -> int:
        row = await self._db.fetch_one(
            "SELECT use_count FROM brain_items WHERE id = ?", (item_id,),
        )
        return int(row["use_count"]) if row is not None else 0
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: BrainStore.count_uses helper for promotion logic"
```

---

### Task 7: Lifecycle module — promote tentative → canonical

**Files:**
- Create: `imana/brain/lifecycle.py`
- Test: `tests/brain/test_lifecycle.py`

Rules:
- Tentative item with `use_count >= promotion_uses` AND `(now - created_at).days >= promotion_age_days` → promote to canonical.
- Tentative item with `use_count == 0` AND `(now - created_at).days >= dormancy_days` → demote to dormant.

Conflict handling (signals from Plan 3) is out of scope here; lifecycle does not change the status of items already in `disputed` / `superseded`.

- [ ] **Step 1: Write the failing test**

`tests/brain/test_lifecycle.py`:

```python
"""Tests for lifecycle promotion/dormancy rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.lifecycle import LifecycleConfig, run_lifecycle_pass
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database


def _item(iid: str, *, status: ItemStatus, created: datetime,
          use_count: int = 0) -> BrainItem:
    return BrainItem(
        id=iid, kind=ItemKind.FACT, group="ai-team", title=iid,
        status=status, language="en", body="b",
        created_at=created,
        sources=[Source(chat_id=-100, message_ids=[1])],
        use_count=use_count,
    )


async def _bootstrap(tmp_path: Path) -> tuple[BrainStore, Database]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    return store, db


@pytest.mark.asyncio
async def test_promotion_when_uses_and_age_met(tmp_path: Path) -> None:
    store, db = await _bootstrap(tmp_path)
    now = datetime(2026, 5, 10, tzinfo=timezone.utc)
    try:
        old_enough = now - timedelta(days=8)
        await store.save(_item("2026-05-01-x", status=ItemStatus.TENTATIVE,
                               created=old_enough, use_count=2))
        cfg = LifecycleConfig(promotion_uses=2, promotion_age_days=7,
                              dormancy_days=30)
        promoted, demoted = await run_lifecycle_pass(store, db, cfg=cfg, now=now)
        assert promoted == 1
        assert demoted == 0
        item = await store.get("2026-05-01-x")
        assert item is not None and item.status == ItemStatus.CANONICAL
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_no_promotion_below_use_threshold(tmp_path: Path) -> None:
    store, db = await _bootstrap(tmp_path)
    now = datetime(2026, 5, 10, tzinfo=timezone.utc)
    try:
        await store.save(_item("2026-05-01-x", status=ItemStatus.TENTATIVE,
                               created=now - timedelta(days=8), use_count=1))
        cfg = LifecycleConfig(promotion_uses=2, promotion_age_days=7,
                              dormancy_days=30)
        promoted, _ = await run_lifecycle_pass(store, db, cfg=cfg, now=now)
        assert promoted == 0
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_dormancy_for_unused_old_tentatives(tmp_path: Path) -> None:
    store, db = await _bootstrap(tmp_path)
    now = datetime(2026, 6, 10, tzinfo=timezone.utc)
    try:
        await store.save(_item("2026-05-01-stale", status=ItemStatus.TENTATIVE,
                               created=now - timedelta(days=31)))
        cfg = LifecycleConfig(promotion_uses=2, promotion_age_days=7,
                              dormancy_days=30)
        _, demoted = await run_lifecycle_pass(store, db, cfg=cfg, now=now)
        assert demoted == 1
        item = await store.get("2026-05-01-stale")
        assert item is not None and item.status == ItemStatus.DORMANT
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_lifecycle_ignores_non_tentative(tmp_path: Path) -> None:
    store, db = await _bootstrap(tmp_path)
    now = datetime(2026, 6, 10, tzinfo=timezone.utc)
    try:
        await store.save(_item("2026-04-01-cano", status=ItemStatus.CANONICAL,
                               created=now - timedelta(days=60)))
        await store.save(_item("2026-04-01-disp", status=ItemStatus.DISPUTED,
                               created=now - timedelta(days=60)))
        cfg = LifecycleConfig(promotion_uses=2, promotion_age_days=7,
                              dormancy_days=30)
        promoted, demoted = await run_lifecycle_pass(store, db, cfg=cfg, now=now)
        assert promoted == 0
        assert demoted == 0
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_lifecycle.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement lifecycle.py**

`imana/brain/lifecycle.py`:

```python
"""Lifecycle rules for brain items.

- TENTATIVE → CANONICAL when use_count ≥ N and age ≥ M days.
- TENTATIVE → DORMANT   when use_count == 0 and age ≥ K days.
- CANONICAL / DISPUTED / SUPERSEDED items are not touched here — those
  transitions are owned by Plan 3 (conflict resolution).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..db.database import Database
from .frontmatter import parse_item
from .schemas import BrainItem, ItemStatus
from .store import BrainStore


@dataclass(frozen=True)
class LifecycleConfig:
    promotion_uses: int = 2
    promotion_age_days: int = 7
    dormancy_days: int = 30


async def run_lifecycle_pass(
    store: BrainStore, db: Database, cfg: LifecycleConfig, now: datetime,
) -> tuple[int, int]:
    """Walk all tentative items, apply promotion + dormancy rules.

    Returns ``(promoted_count, demoted_count)``.
    """
    rows = await db.fetch_all(
        "SELECT file_path FROM brain_items WHERE status = 'tentative'",
    )
    promoted = 0
    demoted = 0
    for r in rows:
        path = Path(r["file_path"])
        if not path.exists():
            continue
        item = parse_item(path.read_text(encoding="utf-8"))
        decision = _decide(item, cfg=cfg, now=now)
        if decision is None:
            continue
        await store.save(item.model_copy(update={"status": decision}))
        if decision is ItemStatus.CANONICAL:
            promoted += 1
        elif decision is ItemStatus.DORMANT:
            demoted += 1
    return promoted, demoted


def _decide(
    item: BrainItem, cfg: LifecycleConfig, now: datetime,
) -> ItemStatus | None:
    """Return the new status if the item should change, else None."""
    age_days = (now - item.created_at).total_seconds() / 86_400.0
    if (item.use_count >= cfg.promotion_uses
            and age_days >= cfg.promotion_age_days):
        return ItemStatus.CANONICAL
    if item.use_count == 0 and age_days >= cfg.dormancy_days:
        return ItemStatus.DORMANT
    return None
```

- [ ] **Step 4: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_lifecycle.py -v && \
  git add imana/brain/lifecycle.py tests/brain/test_lifecycle.py && \
  git commit -q -m "brain: lifecycle — promote tentative→canonical, demote→dormant"
```

Expected: 4 passed; commit recorded.

---

### Task 8: Lifecycle config wiring + boot loop

**Files:**
- Modify: `imana/config.py` (add `lifecycle_*` fields)
- Modify: `imana/__main__.py` (add `_lifecycle_loop`)

- [ ] **Step 1: Extend Config**

Add to `imana/config.py`:

```python
    #: How often the lifecycle pass runs, in seconds.
    #: Env var: ``IMANA_LIFECYCLE_POLL_SECONDS`` (default 3600 = hourly).
    lifecycle_poll_seconds: float
    #: Tentative item promotes to canonical after this many uses + age days.
    #: Env vars: ``IMANA_PROMOTION_USES`` (default 2), ``IMANA_PROMOTION_AGE_DAYS`` (default 7).
    promotion_uses: int
    promotion_age_days: int
    #: Unused tentative item moves to dormant after this many days.
    #: Env var: ``IMANA_DORMANCY_DAYS`` (default 30).
    dormancy_days: int
```

In `from_env`:

```python
            lifecycle_poll_seconds=_float("IMANA_LIFECYCLE_POLL_SECONDS", 3600.0),
            promotion_uses=_int("IMANA_PROMOTION_USES", 2),
            promotion_age_days=_int("IMANA_PROMOTION_AGE_DAYS", 7),
            dormancy_days=_int("IMANA_DORMANCY_DAYS", 30),
```

In `for_test`:

```python
            lifecycle_poll_seconds=3600.0,
            promotion_uses=2,
            promotion_age_days=7,
            dormancy_days=30,
```

- [ ] **Step 2: Add `_lifecycle_loop` in `__main__.py`**

After `_extractor_loop`, add:

```python
async def _lifecycle_loop(
    store, db: Database, config: Config,
) -> None:
    """Periodically apply promotion + dormancy rules to tentative items."""
    from .brain.lifecycle import LifecycleConfig, run_lifecycle_pass

    cfg = LifecycleConfig(
        promotion_uses=config.promotion_uses,
        promotion_age_days=config.promotion_age_days,
        dormancy_days=config.dormancy_days,
    )
    while True:
        try:
            now = datetime.now(timezone.utc)
            promoted, demoted = await run_lifecycle_pass(store, db, cfg=cfg, now=now)
            if promoted or demoted:
                log.info("lifecycle: promoted=%d, demoted=%d", promoted, demoted)
        except Exception:
            log.exception("lifecycle loop error")
        await asyncio.sleep(config.lifecycle_poll_seconds)
```

In `_async_main`, after the `extractor_task = ...` line:

```python
    lifecycle_task = asyncio.create_task(
        _lifecycle_loop(brain_store, db, config), name="imana-lifecycle",
    )
```

In the `finally` block, add:

```python
        lifecycle_task.cancel()
```

- [ ] **Step 3: Smoke-test, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  uv run mypy imana && \
  git add imana/config.py imana/__main__.py && \
  git commit -q -m "boot: _lifecycle_loop (hourly promote + dormancy pass)"
```

---

### Task 9: `brain_promote` MCP tool — admin-driven manual promotion

**Files:**
- Create: `imana/tools/brain_promote.py`
- Test: `tests/brain/test_brain_promote_tool.py`

For the case where an admin wants to fast-track a tentative item to canonical without waiting for the use-and-age criteria.

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_promote_tool.py`:

```python
"""Tests for brain_promote tool."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.retrieval import Retrieval
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.tools.base import ToolContext
from imana.tools.brain_promote import BrainPromoteArgs, BrainPromoteTool


@pytest.mark.asyncio
async def test_promote_tentative_to_canonical(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval, embedder=embedder)
    tool = BrainPromoteTool(ctx)
    try:
        item = BrainItem(
            id="2026-04-28-x", kind=ItemKind.FACT, group="ai-team", title="x",
            status=ItemStatus.TENTATIVE, language="en", body="b",
            created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
            sources=[Source(chat_id=-100, message_ids=[1])],
        )
        await store.save(item)
        result = await tool.run(BrainPromoteArgs(item_id="2026-04-28-x"))
        assert not result.is_error
        loaded = await store.get("2026-04-28-x")
        assert loaded is not None and loaded.status == ItemStatus.CANONICAL
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_promote_unknown_id_errors(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval, embedder=embedder)
    tool = BrainPromoteTool(ctx)
    try:
        result = await tool.run(BrainPromoteArgs(item_id="2099-01-01-nope"))
        assert result.is_error
    finally:
        await db.close()
```

- [ ] **Step 2: Implement brain_promote.py**

`imana/tools/brain_promote.py`:

```python
"""``brain_promote`` — manually promote a tentative item to canonical."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..brain.schemas import ItemStatus
from .base import BaseTool, ToolContext, ToolResult


class BrainPromoteArgs(BaseModel):
    item_id: str = Field(..., description="Item id (YYYY-MM-DD-<slug>).")


class BrainPromoteTool(BaseTool):
    name = "brain_promote"
    description = (
        "Promote a tentative knowledge item directly to canonical. "
        "Use only when the team explicitly endorses an item; the "
        "automatic lifecycle handles the common case."
    )
    args_model = BrainPromoteArgs

    async def run(self, args: BrainPromoteArgs) -> ToolResult:
        if self.ctx.brain_store is None:
            return ToolResult(content="brain_store unavailable", is_error=True)
        item = await self.ctx.brain_store.get(args.item_id)
        if item is None:
            return ToolResult(content=f"no item with id {args.item_id!r}", is_error=True)
        if item.status is ItemStatus.CANONICAL:
            return ToolResult(content=f"{args.item_id} is already canonical")
        await self.ctx.brain_store.save(
            item.model_copy(update={"status": ItemStatus.CANONICAL}),
        )
        return ToolResult(content=f"promoted {args.item_id} → canonical")
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_promote_tool.py -v && \
  git add imana/tools/brain_promote.py tests/brain/test_brain_promote_tool.py && \
  git commit -q -m "tools: brain_promote — manual tentative→canonical"
```

Expected: 2 passed; commit recorded.

---

## Phase E — Persona update + final gate (Tasks 10–11)

### Task 10: Update `prompts/system.md` — describe the auto-extraction loop

**Files:**
- Modify: `prompts/system.md`

- [ ] **Step 1: Replace the "Plan 1: manual mode" section**

In `prompts/system.md`, find the line `## Company brain (Plan 1: manual mode)` and replace the entire section through end-of-file with:

```markdown
## Company brain

You have these tools for the brain:

- **`brain_query`** — retrieve top items matching a question. Use BEFORE
  answering "how do we…", "what did we decide…", "who handles…",
  "what's our policy on…". Pass the chat's group name. Cite items by
  title in your reply.
- **`brain_teach`** — manually create a canonical item when the team
  explicitly says "remember this", "save this", "the policy is…".
- **`brain_extract_candidates`** — used **only** during the nightly
  extraction turn (you'll know because you receive an `<extract>`
  envelope). For each atomic claim found in the day's chat, call this
  tool with batches; finish with `done=true`. See
  `prompts/extraction.md` for the full extraction rules.
- **`brain_promote`** — used rarely, when an admin endorses a tentative
  item before the use-and-age threshold would promote it automatically.

Lifecycle is automatic: tentative items become canonical after they're
cited in N answers without correction; unused tentatives become dormant
after 30 days. You don't manage these — just teach, query, and extract.

When in a group chat:
- Listen first. Defer to humans. Speak when you have something useful.
- Sensitive contexts (executive chats): lean further toward listening.
  Don't run shell commands or code unless explicitly asked.
- Always cite brain items by title so the team can verify.
```

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add prompts/system.md && \
  git commit -q -m "prompts: document auto-extraction + brain_promote in system.md"
```

---

### Task 11: Run the full Definition-of-Done gate

**Files:**
- (none)

- [ ] **Step 1: Run all five checks**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run ruff check && \
  uv run ruff format --check && \
  uv run mypy imana && \
  uv run python -m pytest -q && \
  uv run lizard -C 10 -L 40 -a 4 imana
```

Expected: all clean. Fix any failures in-session.

- [ ] **Step 2: File-size compliance**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  wc -l imana/brain/*.py imana/tools/brain_*.py | sort -n | tail
```

Expected: every file ≤300 lines.

- [ ] **Step 3: Final fix-up commit if needed**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git diff --quiet || (git add -A && git commit -q -m "Plan 2: gate fixes")
```

---

## Plan 2 Self-Review

**Spec coverage** (vs. design spec, sections "Architecture" → "Cold start"):

| Spec area | Covered by | Notes |
|---|---|---|
| Nightly extractor reads each group's day-of-chat | Task 5 (`_extractor_loop`) | Cron-driven, default 02:00 UTC |
| Granularity rule (one item = one atomic claim) | Task 2 (extraction.md) | Stated in prompt |
| Tentative items by default | Task 3 (`brain_extract_candidates`) | Status hard-coded |
| Provenance carried automatically | Task 3 | `sources` mandatory in candidate |
| Promotion: ≥2 uses + ≥7 days clean → canonical | Tasks 7–8 | `LifecycleConfig` defaults match spec |
| Demotion: 30 days unused → dormant | Tasks 7–8 | Same source |
| Manual promotion (rare admin override) | Task 9 (`brain_promote`) | Admin-role enforcement deferred to Plan 4 |
| Background loops in `__main__` mirror `_reminder_loop` | Tasks 5, 8 | Same pattern |

**Deferred to later plans:**
- Conflict-on-extraction (extracted item contradicts existing canonical) — Plan 3 drift detection
- Per-group `plugins.json` config (resolves true group names instead of `chat-<id>`) — Plan 4
- Admin-role enforcement for `brain_promote` — Plan 4
- Embedding cost monitoring + dedup against existing items — could land in Plan 5 polish

**Placeholder scan:** None. All tool code complete; cron format documented.

**Type consistency:** `BrainItem`, `ItemStatus`, `BrainStore`, `Embedder`, `LifecycleConfig` consistent with Plan 1.

---

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-04-28-imana-plan-2-extraction-lifecycle.md`. Two execution options:**

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints.

**Which approach?**
