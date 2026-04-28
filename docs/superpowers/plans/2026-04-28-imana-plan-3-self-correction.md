# IMANA Plan 3 — Self-correction Loop

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Prereq:** Plans 1 and 2 shipped. Brain layer + auto-extraction + lifecycle are live; tentative items get extracted nightly and promote/demote automatically.

**Goal:** Make IMANA's brain *self-correcting*. Detect when chat contradicts existing knowledge, route conflicts to a designated group admin, auto-resolve if the admin doesn't respond. The four signal sources from the spec — direct correction, reaction, drift detection, explicit teaching — all funnel into a single conflict pipeline.

**Architecture:** A new `imana/brain/conflict.py` module owns the conflict state machine. A new `brain_conflicts` SQLite table tracks open conflicts. Detection happens in two places: (a) post-message hooks in the dispatcher (signals 1, 2, 4 — direct reply, reaction, explicit teaching), and (b) a background drift detector loop that runs each new inbound message against canonical items. A new `brain_resolve_conflict` MCP tool lets admins resolve conflicts. An auto-resolve loop closes stale conflicts after the per-group window.

**Tech Stack:** No new dependencies. Reuses Plan 1 retrieval (drift uses same vec0 search) and Plan 2 lifecycle pattern (auto-resolve loop mirrors `_lifecycle_loop`).

**Definition of Done:** Same as Plans 1–2.

---

## File structure

```
imana/
├── imana/
│   ├── brain/
│   │   ├── conflict.py              ← NEW: state machine + signal handlers
│   │   ├── drift.py                 ← NEW: per-message drift detection
│   │   └── store.py                 ← MODIFIED: add disputed/superseded helpers
│   ├── tools/
│   │   ├── brain_resolve_conflict.py  ← NEW
│   │   └── brain_list_conflicts.py    ← NEW (admin convenience)
│   ├── telegram_io/
│   │   └── dispatcher.py            ← MODIFIED: hook reactions + post-bot-message replies into conflict module
│   ├── db/
│   │   └── migrations/
│   │       └── 007_brain_conflicts.sql  ← NEW
│   ├── access.py                    ← MODIFIED: add `is_group_admin(...)` (admin user-id config used Plan 4; until then returns False)
│   ├── config.py                    ← MODIFIED: drift_check_min_similarity, autoresolve_*_days
│   └── __main__.py                  ← MODIFIED: wire _conflict_autoresolve_loop, _drift_loop
└── tests/
    └── brain/
        ├── test_brain_conflicts_migration.py
        ├── test_conflict.py
        ├── test_drift.py
        ├── test_brain_resolve_conflict_tool.py
        ├── test_brain_list_conflicts_tool.py
        └── test_dispatcher_signals.py
```

---

## Phase A — Schema (Tasks 1)

### Task 1: `007_brain_conflicts.sql` migration

**Files:**
- Create: `imana/db/migrations/007_brain_conflicts.sql`
- Test: `tests/brain/test_brain_conflicts_migration.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_conflicts_migration.py`:

```python
"""Tests for the brain_conflicts table migration."""

from __future__ import annotations

from pathlib import Path

import pytest

from imana.config import Config
from imana.db.database import Database


@pytest.mark.asyncio
async def test_brain_conflicts_table(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    try:
        rows = await db.fetch_all("PRAGMA table_info(brain_conflicts)")
        cols = {r["name"] for r in rows}
        expected = {
            "id", "item_id", "signal", "detected_at", "resolved_at",
            "resolution", "admin_user_id", "source_msg_ids",
            "proposed_supersede_text", "group_name",
        }
        assert expected.issubset(cols), f"missing: {expected - cols}"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_brain_conflicts_index_on_open(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    try:
        rows = await db.fetch_all("PRAGMA index_list(brain_conflicts)")
        names = {r["name"] for r in rows}
        assert "idx_brain_conflicts_open" in names
    finally:
        await db.close()
```

- [ ] **Step 2: Write the migration**

`imana/db/migrations/007_brain_conflicts.sql`:

```sql
-- Conflict tracking. One row per open or resolved conflict on a brain item.
-- ``signal`` is the source of the dispute; ``resolution`` is null until
-- the admin (or the auto-resolve loop) acts.

CREATE TABLE brain_conflicts (
    id                       INTEGER PRIMARY KEY,
    item_id                  TEXT NOT NULL,
    group_name               TEXT NOT NULL,
    signal                   TEXT NOT NULL CHECK (signal IN
                              ('direct','reaction','drift','explicit')),
    detected_at              TEXT NOT NULL,
    resolved_at              TEXT,
    resolution               TEXT CHECK (resolution IS NULL OR resolution IN
                              ('keep','supersede','delete','auto-superseded')),
    admin_user_id            INTEGER,
    source_msg_ids           TEXT,                    -- JSON array
    proposed_supersede_text  TEXT,                    -- new body when proposing replacement
    FOREIGN KEY(item_id) REFERENCES brain_items(id)
);

-- "Open conflicts" lookup: WHERE resolved_at IS NULL.
CREATE INDEX idx_brain_conflicts_open
    ON brain_conflicts(group_name, detected_at)
    WHERE resolved_at IS NULL;

-- Reverse lookup by item, oldest-first (for de-dup checks).
CREATE INDEX idx_brain_conflicts_item ON brain_conflicts(item_id, detected_at);
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_conflicts_migration.py -v && \
  git add imana/db/migrations/007_brain_conflicts.sql \
          tests/brain/test_brain_conflicts_migration.py && \
  git commit -q -m "db: 007 — brain_conflicts table + open-conflicts index"
```

Expected: 2 passed; commit recorded.

---

## Phase B — Conflict module (Tasks 2–4)

### Task 2: BrainStore helpers — `mark_disputed`, `supersede`, `delete`

**Files:**
- Modify: `imana/brain/store.py`
- Modify: `tests/brain/test_store.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_store.py`:

```python
@pytest.mark.asyncio
async def test_mark_disputed(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item())
        await store.mark_disputed("2026-04-28-pgvector")
        item = await store.get("2026-04-28-pgvector")
        assert item is not None
        assert item.status == ItemStatus.DISPUTED
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_supersede_creates_new_and_marks_old(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item())
        new_id = await store.supersede(
            old_id="2026-04-28-pgvector",
            new_title="Use pgvector with HNSW index",
            new_body="Updated: now using HNSW.",
            language="en",
            sources=[Source(chat_id=-100, message_ids=[55])],
        )
        old = await store.get("2026-04-28-pgvector")
        new = await store.get(new_id)
        assert old is not None and old.status == ItemStatus.SUPERSEDED
        assert old.superseded_by == new_id
        assert new is not None and new.status == ItemStatus.CANONICAL
        assert new.supersedes == "2026-04-28-pgvector"
    finally:
        await db.close()
```

- [ ] **Step 2: Implement helpers**

Append to `imana/brain/store.py`:

```python
    async def mark_disputed(self, item_id: str) -> None:
        item = await self.get(item_id)
        if item is None:
            raise KeyError(item_id)
        await self.save(item.model_copy(update={"status": ItemStatus.DISPUTED}))

    async def supersede(
        self,
        old_id: str,
        new_title: str,
        new_body: str,
        language: str,
        sources: "list[Source]",
    ) -> str:
        """Create a canonical successor item, mark the old one superseded.

        Returns the new item's id.
        """
        from datetime import date, datetime, timezone
        from .paths import make_item_id
        old = await self.get(old_id)
        if old is None:
            raise KeyError(old_id)
        new_id = make_item_id(date.today(), new_title)
        new_item = BrainItem(
            id=new_id,
            kind=old.kind,
            group=old.group,
            title=new_title,
            status=ItemStatus.CANONICAL,
            language=language,
            body=new_body,
            created_at=datetime.now(timezone.utc),
            sources=list(sources),
            supersedes=old_id,
        )
        await self.save(new_item)
        await self.save(old.model_copy(
            update={"status": ItemStatus.SUPERSEDED, "superseded_by": new_id},
        ))
        return new_id

    async def delete_item(self, item_id: str) -> bool:
        """Hard-delete: remove markdown + DB row. Returns True if existed."""
        from pathlib import Path
        row = await self._db.fetch_one(
            "SELECT file_path FROM brain_items WHERE id = ?", (item_id,),
        )
        if row is None:
            return False
        path = Path(row["file_path"])
        if path.exists():
            path.unlink()
        await self._db.execute("DELETE FROM brain_items WHERE id = ?", (item_id,))
        return True
```

Add to imports at the top of `store.py`:

```python
from .schemas import BrainItem, ItemStatus, Source
```

(Replace the existing two-import line.)

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: store mark_disputed + supersede + delete_item helpers"
```

---

### Task 3: `conflict.py` — open + close conflicts in SQLite

**Files:**
- Create: `imana/brain/conflict.py`
- Test: `tests/brain/test_conflict.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_conflict.py`:

```python
"""Tests for conflict module — open + list + close."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.conflict import (
    ConflictRow,
    ConflictSignal,
    close_conflict,
    list_open_conflicts,
    open_conflict,
)
from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database


def _item(iid: str = "2026-04-28-x") -> BrainItem:
    return BrainItem(
        id=iid, kind=ItemKind.FACT, group="ai-team", title="x",
        status=ItemStatus.CANONICAL, language="en", body="b",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )


async def _bootstrap(tmp_path: Path) -> tuple[BrainStore, Database]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    store = BrainStore(db, cfg.brain_dir)
    await store.save(_item())
    return store, db


@pytest.mark.asyncio
async def test_open_conflict_inserts_and_marks_disputed(tmp_path: Path) -> None:
    store, db = await _bootstrap(tmp_path)
    try:
        cid = await open_conflict(
            db, store,
            item_id="2026-04-28-x",
            signal=ConflictSignal.DIRECT,
            source_msg_ids=[100, 101],
            proposed_supersede_text="alt body",
            now=datetime(2026, 5, 1, tzinfo=timezone.utc),
        )
        assert cid > 0
        item = await store.get("2026-04-28-x")
        assert item is not None and item.status == ItemStatus.DISPUTED
        rows = await db.fetch_all("SELECT * FROM brain_conflicts WHERE id = ?", (cid,))
        assert json.loads(rows[0]["source_msg_ids"]) == [100, 101]
        assert rows[0]["signal"] == "direct"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_list_open_conflicts_returns_unresolved(tmp_path: Path) -> None:
    store, db = await _bootstrap(tmp_path)
    try:
        await open_conflict(db, store, item_id="2026-04-28-x",
                            signal=ConflictSignal.REACTION,
                            source_msg_ids=[],
                            proposed_supersede_text=None,
                            now=datetime.now(timezone.utc))
        rows = await list_open_conflicts(db, group="ai-team")
        assert len(rows) == 1
        assert isinstance(rows[0], ConflictRow)
        assert rows[0].item_id == "2026-04-28-x"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_close_conflict_records_resolution(tmp_path: Path) -> None:
    store, db = await _bootstrap(tmp_path)
    try:
        cid = await open_conflict(db, store, item_id="2026-04-28-x",
                                  signal=ConflictSignal.DIRECT,
                                  source_msg_ids=[100],
                                  proposed_supersede_text="alt",
                                  now=datetime.now(timezone.utc))
        await close_conflict(
            db, conflict_id=cid, resolution="keep",
            admin_user_id=12345, now=datetime.now(timezone.utc),
        )
        rows = await db.fetch_all("SELECT * FROM brain_conflicts WHERE id = ?", (cid,))
        assert rows[0]["resolution"] == "keep"
        assert rows[0]["admin_user_id"] == 12345
        assert rows[0]["resolved_at"] is not None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_open_conflict_dedupes_within_24h(tmp_path: Path) -> None:
    """Don't spam admins with duplicate conflicts on the same item."""
    store, db = await _bootstrap(tmp_path)
    try:
        now = datetime(2026, 5, 1, tzinfo=timezone.utc)
        a = await open_conflict(db, store, item_id="2026-04-28-x",
                                signal=ConflictSignal.DIRECT,
                                source_msg_ids=[1], proposed_supersede_text=None, now=now)
        b = await open_conflict(db, store, item_id="2026-04-28-x",
                                signal=ConflictSignal.REACTION,
                                source_msg_ids=[2], proposed_supersede_text=None,
                                now=now)
        assert b == a  # returned existing open conflict id
        rows = await db.fetch_all(
            "SELECT count(*) AS c FROM brain_conflicts WHERE item_id = ?",
            ("2026-04-28-x",),
        )
        assert rows[0]["c"] == 1
    finally:
        await db.close()
```

- [ ] **Step 2: Implement conflict.py**

`imana/brain/conflict.py`:

```python
"""Conflict module: open, list, close.

A conflict is a single row in ``brain_conflicts``. Opening one also marks
the affected brain item as ``disputed``. Multiple signals on the same
item within 24 hours collapse into the first open conflict (no admin
spam). Closing applies the resolution and (for ``supersede``) creates a
new canonical item.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Sequence

from ..db.database import Database
from .store import BrainStore

DEDUPE_WINDOW_HOURS = 24


class ConflictSignal(StrEnum):
    DIRECT = "direct"
    REACTION = "reaction"
    DRIFT = "drift"
    EXPLICIT = "explicit"


@dataclass(frozen=True)
class ConflictRow:
    id: int
    item_id: str
    group_name: str
    signal: str
    detected_at: str
    proposed_supersede_text: str | None
    source_msg_ids: list[int]


async def open_conflict(
    db: Database,
    store: BrainStore,
    item_id: str,
    signal: ConflictSignal,
    source_msg_ids: Sequence[int],
    proposed_supersede_text: str | None,
    now: datetime,
) -> int:
    """Open a conflict row, mark item disputed. Returns the conflict id.

    De-dupes against any open conflict on the same item from the last 24h.
    """
    existing = await _find_open_within(db, item_id, now)
    if existing is not None:
        return existing
    item = await store.get(item_id)
    if item is None:
        raise KeyError(item_id)
    await store.mark_disputed(item_id)
    await db.execute(
        "INSERT INTO brain_conflicts(item_id, group_name, signal, detected_at,"
        " source_msg_ids, proposed_supersede_text)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (item_id, item.group, signal.value,
         now.strftime("%Y-%m-%d %H:%M:%S"),
         json.dumps(list(source_msg_ids)),
         proposed_supersede_text),
    )
    row = await db.fetch_one("SELECT last_insert_rowid() AS id")
    return int(row["id"])


async def _find_open_within(
    db: Database, item_id: str, now: datetime,
) -> int | None:
    cutoff = (now - timedelta(hours=DEDUPE_WINDOW_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
    row = await db.fetch_one(
        "SELECT id FROM brain_conflicts"
        " WHERE item_id = ? AND resolved_at IS NULL AND detected_at >= ?"
        " ORDER BY detected_at LIMIT 1",
        (item_id, cutoff),
    )
    return int(row["id"]) if row else None


async def list_open_conflicts(
    db: Database, group: str,
) -> list[ConflictRow]:
    rows = await db.fetch_all(
        "SELECT id, item_id, group_name, signal, detected_at,"
        " source_msg_ids, proposed_supersede_text"
        " FROM brain_conflicts"
        " WHERE group_name = ? AND resolved_at IS NULL"
        " ORDER BY detected_at",
        (group,),
    )
    return [
        ConflictRow(
            id=int(r["id"]),
            item_id=r["item_id"],
            group_name=r["group_name"],
            signal=r["signal"],
            detected_at=r["detected_at"],
            proposed_supersede_text=r["proposed_supersede_text"],
            source_msg_ids=json.loads(r["source_msg_ids"] or "[]"),
        )
        for r in rows
    ]


async def close_conflict(
    db: Database,
    conflict_id: int,
    resolution: str,
    admin_user_id: int | None,
    now: datetime,
) -> None:
    """Mark a conflict resolved. Caller is responsible for any item-side
    transitions (supersede / delete). This only writes the row."""
    if resolution not in ("keep", "supersede", "delete", "auto-superseded"):
        raise ValueError(f"invalid resolution: {resolution}")
    await db.execute(
        "UPDATE brain_conflicts SET resolution = ?, admin_user_id = ?,"
        " resolved_at = ? WHERE id = ?",
        (resolution, admin_user_id,
         now.strftime("%Y-%m-%d %H:%M:%S"),
         conflict_id),
    )
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_conflict.py -v && \
  git add imana/brain/conflict.py tests/brain/test_conflict.py && \
  git commit -q -m "brain: conflict module — open/list/close + 24h dedupe"
```

Expected: 4 passed; commit recorded.

---

### Task 4: Drift detector — per-message contradiction check

**Files:**
- Create: `imana/brain/drift.py`
- Test: `tests/brain/test_drift.py`

Approach: for each new inbound message that's *long enough* to be a candidate decision/policy (≥40 chars), do a single retrieval against canonical items in that group. If top hit's cosine ≥ `drift_check_min_similarity` (default 0.85), AND the message contains "replacement" language ("now", "no longer", "changed", "actually", "instead", "we're moving to" — heuristic regex), open a drift conflict.

This is intentionally cheap: one embedding call per qualifying message.

- [ ] **Step 1: Write the failing test**

`tests/brain/test_drift.py`:

```python
"""Tests for drift detection."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.drift import REPLACEMENT_TOKENS, detect_drift
from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.retrieval import Retrieval
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database


async def _bootstrap(tmp_path: Path) -> tuple[BrainStore, Retrieval, Database]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    item = BrainItem(
        id="2026-04-28-pol", kind=ItemKind.DECISION, group="ai-team",
        title="Refund policy", status=ItemStatus.CANONICAL, language="en",
        body="Refunds over $1000 require CFO approval.",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    return store, retrieval, db


@pytest.mark.asyncio
async def test_drift_detected_with_replacement_language(tmp_path: Path) -> None:
    store, retrieval, db = await _bootstrap(tmp_path)
    try:
        # Use a message that the deterministic-fake embedder will score
        # highly against the seeded item — using the same words helps.
        msg = "Refunds over $1000 require CFO approval — we're now moving to $5000."
        result = await detect_drift(
            retrieval=retrieval, message=msg, group="ai-team",
            min_similarity=0.0,  # threshold off, force a hit
        )
        assert result is not None
        assert result.item_id == "2026-04-28-pol"
        assert "5000" in result.replacement_hint
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_no_drift_without_replacement_language(tmp_path: Path) -> None:
    store, retrieval, db = await _bootstrap(tmp_path)
    try:
        msg = "Refunds over $1000 require CFO approval."
        result = await detect_drift(
            retrieval=retrieval, message=msg, group="ai-team",
            min_similarity=0.0,
        )
        assert result is None  # no replacement token → no drift
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_no_drift_for_short_messages(tmp_path: Path) -> None:
    store, retrieval, db = await _bootstrap(tmp_path)
    try:
        result = await detect_drift(
            retrieval=retrieval, message="ok now", group="ai-team",
            min_similarity=0.0,
        )
        assert result is None
    finally:
        await db.close()


def test_replacement_tokens_present() -> None:
    assert "now" in REPLACEMENT_TOKENS
    assert "instead" in REPLACEMENT_TOKENS
    assert "changed" in REPLACEMENT_TOKENS
```

- [ ] **Step 2: Implement drift.py**

`imana/brain/drift.py`:

```python
"""Drift detection: does this new message contradict canonical knowledge?

Heuristic: if a long-enough message has both (a) high similarity to a
canonical item AND (b) replacement language, surface it as a drift
candidate. Cheap: one embedding call per qualifying message.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .retrieval import Retrieval

MIN_MESSAGE_LEN = 40

REPLACEMENT_TOKENS = {
    # English
    "now", "instead", "changed", "no longer", "actually", "moving to",
    "from now on", "starting next", "we're switching",
    # Russian
    "теперь", "вместо", "изменили", "больше не", "переходим", "поменяли",
    # Uzbek
    "endi", "o'rniga", "o'zgardi", "ko'chamiz",
}

_TOKEN_RE = re.compile(
    "|".join(re.escape(t) for t in REPLACEMENT_TOKENS),
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class DriftHit:
    item_id: str
    cosine: float
    replacement_hint: str  # the new message verbatim


async def detect_drift(
    retrieval: Retrieval,
    message: str,
    group: str,
    min_similarity: float = 0.85,
) -> DriftHit | None:
    """Return a DriftHit if ``message`` contradicts a canonical item, else None."""
    if len(message) < MIN_MESSAGE_LEN:
        return None
    if not _TOKEN_RE.search(message):
        return None
    hits = await retrieval.search(query=message, group=group, k=1,
                                  min_cosine=min_similarity)
    if not hits:
        return None
    top = hits[0]
    if top.item.status.value != "canonical":
        return None
    return DriftHit(
        item_id=top.item.id,
        cosine=top.cosine,
        replacement_hint=message,
    )
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_drift.py -v && \
  git add imana/brain/drift.py tests/brain/test_drift.py && \
  git commit -q -m "brain: drift — per-message contradiction heuristic"
```

Expected: 4 passed; commit recorded.

---

## Phase C — Resolution tools (Tasks 5–6)

### Task 5: `brain_resolve_conflict` MCP tool

**Files:**
- Create: `imana/tools/brain_resolve_conflict.py`
- Test: `tests/brain/test_brain_resolve_conflict_tool.py`

The tool is admin-callable (Plan 4 will plumb the actual is-admin check; for now it accepts an `admin_user_id` arg and trusts the caller).

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_resolve_conflict_tool.py`:

```python
"""Tests for brain_resolve_conflict tool."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.conflict import ConflictSignal, open_conflict
from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.retrieval import Retrieval
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.tools.base import ToolContext
from imana.tools.brain_resolve_conflict import (
    BrainResolveArgs,
    BrainResolveTool,
)


async def _bootstrap(tmp_path: Path) -> tuple[ToolContext, Database, int]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    ctx = ToolContext(
        database=db, brain_store=store, retrieval=retrieval, embedder=embedder,
    )
    item = BrainItem(
        id="2026-04-28-x", kind=ItemKind.DECISION, group="ai-team", title="x",
        status=ItemStatus.CANONICAL, language="en", body="b",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    cid = await open_conflict(db, store, item_id="2026-04-28-x",
                              signal=ConflictSignal.DRIFT,
                              source_msg_ids=[100, 101],
                              proposed_supersede_text="updated body",
                              now=datetime(2026, 5, 1, tzinfo=timezone.utc))
    return ctx, db, cid


@pytest.mark.asyncio
async def test_resolve_keep_restores_canonical(tmp_path: Path) -> None:
    ctx, db, cid = await _bootstrap(tmp_path)
    tool = BrainResolveTool(ctx)
    try:
        result = await tool.run(BrainResolveArgs(
            conflict_id=cid, resolution="keep", admin_user_id=12345,
        ))
        assert not result.is_error
        item = await ctx.brain_store.get("2026-04-28-x")  # type: ignore[union-attr]
        assert item is not None and item.status == ItemStatus.CANONICAL
        rows = await db.fetch_all(
            "SELECT resolution FROM brain_conflicts WHERE id = ?", (cid,),
        )
        assert rows[0]["resolution"] == "keep"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_resolve_supersede_creates_new_item(tmp_path: Path) -> None:
    ctx, db, cid = await _bootstrap(tmp_path)
    tool = BrainResolveTool(ctx)
    try:
        result = await tool.run(BrainResolveArgs(
            conflict_id=cid, resolution="supersede", admin_user_id=12345,
            new_title="Updated x", new_body="updated body",
        ))
        assert not result.is_error
        rows = await db.fetch_all(
            "SELECT id, status, supersedes FROM brain_items"
            " ORDER BY created_at",
        )
        statuses = {r["id"]: r["status"] for r in rows}
        assert statuses["2026-04-28-x"] == "superseded"
        new_ids = [r["id"] for r in rows if r["supersedes"] == "2026-04-28-x"]
        assert len(new_ids) == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_resolve_delete_removes_item(tmp_path: Path) -> None:
    ctx, db, cid = await _bootstrap(tmp_path)
    tool = BrainResolveTool(ctx)
    try:
        result = await tool.run(BrainResolveArgs(
            conflict_id=cid, resolution="delete", admin_user_id=12345,
        ))
        assert not result.is_error
        rows = await db.fetch_all(
            "SELECT count(*) AS c FROM brain_items WHERE id = ?", ("2026-04-28-x",),
        )
        assert rows[0]["c"] == 0
    finally:
        await db.close()
```

- [ ] **Step 2: Implement the tool**

`imana/tools/brain_resolve_conflict.py`:

```python
"""``brain_resolve_conflict`` — admin endpoint for closing conflicts."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from ..brain.conflict import close_conflict
from ..brain.schemas import ItemStatus, Source
from .base import BaseTool, ToolContext, ToolResult


class BrainResolveArgs(BaseModel):
    conflict_id: int
    resolution: Literal["keep", "supersede", "delete"]
    admin_user_id: int = Field(..., description="Telegram user id of the admin.")
    # Required when resolution == "supersede":
    new_title: str | None = None
    new_body: str | None = None
    new_language: Literal["en", "ru", "uz", "mixed"] = "en"


class BrainResolveTool(BaseTool):
    name = "brain_resolve_conflict"
    description = (
        "Resolve an open brain conflict. resolution=keep restores the item"
        " to canonical; resolution=supersede creates a new canonical item"
        " linked to the old one (now superseded); resolution=delete hard-"
        "deletes the item. Admin-only."
    )
    args_model = BrainResolveArgs

    async def run(self, args: BrainResolveArgs) -> ToolResult:
        store = self.ctx.brain_store
        db = self.ctx.database
        if store is None or db is None:
            return ToolResult(content="brain unavailable", is_error=True)
        row = await db.fetch_one(
            "SELECT item_id, group_name FROM brain_conflicts WHERE id = ?"
            " AND resolved_at IS NULL",
            (args.conflict_id,),
        )
        if row is None:
            return ToolResult(content=f"no open conflict #{args.conflict_id}",
                              is_error=True)
        item_id = row["item_id"]
        now = datetime.now(timezone.utc)
        if args.resolution == "keep":
            item = await store.get(item_id)
            if item is None:
                return ToolResult(content=f"item {item_id} missing", is_error=True)
            await store.save(item.model_copy(update={"status": ItemStatus.CANONICAL}))
        elif args.resolution == "supersede":
            if not args.new_title or not args.new_body:
                return ToolResult(
                    content="supersede requires new_title + new_body",
                    is_error=True,
                )
            await store.supersede(
                old_id=item_id,
                new_title=args.new_title,
                new_body=args.new_body,
                language=args.new_language,
                sources=[Source(chat_id=0, message_ids=[])],
            )
        elif args.resolution == "delete":
            await store.delete_item(item_id)
        await close_conflict(
            db, conflict_id=args.conflict_id, resolution=args.resolution,
            admin_user_id=args.admin_user_id, now=now,
        )
        return ToolResult(
            content=f"conflict #{args.conflict_id} resolved as {args.resolution}",
        )
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_resolve_conflict_tool.py -v && \
  git add imana/tools/brain_resolve_conflict.py \
          tests/brain/test_brain_resolve_conflict_tool.py && \
  git commit -q -m "tools: brain_resolve_conflict (keep / supersede / delete)"
```

Expected: 3 passed; commit recorded.

---

### Task 6: `brain_list_conflicts` MCP tool

**Files:**
- Create: `imana/tools/brain_list_conflicts.py`
- Test: `tests/brain/test_brain_list_conflicts_tool.py`

Admin convenience: see what's open in a group.

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_list_conflicts_tool.py`:

```python
"""Tests for brain_list_conflicts."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.conflict import ConflictSignal, open_conflict
from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.retrieval import Retrieval
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.tools.base import ToolContext
from imana.tools.brain_list_conflicts import BrainListConflictsArgs, BrainListConflictsTool


@pytest.mark.asyncio
async def test_list_returns_open_conflicts(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval, embedder=embedder)
    try:
        item = BrainItem(
            id="2026-04-28-x", kind=ItemKind.FACT, group="ai-team", title="x",
            status=ItemStatus.CANONICAL, language="en", body="b",
            created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
            sources=[Source(chat_id=-100, message_ids=[1])],
        )
        await store.save(item)
        await open_conflict(db, store, item_id="2026-04-28-x",
                            signal=ConflictSignal.DRIFT,
                            source_msg_ids=[100], proposed_supersede_text="alt",
                            now=datetime(2026, 5, 1, tzinfo=timezone.utc))
        tool = BrainListConflictsTool(ctx)
        result = await tool.run(BrainListConflictsArgs(group="ai-team"))
        assert "2026-04-28-x" in result.content
        assert "drift" in result.content
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_list_says_none_when_empty(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval, embedder=embedder)
    try:
        tool = BrainListConflictsTool(ctx)
        result = await tool.run(BrainListConflictsArgs(group="ai-team"))
        assert "no open conflicts" in result.content.lower()
    finally:
        await db.close()
```

- [ ] **Step 2: Implement the tool**

`imana/tools/brain_list_conflicts.py`:

```python
"""``brain_list_conflicts`` — admin convenience listing of open conflicts."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..brain.conflict import list_open_conflicts
from .base import BaseTool, ToolContext, ToolResult


class BrainListConflictsArgs(BaseModel):
    group: str = Field(..., description="Group whose open conflicts to list.")


class BrainListConflictsTool(BaseTool):
    name = "brain_list_conflicts"
    description = "List all open (unresolved) brain conflicts in a group."
    args_model = BrainListConflictsArgs

    async def run(self, args: BrainListConflictsArgs) -> ToolResult:
        if self.ctx.database is None:
            return ToolResult(content="db unavailable", is_error=True)
        rows = await list_open_conflicts(self.ctx.database, group=args.group)
        if not rows:
            return ToolResult(content=f"no open conflicts in {args.group!r}")
        lines = [f"{len(rows)} open conflict(s) in {args.group!r}:"]
        for r in rows:
            preview = (r.proposed_supersede_text or "")[:140]
            lines.append(
                f"  #{r.id} item={r.item_id} signal={r.signal}"
                f" detected={r.detected_at}\n    msgs={r.source_msg_ids}"
                f"\n    proposal: {preview}"
            )
        return ToolResult(content="\n".join(lines))
```

- [ ] **Step 3: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_list_conflicts_tool.py -v && \
  git add imana/tools/brain_list_conflicts.py \
          tests/brain/test_brain_list_conflicts_tool.py && \
  git commit -q -m "tools: brain_list_conflicts (admin convenience)"
```

Expected: 2 passed; commit recorded.

---

## Phase D — Dispatcher signal hooks (Tasks 7–8)

### Task 7: Hook drift detection into the dispatcher

**Files:**
- Modify: `imana/telegram_io/dispatcher.py`
- Test: `tests/brain/test_dispatcher_signals.py`

Approach: after the dispatcher has persisted an inbound message and BEFORE handing it to the engine, run drift detection. If a drift hit fires, open a conflict.

Reactions and direct corrections (signals 1, 2) are also added here in subsequent tasks; this task does drift only because it's the most architecturally demanding.

- [ ] **Step 1: Read the dispatcher to find the inbound-message handler hook point**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  grep -n "def handle\|def _handle\|on_message\|insert_message" imana/telegram_io/dispatcher.py | head -20
```

(Note the function name where inbound text-bearing messages are persisted; the agent will modify it.)

- [ ] **Step 2: Write the failing test**

`tests/brain/test_dispatcher_signals.py`:

```python
"""End-to-end-ish test: an inbound message that contradicts a canonical
item opens a conflict via the drift signal."""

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
from imana.telegram_io.signals import maybe_open_drift_conflict


@pytest.mark.asyncio
async def test_inbound_drift_opens_conflict(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    item = BrainItem(
        id="2026-04-28-pol", kind=ItemKind.DECISION, group="ai-team",
        title="Refund policy", status=ItemStatus.CANONICAL, language="en",
        body="Refunds over $1000 require CFO approval.",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    try:
        cid = await maybe_open_drift_conflict(
            db=db, store=store, retrieval=retrieval,
            group="ai-team", chat_id=-100, message_id=999,
            text="Refunds over $1000 require CFO approval — we're now moving to $5000.",
            now=datetime(2026, 5, 1, tzinfo=timezone.utc),
            min_similarity=0.0,  # threshold off in test
        )
        assert cid is not None
        rows = await db.fetch_all(
            "SELECT signal FROM brain_conflicts WHERE id = ?", (cid,),
        )
        assert rows[0]["signal"] == "drift"
    finally:
        await db.close()
```

- [ ] **Step 3: Implement signals helper**

`imana/telegram_io/signals.py`:

```python
"""Inbound-message signal hooks the dispatcher fires before / after each
message is persisted. Each hook is independent and side-effect-only —
they shouldn't block message handling.
"""

from __future__ import annotations

from datetime import datetime

from ..brain.conflict import ConflictSignal, open_conflict
from ..brain.drift import detect_drift
from ..brain.retrieval import Retrieval
from ..brain.store import BrainStore
from ..db.database import Database


async def maybe_open_drift_conflict(
    db: Database,
    store: BrainStore,
    retrieval: Retrieval,
    group: str,
    chat_id: int,
    message_id: int,
    text: str,
    now: datetime,
    min_similarity: float = 0.85,
) -> int | None:
    """Run drift detection on ``text``. If a drift fires, open a conflict.

    Returns the opened conflict id, or None.
    """
    hit = await detect_drift(
        retrieval=retrieval, message=text, group=group,
        min_similarity=min_similarity,
    )
    if hit is None:
        return None
    return await open_conflict(
        db, store,
        item_id=hit.item_id,
        signal=ConflictSignal.DRIFT,
        source_msg_ids=[message_id],
        proposed_supersede_text=hit.replacement_hint,
        now=now,
    )
```

- [ ] **Step 4: Wire the hook into dispatcher**

In `imana/telegram_io/dispatcher.py`, after the existing call that inserts an inbound message into the `messages` table (look for `insert_message(...)`), add:

```python
        # Drift signal: if this message contradicts a canonical item, open a conflict.
        # Group resolution is deferred to Plan 4's plugins.json — for now, fall
        # back to "chat-<id>" as the group name. Skip if brain isn't wired.
        if (self._brain_store is not None and self._retrieval is not None
                and msg.text):
            from .signals import maybe_open_drift_conflict
            try:
                await maybe_open_drift_conflict(
                    db=self._db, store=self._brain_store, retrieval=self._retrieval,
                    group=f"chat-{msg.chat_id}",
                    chat_id=msg.chat_id, message_id=msg.message_id,
                    text=msg.text,
                    now=datetime.now(timezone.utc),
                    min_similarity=self._config.drift_check_min_similarity,
                )
            except Exception:
                log.exception("drift hook failed (non-fatal)")
```

Add fields `_brain_store`, `_retrieval`, `_config` to dispatcher's `__init__` (read existing constructor signature; add `brain_store: BrainStore | None = None`, `retrieval: Retrieval | None = None`, and store on self).

In `__main__.py`, when constructing `TelegramDispatcher(...)`, add the new kwargs:

```python
        brain_store=brain_store,
        retrieval=retrieval,
```

- [ ] **Step 5: Add `drift_check_min_similarity` to Config**

In `imana/config.py`:

```python
    #: Drift threshold: a new chat message has to be at least this similar to
    #: a canonical item before a drift conflict is opened.
    #: Env var: ``IMANA_DRIFT_MIN_SIMILARITY`` (default 0.85).
    drift_check_min_similarity: float
```

In `from_env`:

```python
            drift_check_min_similarity=_float("IMANA_DRIFT_MIN_SIMILARITY", 0.85),
```

In `for_test`:

```python
            drift_check_min_similarity=0.85,
```

- [ ] **Step 6: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_dispatcher_signals.py -v && \
  uv run python -m pytest -q && \
  git add imana/telegram_io/signals.py imana/telegram_io/dispatcher.py \
          imana/config.py imana/__main__.py \
          tests/brain/test_dispatcher_signals.py && \
  git commit -q -m "dispatcher: drift signal hook (per-message contradiction)"
```

Expected: tests green; commit recorded.

---

### Task 8: Direct-correction + reaction signals

**Files:**
- Modify: `imana/telegram_io/signals.py`
- Modify: `imana/telegram_io/dispatcher.py`
- Modify: `tests/brain/test_dispatcher_signals.py`

When an inbound message is a *reply to* one of IMANA's outbound messages and contains negation language, treat as a direct-correction signal. Reactions on outbound messages are separately surfaced by Telegram's reaction events; pyclaudir's dispatcher already records reactions in the `messages.reactions` column. We hook there.

Reaction signal: when a 👎 reaction lands on an outbound message that cited a brain item (we'll need to record the cited item id in a new column or look it up by message), open a conflict on that item.

For simplicity in v1 of this signal: the outbound message text is examined for `id=<id>` patterns from `brain_query`'s output. If a brain id is found, the reaction is mapped to that item.

- [ ] **Step 1: Add a helper to extract cited item ids from message text**

Append to `imana/telegram_io/signals.py`:

```python
import re

from ..brain.conflict import ConflictSignal, open_conflict
from ..brain.schemas import ItemStatus

_ITEM_ID_RE = re.compile(r"\bid=(\d{4}-\d{2}-\d{2}-[a-z0-9-]+)\b")
_NEGATION_TOKENS_EN = ("not right", "not correct", "wrong", "outdated",
                       "no longer", "actually,", "no, ", "incorrect")
_NEGATION_TOKENS_RU = ("неверно", "неправильно", "устарело",
                       "уже не", "нет, ", "не так")


def extract_cited_item_ids(message_text: str) -> list[str]:
    """Find brain item ids cited in a (presumably outbound) message."""
    return _ITEM_ID_RE.findall(message_text)


def looks_like_correction(reply_text: str) -> bool:
    low = reply_text.lower()
    if any(t in low for t in _NEGATION_TOKENS_EN):
        return True
    if any(t in low for t in _NEGATION_TOKENS_RU):
        return True
    return False


async def maybe_open_direct_conflict(
    db, store, group: str, original_outbound_text: str,
    reply_chat_id: int, reply_message_id: int, reply_text: str, now,
) -> int | None:
    """If an inbound reply to a bot message contains negation language and
    cites a brain item, open a direct-correction conflict on that item."""
    if not looks_like_correction(reply_text):
        return None
    cited = extract_cited_item_ids(original_outbound_text)
    if not cited:
        return None
    return await open_conflict(
        db, store,
        item_id=cited[0],
        signal=ConflictSignal.DIRECT,
        source_msg_ids=[reply_message_id],
        proposed_supersede_text=reply_text,
        now=now,
    )


async def maybe_open_reaction_conflict(
    db, store, group: str, outbound_text: str,
    reactions: list[str], reactor_user_id: int, message_id: int, now,
    admin_user_id: int | None = None,
) -> int | None:
    """If 👎-style reactions appear on an outbound message that cited an
    item, open a reaction-signal conflict. Admin reaction triggers immediately;
    otherwise requires ≥2 negative reactions (collected over time on the
    messages.reactions JSON column)."""
    negatives = sum(1 for r in reactions if r in {"👎", "❌", "💩"})
    if negatives == 0:
        return None
    is_admin_reaction = (admin_user_id is not None and reactor_user_id == admin_user_id)
    if not is_admin_reaction and negatives < 2:
        return None
    cited = extract_cited_item_ids(outbound_text)
    if not cited:
        return None
    return await open_conflict(
        db, store,
        item_id=cited[0],
        signal=ConflictSignal.REACTION,
        source_msg_ids=[message_id],
        proposed_supersede_text=None,
        now=now,
    )
```

- [ ] **Step 2: Add tests for the new helpers**

Append to `tests/brain/test_dispatcher_signals.py`:

```python
def test_extract_cited_item_ids() -> None:
    from imana.telegram_io.signals import extract_cited_item_ids
    text = "[1] Use pgvector — decision (canonical) id=2026-04-28-pgvector score=0.9"
    assert extract_cited_item_ids(text) == ["2026-04-28-pgvector"]


def test_looks_like_correction() -> None:
    from imana.telegram_io.signals import looks_like_correction
    assert looks_like_correction("no, that's not right anymore")
    assert looks_like_correction("неверно, у нас по-другому")
    assert not looks_like_correction("yes that's correct")


@pytest.mark.asyncio
async def test_direct_correction_opens_conflict(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    item = BrainItem(
        id="2026-04-28-pol", kind=ItemKind.DECISION, group="ai-team",
        title="Refund policy", status=ItemStatus.CANONICAL, language="en",
        body="…", created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save(item)
    try:
        from imana.telegram_io.signals import maybe_open_direct_conflict
        outbound = "Top brain items:\n[1] Refund policy id=2026-04-28-pol score=0.91"
        cid = await maybe_open_direct_conflict(
            db=db, store=store, group="ai-team",
            original_outbound_text=outbound,
            reply_chat_id=-100, reply_message_id=999,
            reply_text="no, that's not right anymore",
            now=datetime(2026, 5, 1, tzinfo=timezone.utc),
        )
        assert cid is not None
    finally:
        await db.close()
```

- [ ] **Step 3: Wire `maybe_open_direct_conflict` into dispatcher**

In `dispatcher.py`'s inbound-message handler, after the drift hook block, add (assuming the message has a `reply_to_message_id`):

```python
        if (self._brain_store is not None and msg.reply_to_id
                and msg.text):
            try:
                # Look up the original outbound message we're replying to.
                row = await self._db.fetch_one(
                    "SELECT text FROM messages WHERE chat_id = ? AND message_id = ?"
                    " AND direction = 'out'",
                    (msg.chat_id, msg.reply_to_id),
                )
                if row and row["text"]:
                    from .signals import maybe_open_direct_conflict
                    await maybe_open_direct_conflict(
                        db=self._db, store=self._brain_store,
                        group=f"chat-{msg.chat_id}",
                        original_outbound_text=row["text"],
                        reply_chat_id=msg.chat_id,
                        reply_message_id=msg.message_id,
                        reply_text=msg.text,
                        now=datetime.now(timezone.utc),
                    )
            except Exception:
                log.exception("direct-correction hook failed (non-fatal)")
```

(Reaction-signal hook lands in Plan 4 once admin_user_id is wired through `plugins.json`. For now the helper exists but is not invoked.)

- [ ] **Step 4: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_dispatcher_signals.py -v && \
  uv run python -m pytest -q && \
  git add imana/telegram_io/signals.py imana/telegram_io/dispatcher.py \
          tests/brain/test_dispatcher_signals.py && \
  git commit -q -m "signals: direct-correction (reply-with-negation) hook"
```

---

## Phase E — Auto-resolve loop (Tasks 9–10)

### Task 9: Config — auto-resolve windows + loop

**Files:**
- Modify: `imana/config.py`
- Modify: `imana/__main__.py`

Spec: 3 days for AI team, 5 days for C-level. Until Plan 4 introduces per-group config, we use a single global default of 4 days.

- [ ] **Step 1: Add config**

In `imana/config.py`:

```python
    #: Auto-resolve window: an open conflict that hasn't been touched by
    #: an admin in this many days is auto-superseded with the proposed
    #: replacement. Per-group overrides arrive in Plan 4.
    #: Env var: ``IMANA_AUTORESOLVE_DAYS`` (default 4).
    autoresolve_days: int
    #: Frequency of the auto-resolve loop, in seconds.
    #: Env var: ``IMANA_AUTORESOLVE_POLL_SECONDS`` (default 3600).
    autoresolve_poll_seconds: float
```

In `from_env`:

```python
            autoresolve_days=_int("IMANA_AUTORESOLVE_DAYS", 4),
            autoresolve_poll_seconds=_float("IMANA_AUTORESOLVE_POLL_SECONDS", 3600.0),
```

In `for_test`:

```python
            autoresolve_days=4,
            autoresolve_poll_seconds=3600.0,
```

- [ ] **Step 2: Add `_conflict_autoresolve_loop` in `__main__.py`**

After `_lifecycle_loop`:

```python
async def _conflict_autoresolve_loop(
    store, db: Database, config: Config,
) -> None:
    """Periodically auto-supersede open conflicts older than the window.

    Conservative default: 'no admin response' is treated as 'the new chat
    probably reflects current reality', so we promote the proposed
    replacement (when present) and mark the old item superseded.
    """
    from datetime import timedelta
    from .brain.conflict import close_conflict
    from .brain.schemas import Source

    while True:
        try:
            now = datetime.now(timezone.utc)
            cutoff = (now - timedelta(days=config.autoresolve_days)).strftime(
                "%Y-%m-%d %H:%M:%S",
            )
            rows = await db.fetch_all(
                "SELECT id, item_id, proposed_supersede_text"
                " FROM brain_conflicts"
                " WHERE resolved_at IS NULL AND detected_at < ?",
                (cutoff,),
            )
            for r in rows:
                cid = int(r["id"])
                old_id = r["item_id"]
                proposal = r["proposed_supersede_text"]
                if proposal:
                    item = await store.get(old_id)
                    if item is not None:
                        await store.supersede(
                            old_id=old_id,
                            new_title=item.title,  # keep title; body changes
                            new_body=proposal,
                            language=item.language,
                            sources=[Source(chat_id=0, message_ids=[])],
                        )
                else:
                    item = await store.get(old_id)
                    if item is not None and item.status.value == "disputed":
                        from .brain.schemas import ItemStatus
                        await store.save(item.model_copy(
                            update={"status": ItemStatus.CANONICAL},
                        ))
                await close_conflict(
                    db, conflict_id=cid, resolution="auto-superseded",
                    admin_user_id=None, now=now,
                )
                log.info("auto-resolved conflict #%d on item %s", cid, old_id)
        except Exception:
            log.exception("autoresolve loop error")
        await asyncio.sleep(config.autoresolve_poll_seconds)
```

In `_async_main`, after `lifecycle_task = ...`:

```python
    autoresolve_task = asyncio.create_task(
        _conflict_autoresolve_loop(brain_store, db, config),
        name="imana-autoresolve",
    )
```

In the `finally` block:

```python
        autoresolve_task.cancel()
```

- [ ] **Step 3: Smoke-test, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  uv run mypy imana && \
  git add imana/config.py imana/__main__.py && \
  git commit -q -m "boot: _conflict_autoresolve_loop (4-day default window)"
```

---

### Task 10: Persona update — describe conflict tools and admin behavior

**Files:**
- Modify: `prompts/system.md`

- [ ] **Step 1: Append a conflict-handling section**

Append to `prompts/system.md`:

```markdown

## Conflict handling

When the brain detects a contradiction (a chat message disagrees with a
canonical item, a 👎 lands on a cited item, or someone replies "that's
not right anymore"), a conflict opens automatically and the affected
item moves to `disputed` status (lower retrieval weight).

You don't open conflicts yourself — the system does. But you DO help
admins resolve them:

- **`brain_list_conflicts`** — show open conflicts in a group. Useful
  when an admin asks "what's pending?".
- **`brain_resolve_conflict`** — close a conflict. Three resolutions:
  - `keep` — the existing item is correct; restore canonical status.
  - `supersede` — the new chat reflects current reality. Provide
    `new_title` and `new_body`; the old item becomes `superseded`,
    a new canonical item is created.
  - `delete` — the item was always wrong. Hard-removes it.

Only group admins should call `brain_resolve_conflict`. If a non-admin
asks you to resolve, tell them you'll list it for the admin instead.

If an admin doesn't resolve a conflict within 4 days, it auto-resolves
to `superseded` (with the proposed replacement) — you don't need to
chase admins.
```

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add prompts/system.md && \
  git commit -q -m "prompts: document conflict tools + admin behavior"
```

---

## Phase F — Final gate (Task 11)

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

- [ ] **Step 2: File-size check**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  wc -l imana/brain/*.py imana/tools/brain_*.py imana/telegram_io/signals.py | sort -n | tail
```

Expected: every file ≤300 lines.

- [ ] **Step 3: Final fix-up commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git diff --quiet || (git add -A && git commit -q -m "Plan 3: gate fixes")
```

---

## Plan 3 Self-Review

| Spec area | Covered by | Notes |
|---|---|---|
| 4 conflict signals (direct, reaction, drift, explicit) | Tasks 4, 7, 8 | Reaction wired in helper but not invoked until Plan 4 (admin id needed); explicit teaching deferred until @-mention parsing in dispatcher (Plan 4) |
| Conflict de-dupe (no admin spam) | Task 3 | 24h dedup window |
| `brain_resolve_conflict` admin tool | Task 5 | keep / supersede / delete |
| `brain_list_conflicts` admin convenience | Task 6 | |
| Item-side transitions on resolve | Task 5 + Task 2 store helpers | mark_disputed, supersede, delete_item |
| Auto-resolve at N days (default 4) | Task 9 | Per-group windows in Plan 4 |
| Drift detector heuristic (similarity + replacement language, 24h dedupe via conflict module) | Task 4 | Multilingual replacement tokens |
| Hook into dispatcher | Tasks 7–8 | Non-fatal try/except wrappers |
| Persona update | Task 10 | |

**Deferred to Plan 4 (operational layer):**
- Per-group autoresolve window (3d AI / 5d C-level)
- Per-group admin user id (currently hard-coded to None for reaction signal)
- Admin-role enforcement on `brain_resolve_conflict` (currently trusts caller)
- Reaction-signal hook actually invoked (needs admin_user_id from config)
- Explicit-teaching signal (`@imana item #X is wrong`) parsed from inbound messages

**Placeholder scan:** None.
**Type consistency:** `ConflictSignal`, `ItemStatus`, `Source`, `BrainStore`, `Retrieval` consistent.

---

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-04-28-imana-plan-3-self-correction.md`. Two execution options:**

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks.

**2. Inline Execution** — Execute in this session using executing-plans.

**Which approach?**
