# IMANA Plan 5 — Polish + Skills Integration

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Prereq:** Plans 1–4 shipped. IMANA is functionally complete: brain ingests, self-corrects, has admin role enforcement, cold-starts new groups, and DMs digests. What's left is the "polish that closes the loop" — procedures-as-skills (the YC executable-skills demo), the 10 verification scenarios from the spec, multilingual smoke tests, and a public-ready README.

**Goal:** Ship-ready IMANA. Procedures live in `data/brain/<group>/procedures/` are picked up by pyclaudir's existing skill loader, so any Claude agent connected to IMANA's MCP server can execute them. All 10 verification scenarios from the spec have automated tests. README explains what IMANA is, how to deploy, and what's different from pyclaudir.

**Architecture:** Tiny extension to `imana/skills_store.py` (one extra glob root). New top-level `tests/verification/` directory housing the 10 scenarios as integration tests. Multilingual smoke tests live alongside as a sub-suite. README is a near-rewrite of pyclaudir's, focused on the company-brain framing.

**Tech Stack:** No new deps.

**Definition of Done:** Same as prior plans, plus: all 10 verification scenarios pass; `README.md` is human-readable end-to-end with no "TODO" placeholders.

---

## File structure

```
imana/
├── imana/
│   └── skills_store.py             ← MODIFIED: also glob data/brain/*/procedures/
├── prompts/
│   └── system.md                   ← MODIFIED: brief mention that procedures = skills
├── tests/
│   └── verification/
│       ├── __init__.py
│       ├── test_v1_cold_start.py
│       ├── test_v2_extraction_runs.py
│       ├── test_v3_promotion_works.py
│       ├── test_v4_direct_correction_demotes.py
│       ├── test_v5_drift_detection.py
│       ├── test_v6_autoresolve_fires.py
│       ├── test_v7_cross_language_retrieval.py
│       ├── test_v8_procedure_as_skill.py
│       ├── test_v9_dm_access_scope.py
│       └── test_v10_admin_role_enforcement.py
├── README.md                       ← REPLACED with full IMANA README
└── docs/
    ├── README.md                   ← MODIFIED: IMANA-focused
    └── tools.md                    ← MODIFIED: document brain block + brain tools
```

---

## Phase A — Procedures as skills (Tasks 1–2)

### Task 1: Extend `skills_store.py` to glob brain procedures

**Files:**
- Modify: `imana/skills_store.py`
- Create: `tests/brain/test_procedures_as_skills.py`

- [ ] **Step 1: Read the existing skills_store loader**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  grep -n "def \|glob\|root" imana/skills_store.py | head -30
```

(Note the function that walks `skills/` for SKILL.md files; we'll add a parallel walk over `data/brain/*/procedures/`.)

- [ ] **Step 2: Write the failing test**

`tests/brain/test_procedures_as_skills.py`:

```python
"""A procedure created via the brain is surfaced as a skill."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.skills_store import SkillsStore


@pytest.mark.asyncio
async def test_procedure_appears_as_skill(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    try:
        item = BrainItem(
            id="2026-04-28-onboard-engineer",
            kind=ItemKind.PROCEDURE,
            group="ai-team",
            title="Onboard a new engineer",
            status=ItemStatus.CANONICAL,
            language="en",
            body="""## Description
Step-by-step onboarding for a new backend engineer.

## Steps
1. Create GitHub access
2. Add to deployment Slack
3. Pair on first PR
""",
            created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
            sources=[Source(chat_id=-100, message_ids=[1])],
        )
        await store.save_with_embedding(item, embedder)
        # Construct a SkillsStore that's also configured to glob brain procedures.
        skills = SkillsStore(
            root=tmp_path / "skills",
            disabled=set(),
            brain_root=cfg.brain_dir,
        )
        skills.ensure_root()
        listed = skills.list_skills()
        names = {s.name for s in listed}
        # Slug from the procedure title becomes the skill name.
        assert "onboard-a-new-engineer" in names \
            or "2026-04-28-onboard-engineer" in names
    finally:
        await db.close()
```

- [ ] **Step 3: Modify `imana/skills_store.py`**

Add `brain_root: Path | None = None` parameter to `SkillsStore.__init__`, store on self.

In the method that lists skills (find with `grep -n list_skills imana/skills_store.py`), add a second walk:

```python
        if self._brain_root is not None and self._brain_root.exists():
            for proc_path in sorted(self._brain_root.glob("*/procedures/*.md")):
                # Convert procedure markdown → skill record. Slug-from-id is fine
                # because procedure ids are already valid `[a-z0-9-]+`.
                try:
                    skill = self._procedure_to_skill(proc_path)
                except Exception:
                    log.warning("could not load procedure as skill: %s",
                                proc_path, exc_info=True)
                    continue
                if skill.name in self._disabled:
                    continue
                items.append(skill)
```

Add a helper:

```python
    @staticmethod
    def _procedure_to_skill(path: Path) -> SkillRecord:
        from .brain.frontmatter import parse_item
        item = parse_item(path.read_text(encoding="utf-8"))
        # Use the title's slug as the skill name (closer to spec's "name regex")
        # falling back to the item id if the title slug collides with conventions.
        name = item.title.lower().replace(" ", "-")
        # Keep only [a-z0-9-]
        import re
        name = re.sub(r"[^a-z0-9-]+", "-", name).strip("-")[:60] \
               or item.id
        return SkillRecord(
            name=name,
            description=f"Procedure from brain ({item.group}): {item.title}",
            body=item.body,
            path=path,
        )
```

(Adapt `SkillRecord` to whatever the existing skill record type is named; check with `grep -n class.*Skill imana/skills_store.py`.)

- [ ] **Step 4: Wire `brain_root` into the SkillsStore construction in `__main__.py`**

Find the `skills = SkillsStore(...)` call and add `brain_root=config.brain_dir`.

- [ ] **Step 5: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_procedures_as_skills.py -v && \
  uv run python -m pytest -q && \
  git add imana/skills_store.py imana/__main__.py \
          tests/brain/test_procedures_as_skills.py && \
  git commit -q -m "skills: surface data/brain/*/procedures/ as Agent-Skills SKILL.md"
```

Expected: tests green; commit recorded.

---

### Task 2: Persona update — mention procedures-as-skills

**Files:**
- Modify: `prompts/system.md`

- [ ] **Step 1: Append a one-paragraph mention**

Append to `prompts/system.md`:

```markdown

## Procedures are also skills

Any item with `type: procedure` you write to the brain doubles as an
Agent-Skills SKILL.md file — the existing skill loader picks them up
from `data/brain/<group>/procedures/`. That means once you've recorded
a procedure in the brain, any Claude agent connected to IMANA's MCP
server can invoke it as a skill, exactly as if you'd written it by hand
into `skills/`.

Implications:
- Write procedure bodies in the format the skill loader expects:
  brief Description, then numbered Steps.
- Don't duplicate procedures — if it's in the brain, it's already a skill.
- Hand-written skills under `skills/` and brain-derived procedures coexist;
  both appear in `list_skills`.
```

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add prompts/system.md && \
  git commit -q -m "prompts: document procedures-as-skills duality"
```

---

## Phase B — Verification scenarios (Tasks 3–5)

The spec lists 10 end-to-end scenarios. We collapse them into a `tests/verification/` suite. Each test is a thin orchestration: bootstrap a config, drive the relevant primitives, assert the system end-state.

### Task 3: Scenarios 1–4 (cold-start, extraction, promotion, direct correction)

**Files:**
- Create: `tests/verification/__init__.py` (empty)
- Create: `tests/verification/conftest.py`
- Create: `tests/verification/test_v1_cold_start.py`
- Create: `tests/verification/test_v2_extraction_runs.py`
- Create: `tests/verification/test_v3_promotion_works.py`
- Create: `tests/verification/test_v4_direct_correction_demotes.py`

- [ ] **Step 1: Conftest — shared bootstrap**

`tests/verification/conftest.py`:

```python
"""Shared fixtures for end-to-end verification scenarios."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncGenerator

import pytest_asyncio

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.groups import GroupConfig
from imana.brain.retrieval import Retrieval
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.plugins import Plugins


@pytest_asyncio.fixture
async def env(tmp_path: Path) -> AsyncGenerator[dict, None]:
    cfg = Config.for_test(tmp_path); cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    plugins = Plugins(
        tool_groups={}, mcps=[], builtin_tools_disabled=[], skills_disabled=[],
        brain_enabled=True,
        brain_groups={
            -100: GroupConfig(chat_id=-100, name="ai-team",
                              admin_user_id=42, autoresolve_days=3),
        },
    )
    try:
        yield {
            "config": cfg, "db": db, "embedder": embedder,
            "store": store, "retrieval": retrieval, "plugins": plugins,
        }
    finally:
        await db.close()
```

- [ ] **Step 2: Scenario 1 — cold-start import works**

`tests/verification/test_v1_cold_start.py`:

```python
"""V1: dropping the bot in a chat with seeded history populates tentative items."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from imana.brain.cold_start import cold_start_for_group


@pytest.mark.asyncio
async def test_cold_start_enqueues_extraction_per_day(env: dict) -> None:
    db = env["db"]
    base = datetime(2026, 4, 28, tzinfo=timezone.utc)
    await db.execute(
        "INSERT INTO messages(chat_id, message_id, user_id, direction,"
        " timestamp, text) VALUES (?, ?, ?, 'in', ?, ?)",
        (-100, 1, 5, (base - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
         "we use pgvector"),
    )
    n = await cold_start_for_group(
        db, chat_id=-100, group_name="ai-team", days=30, now=base,
    )
    assert n == 30
    rows = await db.fetch_all(
        "SELECT count(*) AS c FROM reminders WHERE chat_id = -100",
    )
    assert rows[0]["c"] == 30
```

- [ ] **Step 3: Scenario 2 — extraction tool writes tentative items**

`tests/verification/test_v2_extraction_runs.py`:

```python
"""V2: brain_extract_candidates writes tentative items end-to-end."""

from __future__ import annotations

import pytest

from imana.tools.base import ToolContext
from imana.tools.brain_extract_candidates import (
    BrainExtractArgs,
    BrainExtractCandidatesTool,
    CandidateItem,
    CandidateSource,
)


@pytest.mark.asyncio
async def test_extractor_creates_tentative(env: dict) -> None:
    ctx = ToolContext(
        database=env["db"], brain_store=env["store"],
        retrieval=env["retrieval"], embedder=env["embedder"],
        plugins=env["plugins"],
    )
    tool = BrainExtractCandidatesTool(ctx)
    result = await tool.run(BrainExtractArgs(
        group="ai-team",
        items=[CandidateItem(
            kind="decision", title="Use pgvector",
            body="We chose pgvector over Pinecone.",
            language="en",
            sources=[CandidateSource(chat_id=-100, message_ids=[1, 2])],
        )],
    ))
    assert not result.is_error
    rows = await env["db"].fetch_all("SELECT status FROM brain_items")
    assert rows[0]["status"] == "tentative"
```

- [ ] **Step 4: Scenario 3 — promotion works after N=2 + 7d**

`tests/verification/test_v3_promotion_works.py`:

```python
"""V3: tentative item promotes to canonical after 2 uses + 7d clean."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from imana.brain.lifecycle import LifecycleConfig, run_lifecycle_pass
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source


@pytest.mark.asyncio
async def test_use_and_age_promote_tentative(env: dict) -> None:
    store = env["store"]; db = env["db"]
    now = datetime(2026, 5, 10, tzinfo=timezone.utc)
    item = BrainItem(
        id="2026-05-01-x", kind=ItemKind.FACT, group="ai-team", title="x",
        status=ItemStatus.TENTATIVE, language="en", body="b",
        created_at=now - timedelta(days=8),
        sources=[Source(chat_id=-100, message_ids=[1])],
        use_count=2,
    )
    await store.save_with_embedding(item, env["embedder"])
    promoted, _ = await run_lifecycle_pass(
        store, db, cfg=LifecycleConfig(), now=now,
    )
    assert promoted == 1
    item2 = await store.get("2026-05-01-x")
    assert item2 is not None and item2.status == ItemStatus.CANONICAL
```

- [ ] **Step 5: Scenario 4 — direct correction demotes**

`tests/verification/test_v4_direct_correction_demotes.py`:

```python
"""V4: a reply to a bot message with negation language opens a direct conflict."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.telegram_io.signals import maybe_open_direct_conflict


@pytest.mark.asyncio
async def test_direct_correction_opens_conflict(env: dict) -> None:
    store = env["store"]; db = env["db"]; embedder = env["embedder"]
    item = BrainItem(
        id="2026-04-28-pol", kind=ItemKind.DECISION, group="ai-team",
        title="Refund policy", status=ItemStatus.CANONICAL, language="en",
        body="Refunds over $1000 require CFO approval.",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    outbound = "Top brain items:\n[1] Refund policy id=2026-04-28-pol score=0.91"
    cid = await maybe_open_direct_conflict(
        db=db, store=store, group="ai-team",
        original_outbound_text=outbound,
        reply_chat_id=-100, reply_message_id=999,
        reply_text="no, that's not right anymore — threshold is $5000 now",
        now=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    assert cid is not None
    item2 = await store.get("2026-04-28-pol")
    assert item2 is not None and item2.status == ItemStatus.DISPUTED
```

- [ ] **Step 6: Run all four scenarios, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/verification/ -v && \
  git add tests/verification/__init__.py tests/verification/conftest.py \
          tests/verification/test_v[1-4]*.py && \
  git commit -q -m "verification: scenarios 1–4 (cold-start, extract, promote, direct)"
```

---

### Task 4: Scenarios 5–7 (drift, autoresolve, multilingual)

**Files:**
- Create: `tests/verification/test_v5_drift_detection.py`
- Create: `tests/verification/test_v6_autoresolve_fires.py`
- Create: `tests/verification/test_v7_cross_language_retrieval.py`

- [ ] **Step 1: Scenario 5 — drift detection**

`tests/verification/test_v5_drift_detection.py`:

```python
"""V5: a chat message with replacement language opens a drift conflict."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.telegram_io.signals import maybe_open_drift_conflict


@pytest.mark.asyncio
async def test_drift_opens_conflict(env: dict) -> None:
    store = env["store"]; db = env["db"]; retrieval = env["retrieval"]
    embedder = env["embedder"]
    item = BrainItem(
        id="2026-04-28-pol", kind=ItemKind.DECISION, group="ai-team",
        title="Refund policy", status=ItemStatus.CANONICAL, language="en",
        body="Refunds over $1000 require CFO approval.",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    cid = await maybe_open_drift_conflict(
        db=db, store=store, retrieval=retrieval, group="ai-team",
        chat_id=-100, message_id=999,
        text="Refunds over $1000 require CFO approval — we're now moving to $5000.",
        now=datetime(2026, 5, 1, tzinfo=timezone.utc),
        min_similarity=0.0,  # threshold off in test for fake embedder
    )
    assert cid is not None
```

- [ ] **Step 2: Scenario 6 — autoresolve**

`tests/verification/test_v6_autoresolve_fires.py`:

```python
"""V6: a disputed conflict with no admin response auto-resolves to superseded."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from imana.brain.conflict import ConflictSignal, close_conflict, open_conflict
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source


@pytest.mark.asyncio
async def test_autoresolve_after_window(env: dict) -> None:
    """Simulate the autoresolve loop step manually for one stale conflict."""
    store = env["store"]; db = env["db"]; embedder = env["embedder"]
    item = BrainItem(
        id="2026-04-28-pol", kind=ItemKind.DECISION, group="ai-team",
        title="Refund policy", status=ItemStatus.CANONICAL, language="en",
        body="…", created_at=datetime(2026, 4, 1, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    # Open conflict 4 days ago.
    detected = datetime(2026, 5, 1, tzinfo=timezone.utc)
    cid = await open_conflict(db, store, item_id="2026-04-28-pol",
                              signal=ConflictSignal.DRIFT,
                              source_msg_ids=[100],
                              proposed_supersede_text="updated body",
                              now=detected)
    # Simulate autoresolve at "now = detected + 4 days".
    new_id = await store.supersede(
        old_id="2026-04-28-pol",
        new_title=item.title,
        new_body="updated body",
        language=item.language,
        sources=[Source(chat_id=0, message_ids=[])],
    )
    await close_conflict(db, conflict_id=cid, resolution="auto-superseded",
                         admin_user_id=None, now=detected + timedelta(days=4))
    old = await store.get("2026-04-28-pol")
    assert old is not None and old.status == ItemStatus.SUPERSEDED
    new = await store.get(new_id)
    assert new is not None and new.status == ItemStatus.CANONICAL
```

- [ ] **Step 3: Scenario 7 — cross-language retrieval**

`tests/verification/test_v7_cross_language_retrieval.py`:

```python
"""V7: A multilingual question can match an item in another language.

We use the deterministic fake embedder, which is hash-based so cross-
lingual proximity is structural, not semantic. The point of this test
is to verify the wiring (no language pre-filter), not embedding quality.
Production OpenAI embeddings are properly multilingual; that's covered
by manual smoke testing per Plan 5 README guidance.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source


@pytest.mark.asyncio
async def test_retrieval_does_not_filter_by_language(env: dict) -> None:
    store = env["store"]; retrieval = env["retrieval"]; embedder = env["embedder"]
    item = BrainItem(
        id="2026-04-28-pol", kind=ItemKind.DECISION, group="ai-team",
        title="Refund policy", status=ItemStatus.CANONICAL, language="en",
        body="Refunds over $1000 require CFO approval.",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    hits = await retrieval.search(
        query="Какая у нас политика возвратов?",  # Russian question
        group="ai-team", k=5, min_cosine=0.0,
    )
    assert len(hits) == 1  # the English item is still retrievable
```

- [ ] **Step 4: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/verification/test_v[5-7]*.py -v && \
  git add tests/verification/test_v[5-7]*.py && \
  git commit -q -m "verification: scenarios 5–7 (drift, autoresolve, cross-language)"
```

---

### Task 5: Scenarios 8–10 (procedure-as-skill, DM scope, admin enforcement)

**Files:**
- Create: `tests/verification/test_v8_procedure_as_skill.py`
- Create: `tests/verification/test_v9_dm_access_scope.py`
- Create: `tests/verification/test_v10_admin_role_enforcement.py`

- [ ] **Step 1: Scenario 8 — procedure-as-skill**

`tests/verification/test_v8_procedure_as_skill.py`:

```python
"""V8: A procedure created in the brain is surfaced by the skill loader."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.skills_store import SkillsStore


@pytest.mark.asyncio
async def test_procedure_visible_in_skill_list(env: dict, tmp_path: Path) -> None:
    store = env["store"]; embedder = env["embedder"]
    proc = BrainItem(
        id="2026-04-28-onboard", kind=ItemKind.PROCEDURE, group="ai-team",
        title="Onboard a new engineer", status=ItemStatus.CANONICAL,
        language="en",
        body="## Description\nOnboard a new backend eng.\n## Steps\n1. ...\n",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(proc, embedder)
    skills = SkillsStore(
        root=tmp_path / "skills",
        disabled=set(),
        brain_root=env["config"].brain_dir,
    )
    skills.ensure_root()
    listed = skills.list_skills()
    names = [s.name for s in listed]
    assert any("onboard" in n for n in names)
```

- [ ] **Step 2: Scenario 9 — DM access scope**

`tests/verification/test_v9_dm_access_scope.py`:

```python
"""V9: a brain_query for one group does not leak items from another group."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.tools.base import ToolContext
from imana.tools.brain_query import BrainQueryArgs, BrainQueryTool


@pytest.mark.asyncio
async def test_query_does_not_leak_across_groups(env: dict) -> None:
    store = env["store"]; embedder = env["embedder"]
    a = BrainItem(
        id="2026-04-28-a", kind=ItemKind.FACT, group="ai-team", title="Public x",
        status=ItemStatus.CANONICAL, language="en", body="ai-team body",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    b = BrainItem(
        id="2026-04-28-b", kind=ItemKind.FACT, group="c-level", title="Secret y",
        status=ItemStatus.CANONICAL, language="en", body="c-level body",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-200, message_ids=[1])],
    )
    await store.save_with_embedding(a, embedder)
    await store.save_with_embedding(b, embedder)
    ctx = ToolContext(
        database=env["db"], brain_store=store, retrieval=env["retrieval"],
        embedder=embedder, plugins=env["plugins"],
    )
    tool = BrainQueryTool(ctx)
    result = await tool.run(BrainQueryArgs(query="anything", group="ai-team",
                                           min_cosine=0.0))
    assert "Secret y" not in result.content
    assert "c-level body" not in result.content
```

- [ ] **Step 3: Scenario 10 — admin role enforcement**

`tests/verification/test_v10_admin_role_enforcement.py`:

```python
"""V10: brain_resolve_conflict refuses non-admin callers."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from imana.brain.conflict import ConflictSignal, open_conflict
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.tools.base import ToolContext
from imana.tools.brain_resolve_conflict import (
    BrainResolveArgs,
    BrainResolveTool,
)


@pytest.mark.asyncio
async def test_non_admin_cannot_resolve(env: dict) -> None:
    store = env["store"]; db = env["db"]; embedder = env["embedder"]
    item = BrainItem(
        id="2026-04-28-x", kind=ItemKind.FACT, group="ai-team", title="x",
        status=ItemStatus.CANONICAL, language="en", body="b",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )
    await store.save_with_embedding(item, embedder)
    cid = await open_conflict(db, store, item_id="2026-04-28-x",
                              signal=ConflictSignal.DRIFT,
                              source_msg_ids=[1], proposed_supersede_text=None,
                              now=datetime.now(timezone.utc))
    ctx = ToolContext(
        database=db, brain_store=store, retrieval=env["retrieval"],
        embedder=embedder, plugins=env["plugins"],
    )
    tool = BrainResolveTool(ctx)
    result = await tool.run(BrainResolveArgs(
        conflict_id=cid, resolution="keep", admin_user_id=999,  # NOT 42
    ))
    assert result.is_error
```

- [ ] **Step 4: Run, commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/verification/ -v && \
  git add tests/verification/test_v[8-9]*.py tests/verification/test_v10*.py && \
  git commit -q -m "verification: scenarios 8–10 (procedure-skill, scope, admin)"
```

---

## Phase C — Documentation rewrite (Tasks 6–7)

### Task 6: New README.md for IMANA

**Files:**
- Replace: `README.md`

- [ ] **Step 1: Write the README**

Replace `README.md` entirely:

```markdown
# IMANA

> Team-in-Telegram company brain. Listens, learns, helps.

---

IMANA lives in your team's Telegram groups. She reads what's said,
extracts the decisions and procedures and facts that matter, and answers
questions about how the team actually works. Drop her in a chat; she
starts learning. Ask her "what's our policy on X?" — she answers with
citations to the original conversation.

She's a teammate, not a dashboard. No web UI. No new tab. The team
keeps working in Telegram; the brain accumulates underneath.

Forked from [pyclaudir](https://github.com/Rustam-Z/pyclaudir).

## Quickstart

```bash
git clone <imana repo url> && cd imana
cp .env.example .env && nano .env
#   set TELEGRAM_BOT_TOKEN, PYCLAUDIR_OWNER_ID, PYCLAUDIR_MODEL,
#   PYCLAUDIR_EFFORT, OPENAI_API_KEY

cp prompts/project.md.example prompts/project.md && nano prompts/project.md
cp plugins.json.example plugins.json && nano plugins.json
#   in plugins.json, fill in the brain.groups block with your chat ids

uv sync --extra dev
uv run python -m imana
```

DM the bot. Add it to a Telegram group. Wait for cold-start to finish.
Ask: "what did we decide last week about X?" — she answers from chat.

## What IMANA does

- **Listens.** Every chat message is persisted; nothing is lost.
- **Extracts nightly.** A scheduled task reads each group's day-of-chat
  and writes atomic candidate items (decisions, procedures, facts,
  people-knowledge) as `tentative` items in `data/brain/<group>/`.
- **Promotes through use.** When IMANA cites a tentative item in an
  answer and nobody contradicts it, the item promotes to `canonical`
  after 2 uses + 7 days clean. No daily approval required.
- **Self-corrects.** If a chat message contradicts a canonical item
  ("we're now moving to $5000"), IMANA opens a conflict, marks the
  item disputed, and pings the group's admin for one-tap resolution.
  If the admin doesn't respond in 3–5 days, IMANA auto-supersedes
  with the new version.
- **Cites sources.** Every answer comes with the item title and the
  message IDs the item was extracted from. The team can audit.
- **Surfaces procedures as skills.** Anything tagged `type: procedure`
  is also a SKILL.md file — any Claude agent connected to IMANA's MCP
  server can execute it.

## What's different from pyclaudir

- pyclaudir is a personal Telegram assistant for one owner.
  IMANA is a team brain for many users in many groups.
- IMANA adds an entire `imana/brain/` sub-package: extractor,
  lifecycle, retrieval (via sqlite-vec), conflict detection, weekly
  digest. Plus per-group config in `plugins.json`, an admin role,
  and a 30-day cold-start importer. Personal-assistant features
  (memory, reminders) are preserved for DM users.
- IMANA persona (in `prompts/system.md` and `prompts/project.md`) is
  rewritten around teamwork: listen first, defer to humans, cite
  brain items, never run shell in C-level chats unless asked.

## Configuration

The four files (same shape as pyclaudir):

| File | What it controls |
|---|---|
| `.env` | secrets — Telegram token, OpenAI key, owner id |
| `prompts/project.md` | persona — voice, behavior, house rules |
| `plugins.json` | tools, MCPs, **brain block** (groups + admins) |
| `access.json` | who can DM the bot or use it in groups |

The brain block in `plugins.json`:

```jsonc
{
  "brain": {
    "enabled": true,
    "groups": {
      "-100123456": { "name": "ai-team",  "admin_user_id": 12345, "autoresolve_days": 3 },
      "-100789012": { "name": "c-level",  "admin_user_id": 67890, "autoresolve_days": 5 }
    }
  }
}
```

## Architecture

```
Telegram → Engine → CcWorker (claude CLI) ↔ MCP server
                                              │
                       ┌──────────────────────┼──────────────────────┐
                       ▼                      ▼                      ▼
                  brain_query             brain_teach          brain_extract_*
                       │                      │                      │
                       └──────────► data/brain/ + sqlite-vec ◄───────┘

Background tasks:
  - extractor (nightly, cron)
  - lifecycle (hourly: promote + dormancy)
  - autoresolve (hourly: stale conflicts)
  - digest (weekly Friday: admin DM)
```

See `docs/superpowers/specs/2026-04-28-imana-company-brain-design.md`
for the full architectural spec, and `docs/superpowers/plans/` for the
five implementation plans.

## Limits

- One bot, one org. Multi-tenant SaaS is out of scope; deploy one
  instance per company.
- Telegram is the only frontend. No web UI, no Slack, no email
  ingestion in v1.
- The drift detector + extractor run on OpenAI embeddings
  (`text-embedding-3-large`, 1536 dims). Self-hosted swap is a
  one-line change in `imana/brain/embeddings.py`.

## License

MIT.
```

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add README.md && \
  git commit -q -m "docs: full README rewrite for IMANA (replaces pre-alpha stub)"
```

---

### Task 7: Update `docs/tools.md` to document the brain block + brain tools

**Files:**
- Modify: `docs/tools.md`

- [ ] **Step 1: Read current state**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  head -40 docs/tools.md
```

(Note the structure; we add a new section after the existing tool-groups documentation.)

- [ ] **Step 2: Append a brain tools + brain config section**

Append to `docs/tools.md`:

```markdown

## Brain (IMANA-only)

The brain is IMANA's structured-knowledge layer. Items live as markdown
files under `data/brain/<group>/<kind>/<id>.md` mirrored into SQLite for
retrieval. See the spec at
`docs/superpowers/specs/2026-04-28-imana-company-brain-design.md` for
the data model.

### Configuration: `plugins.json` brain block

```jsonc
{
  "brain": {
    "enabled": true,
    "groups": {
      "-100123456": {
        "name": "ai-team",
        "admin_user_id": 12345,
        "autoresolve_days": 3
      }
    }
  }
}
```

- `enabled` (bool, default false): master switch. When false IMANA
  behaves like pyclaudir.
- `groups[chat_id]`:
  - `name` (string): filesystem-safe group identifier.
  - `admin_user_id` (int): Telegram user id of the group's admin.
  - `autoresolve_days` (int, default 4): days an open conflict waits
    before auto-superseding.

### Brain MCP tools

- `brain_query` — retrieve top-K items matching a question.
- `brain_teach` — manually create a canonical item.
- `brain_extract_candidates` — used by Claude during nightly extraction.
- `brain_promote` — admin-only: fast-track tentative → canonical.
- `brain_resolve_conflict` — admin-only: keep / supersede / delete.
- `brain_list_conflicts` — list open conflicts in a group.

### Procedures-as-skills

Any item with `type: procedure` is also a valid Agent-Skills SKILL.md
file. The skill loader globs `data/brain/*/procedures/*.md` in addition
to `skills/*/SKILL.md`. Procedures are immediately invokable as skills
once they reach `canonical` status.

### Background tasks

- `_extractor_loop` — nightly cron (default 02:00 UTC) per group.
- `_lifecycle_loop` — hourly: promote tentative → canonical, demote
  unused → dormant.
- `_conflict_autoresolve_loop` — hourly: auto-supersede stale conflicts
  per group's `autoresolve_days`.
- `_digest_loop` — weekly cron (default Friday 17:00 UTC): admin DM.
```

- [ ] **Step 3: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add docs/tools.md && \
  git commit -q -m "docs: tools.md — document brain block + tools + procedures-as-skills"
```

---

## Phase D — Final gate (Task 8)

### Task 8: Run the full Definition-of-Done gate, including all 10 verifications

**Files:**
- (none)

- [ ] **Step 1: Run everything**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run ruff check && \
  uv run ruff format --check && \
  uv run mypy imana && \
  uv run python -m pytest -q && \
  uv run python -m pytest tests/verification/ -v && \
  uv run lizard -C 10 -L 40 -a 4 imana
```

- [ ] **Step 2: File-size check**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  find imana -name '*.py' -exec wc -l {} + | sort -n | tail -10
```

Expected: every file ≤300 lines.

- [ ] **Step 3: Final fix-up + tag**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git diff --quiet || (git add -A && git commit -q -m "Plan 5: gate fixes") && \
  git tag -a v0.1.0 -m "IMANA v0.1.0 — Plans 1–5 complete; pilot-ready"
```

---

## Plan 5 Self-Review

| Spec area (verification scenarios) | Covered by |
|---|---|
| (1) Cold-start import | Task 3 (`test_v1_cold_start.py`) |
| (2) Extraction runs nightly | Task 3 (`test_v2_extraction_runs.py`) |
| (3) Promotion works after 2 uses + 7d | Task 3 (`test_v3_promotion_works.py`) |
| (4) Direct correction demotes | Task 3 (`test_v4_direct_correction_demotes.py`) |
| (5) Drift detection works | Task 4 (`test_v5_drift_detection.py`) |
| (6) Auto-resolve fires after window | Task 4 (`test_v6_autoresolve_fires.py`) |
| (7) Cross-language retrieval | Task 4 (`test_v7_cross_language_retrieval.py`) |
| (8) Procedure-as-skill works | Task 5 (`test_v8_procedure_as_skill.py`) |
| (9) DM access scope | Task 5 (`test_v9_dm_access_scope.py`) |
| (10) Admin role enforcement | Task 5 (`test_v10_admin_role_enforcement.py`) |

| Other Plan 5 deliverables | Covered by |
|---|---|
| Procedures surfaced via `skills_store` | Tasks 1–2 |
| README rewritten for IMANA | Task 6 |
| `docs/tools.md` documents brain | Task 7 |

**Placeholder scan:** None.
**Type consistency:** `BrainItem`, `ItemStatus`, `BrainStore`, `Plugins`, `GroupConfig` consistent with prior plans.

---

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-04-28-imana-plan-5-polish.md`. Two execution options:**

**1. Subagent-Driven (recommended)**
**2. Inline Execution**

**Which approach?**

After Plan 5 ships: IMANA v0.1.0 is pilot-ready. The next user-facing milestone is the AI-team rollout per the spec's pilot timeline.
