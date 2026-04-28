# IMANA Plan 1 — Foundation + Manual Brain

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fork pyclaudir into a new product called IMANA, build the brain data layer (markdown + SQLite + sqlite-vec), and ship two MCP tools (`brain_teach`, `brain_query`) so an admin can manually populate a knowledge base in chat and members can query it.

**Architecture:** New repo `imana` is a copy of pyclaudir (no git history) with the package renamed `pyclaudir/` → `imana/`. A new `imana/brain/` sub-package adds a markdown-source-of-truth + SQLite-index store, OpenAI embeddings, and a hybrid-scored retrieval. Two new tools (`brain_teach`, `brain_query`) hook into the existing MCP auto-discovery mechanism. The engine, worker, dispatcher, and existing tools are unchanged. v1 stops at manual teach + query — auto-extraction, conflict detection, lifecycle, admin role, and cold-start are deferred to Plans 2–5.

**Tech Stack:**
- Python 3.11+, asyncio, aiosqlite (already in pyclaudir)
- Pydantic v2 for schemas (already in pyclaudir)
- PyYAML for frontmatter (already in pyclaudir)
- **New:** `openai>=1.40` for embeddings (text-embedding-3-large, 1536 dims)
- **New:** `sqlite-vec>=0.1.6` for vector search

**Definition of Done (per project CLAUDE.md):** `ruff check`, `ruff format --check`, `mypy`, `pytest`, `lizard -C 10 -L 40 -a 4` all clean. Files ≤300 lines, functions ≤40 lines, complexity ≤10, params ≤4.

---

## File structure

New repo at `/Users/abdumajidrashidov/Desktop/Other Projects/imana/` (sibling to `pyclaudir`). All paths in tasks below are relative to this new repo unless absolute.

```
imana/                                  ← new repo root
├── imana/                              ← package (renamed from pyclaudir/)
│   ├── (existing pyclaudir files, unchanged except imports)
│   ├── brain/                          ← NEW sub-package
│   │   ├── __init__.py                 ← re-export public surface
│   │   ├── schemas.py                  ← Pydantic models for BrainItem, ItemKind, ItemStatus, Source
│   │   ├── frontmatter.py              ← parse/serialize YAML frontmatter ↔ markdown body
│   │   ├── paths.py                    ← slug + path computation (id ↔ disk path)
│   │   ├── store.py                    ← BrainStore: CRUD, markdown ↔ SQLite mirror
│   │   ├── embeddings.py               ← OpenAI client wrapper (sync façade for tests; async at call site)
│   │   └── retrieval.py                ← hybrid-scored top-K search
│   ├── tools/
│   │   ├── (existing tools)
│   │   ├── brain_teach.py              ← NEW MCP tool
│   │   └── brain_query.py              ← NEW MCP tool
│   ├── db/
│   │   ├── database.py                 ← MODIFIED: load sqlite-vec extension on open
│   │   └── migrations/
│   │       └── 006_brain.sql           ← NEW
│   ├── plugins.py                      ← MODIFIED: parse `brain` block (skeleton only)
│   ├── config.py                       ← MODIFIED: brain_dir derived path, OPENAI_API_KEY
│   ├── tools/base.py                   ← MODIFIED: ToolContext gains `brain_store`, `retrieval`
│   └── __main__.py                     ← MODIFIED: build brain stores, wire into ToolContext
├── tests/
│   ├── (existing tests; renamed imports pyclaudir → imana)
│   └── brain/
│       ├── __init__.py
│       ├── test_schemas.py
│       ├── test_frontmatter.py
│       ├── test_paths.py
│       ├── test_store.py
│       ├── test_embeddings.py
│       ├── test_retrieval.py
│       ├── test_brain_teach_tool.py
│       └── test_brain_query_tool.py
├── prompts/
│   ├── system.md                       ← MODIFIED: replace pyclaudir refs with IMANA, document brain tools
│   └── project.md.example              ← MODIFIED: IMANA persona starter
├── pyproject.toml                      ← MODIFIED: project name, deps
├── README.md                           ← REPLACED with one-paragraph stub (rewritten in Plan 5)
└── (other repo files unchanged: .gitignore, .env.example, Dockerfile, etc.)
```

**Why this decomposition:**
- `brain/schemas.py` holds *only* type definitions — easy to read, no behavior, no I/O.
- `brain/frontmatter.py` and `brain/paths.py` are pure functions, testable without any I/O.
- `brain/store.py` owns markdown↔SQLite atomicity; nothing else knows the on-disk layout.
- `brain/embeddings.py` and `brain/retrieval.py` are isolated so they can be swapped (e.g. voyage instead of OpenAI) without touching the store.
- Each MCP tool is a thin wrapper: pulls services out of `ToolContext`, calls the brain layer, formats output. ≤100 lines each.
- File sizes target 100–250 LOC, well under the 300-line CI limit.

---

## Phase A — Fork Setup (Tasks 1–5)

### Task 1: Copy pyclaudir to a new sibling directory `imana`

**Files:**
- Create: `/Users/abdumajidrashidov/Desktop/Other Projects/imana/` (entire tree)

- [ ] **Step 1: Verify source and target paths**

```bash
ls "/Users/abdumajidrashidov/Desktop/Other Projects/pyclaudir/pyproject.toml"
ls "/Users/abdumajidrashidov/Desktop/Other Projects/imana" 2>/dev/null && echo "TARGET EXISTS, ABORT" || echo "target ok"
```

Expected: source exists, target does not exist (output `target ok`).

- [ ] **Step 2: Copy tree without git history**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects" && \
  rsync -a --exclude='.git' --exclude='__pycache__' --exclude='.pytest_cache' \
    --exclude='.mypy_cache' --exclude='.ruff_cache' --exclude='data' \
    --exclude='.venv' --exclude='*.egg-info' \
    pyclaudir/ imana/
```

Expected: silent. Verify with `ls "/Users/abdumajidrashidov/Desktop/Other Projects/imana/pyproject.toml"`.

- [ ] **Step 3: Confirm no stray git artifacts**

```bash
find "/Users/abdumajidrashidov/Desktop/Other Projects/imana" -name '.git' -type d
```

Expected: no output.

---

### Task 2: Rename `pyclaudir/` package to `imana/`

**Files:**
- Move: `imana/pyclaudir/` → `imana/imana/`
- Modify: every `.py` file with `pyclaudir` import or string

- [ ] **Step 1: Move the package directory**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  mv pyclaudir imana
```

Expected: silent. Verify with `ls imana/__main__.py`.

- [ ] **Step 2: Replace all `pyclaudir` import paths with `imana` in source**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  grep -rl --include='*.py' '\bpyclaudir\b' imana tests | \
  xargs sed -i '' 's/\bpyclaudir\b/imana/g'
```

Expected: silent. Verify with `grep -r '\bpyclaudir\b' imana | head` — should print nothing.

- [ ] **Step 3: Replace `pyclaudir` references in non-Python config files**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  for f in Dockerfile docker-compose.yml .env.example pyproject.toml; do
    [ -f "$f" ] && sed -i '' 's/\bpyclaudir\b/imana/g' "$f"
  done
```

Expected: silent.

- [ ] **Step 4: Sanity-check no `pyclaudir` strings remain in code**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  grep -rn 'pyclaudir' --include='*.py' --include='*.toml' --include='*.yml' \
    --include='Dockerfile' --include='*.example' . | \
  grep -v '\.venv\|__pycache__\|node_modules' | head -30
```

Expected: empty output (or only matches inside `prompts/system.md` content, which we'll handle in Phase H).

---

### Task 3: Update `pyproject.toml` — project name, description, deps

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Replace project metadata block**

Replace lines under `[project]` with:

```toml
[project]
name = "imana"
version = "0.1.0"
description = "Team-in-Telegram company brain. Forked from pyclaudir."
readme = "README.md"
requires-python = ">=3.11"
license = { text = "MIT" }
authors = [{ name = "abdumajid" }]
```

- [ ] **Step 2: Add the two new dependencies (`openai`, `sqlite-vec`) to `dependencies`**

In the `dependencies = [...]` array, append:

```toml
    "openai>=1.40",
    "sqlite-vec>=0.1.6",
```

- [ ] **Step 3: Update entry-point script name and packages target**

Change:

```toml
[project.scripts]
imana = "imana.__main__:main"

[tool.hatch.build.targets.wheel]
packages = ["imana"]
```

(The `imana = ...` line replaces `pyclaudir = ...`. Both blocks already exist; just update the names.)

- [ ] **Step 4: Sync deps**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv sync --extra dev
```

Expected: lockfile resolves; `openai` and `sqlite-vec` appear among installed packages.

- [ ] **Step 5: Verify imports work**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -c "import imana; import openai; import sqlite_vec; print('ok')"
```

Expected: `ok`.

---

### Task 4: Initialize fresh git repo + baseline commit

**Files:**
- New: `.git/`
- New: `README.md` (one-paragraph stub)

- [ ] **Step 1: Replace README.md with a one-paragraph stub**

Write to `README.md`:

```markdown
# IMANA

Team-in-Telegram company brain. Forked from [pyclaudir](https://github.com/Rustam-Z/pyclaudir).

Pre-alpha. README will be rewritten when v1 ships.
```

- [ ] **Step 2: Initialize git and make the baseline commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git init -q && \
  git add -A && \
  git commit -q -m "fork pyclaudir as IMANA — package + branding rename baseline"
```

Expected: `git log --oneline -1` shows the commit.

---

### Task 5: Run baseline test suite — all existing pyclaudir tests pass after rename

**Files:**
- (no changes; just verification)

- [ ] **Step 1: Run the suite**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q
```

Expected: all tests green (pyclaudir's existing test count, e.g. 346). If any fail because of a missed `pyclaudir → imana` rename, fix the import and re-run.

- [ ] **Step 2: Run the lint/type/complexity gate**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run ruff check && \
  uv run ruff format --check && \
  uv run mypy imana && \
  uv run lizard -C 10 -L 40 -a 4 imana
```

Expected: all clean. If anything regresses (it shouldn't — the rename is mechanical), fix before proceeding.

- [ ] **Step 3: Commit any fixes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add -A && \
  git diff --cached --quiet || \
  git commit -q -m "fork pyclaudir as IMANA — tests + gate green"
```

Expected: either "nothing to commit" or a follow-up commit.

---

## Phase B — Schemas, frontmatter, paths (Tasks 6–9)

All of Phase B is **pure-function** territory: type definitions, parsing, slug generation. No I/O. Tests are fast and total.

### Task 6: BrainItem schema

**Files:**
- Create: `imana/brain/__init__.py` (empty for now)
- Create: `imana/brain/schemas.py`
- Create: `tests/brain/__init__.py` (empty)
- Test: `tests/brain/test_schemas.py`

- [ ] **Step 1: Create empty `__init__.py` files**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  mkdir -p imana/brain tests/brain && \
  touch imana/brain/__init__.py tests/brain/__init__.py
```

- [ ] **Step 2: Write the failing test**

`tests/brain/test_schemas.py`:

```python
"""Tests for brain item Pydantic schemas."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source


def _now() -> datetime:
    return datetime(2026, 4, 28, 10, 0, 0, tzinfo=timezone.utc)


def test_minimal_item_constructs() -> None:
    item = BrainItem(
        id="2026-04-28-pgvector-choice",
        kind=ItemKind.DECISION,
        group="ai-team",
        title="Use pgvector",
        status=ItemStatus.TENTATIVE,
        language="en",
        body="We chose pgvector.",
        created_at=_now(),
        sources=[Source(chat_id=-100, message_ids=[1, 2, 3])],
        participants=["aziz"],
    )
    assert item.id == "2026-04-28-pgvector-choice"
    assert item.use_count == 0
    assert item.last_used_at is None
    assert item.supersedes is None


def test_id_must_match_pattern() -> None:
    with pytest.raises(ValidationError):
        BrainItem(
            id="bad id with spaces",
            kind=ItemKind.FACT,
            group="ai-team",
            title="x",
            status=ItemStatus.TENTATIVE,
            language="en",
            body="b",
            created_at=_now(),
        )


def test_language_must_be_known() -> None:
    with pytest.raises(ValidationError):
        BrainItem(
            id="2026-04-28-x",
            kind=ItemKind.FACT,
            group="ai-team",
            title="x",
            status=ItemStatus.TENTATIVE,
            language="klingon",
            body="b",
            created_at=_now(),
        )


def test_kind_and_status_are_str_enums() -> None:
    # str-enum so frontmatter (YAML) round-trips as plain strings.
    assert ItemKind.DECISION.value == "decision"
    assert ItemStatus.TENTATIVE.value == "tentative"
```

- [ ] **Step 3: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_schemas.py -v
```

Expected: ImportError on `imana.brain.schemas`.

- [ ] **Step 4: Implement schemas.py**

`imana/brain/schemas.py`:

```python
"""Pydantic schemas for brain items.

A BrainItem is one atomic claim captured from chat — a decision, a
procedure, a fact, or a person fact. Items are stored as markdown files
on disk (frontmatter + body) and mirrored into SQLite for fast retrieval.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

ID_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,79}$")
ALLOWED_LANGUAGES = {"en", "ru", "uz", "mixed"}


class ItemKind(StrEnum):
    DECISION = "decision"
    PROCEDURE = "procedure"
    FACT = "fact"
    PERSON = "person"


class ItemStatus(StrEnum):
    TENTATIVE = "tentative"
    CANONICAL = "canonical"
    DISPUTED = "disputed"
    SUPERSEDED = "superseded"
    DORMANT = "dormant"


class Source(BaseModel):
    chat_id: int
    message_ids: List[int] = Field(default_factory=list)


class BrainItem(BaseModel):
    id: str
    kind: ItemKind
    group: str
    title: str
    status: ItemStatus
    language: str
    body: str
    created_at: datetime
    sources: List[Source] = Field(default_factory=list)
    participants: List[str] = Field(default_factory=list)
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None
    use_count: int = 0
    last_used_at: Optional[datetime] = None

    @field_validator("id")
    @classmethod
    def _id_format(cls, v: str) -> str:
        if not ID_PATTERN.match(v):
            raise ValueError(
                "id must match YYYY-MM-DD-<slug> with slug = [a-z0-9-]{1,80}"
            )
        return v

    @field_validator("language")
    @classmethod
    def _language_known(cls, v: str) -> str:
        if v not in ALLOWED_LANGUAGES:
            raise ValueError(f"language must be one of {sorted(ALLOWED_LANGUAGES)}")
        return v
```

- [ ] **Step 5: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_schemas.py -v
```

Expected: 4 passed.

- [ ] **Step 6: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/__init__.py imana/brain/schemas.py tests/brain/ && \
  git commit -q -m "brain: BrainItem + ItemKind + ItemStatus schemas"
```

---

### Task 7: Frontmatter parser/serializer

**Files:**
- Create: `imana/brain/frontmatter.py`
- Test: `tests/brain/test_frontmatter.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_frontmatter.py`:

```python
"""Tests for frontmatter parsing and serialization."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from imana.brain.frontmatter import (
    FrontmatterError,
    parse_item,
    serialize_item,
)
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source


def _sample_item() -> BrainItem:
    return BrainItem(
        id="2026-04-28-vector-db",
        kind=ItemKind.DECISION,
        group="ai-team",
        title="Use pgvector",
        status=ItemStatus.TENTATIVE,
        language="en",
        body="We chose pgvector over Pinecone.\n\nReasons: cheaper, simpler.",
        created_at=datetime(2026, 4, 28, 10, 0, 0, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1, 2])],
        participants=["aziz", "abdumajid"],
        use_count=2,
    )


def test_round_trip() -> None:
    item = _sample_item()
    text = serialize_item(item)
    restored = parse_item(text)
    assert restored == item


def test_serialize_starts_with_yaml_fence() -> None:
    text = serialize_item(_sample_item())
    assert text.startswith("---\n")
    # Two fences (open and close) before the body.
    assert text.count("\n---\n") >= 1


def test_parse_rejects_missing_frontmatter() -> None:
    with pytest.raises(FrontmatterError):
        parse_item("just a body, no frontmatter\n")


def test_parse_rejects_unclosed_frontmatter() -> None:
    with pytest.raises(FrontmatterError):
        parse_item("---\nid: 2026-04-28-x\nkind: fact\n")


def test_parse_preserves_body_exactly() -> None:
    item = _sample_item()
    text = serialize_item(item)
    restored = parse_item(text)
    assert restored.body == item.body
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_frontmatter.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement frontmatter.py**

`imana/brain/frontmatter.py`:

```python
"""Markdown ↔ BrainItem frontmatter codec.

File format:

    ---
    <YAML mapping>
    ---
    <markdown body>

Round-trip safe for all fields defined in :class:`BrainItem`.
"""

from __future__ import annotations

import yaml

from .schemas import BrainItem

FENCE = "---"


class FrontmatterError(ValueError):
    """Raised when a file is not a valid frontmatter+body document."""


def serialize_item(item: BrainItem) -> str:
    """Render a BrainItem as ``---\\n<yaml>\\n---\\n<body>``."""
    payload = item.model_dump(mode="json", exclude={"body"})
    yaml_block = yaml.safe_dump(
        payload,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    return f"{FENCE}\n{yaml_block}{FENCE}\n{item.body}"


def parse_item(text: str) -> BrainItem:
    """Reverse of :func:`serialize_item`. Raises FrontmatterError on bad input."""
    if not text.startswith(f"{FENCE}\n"):
        raise FrontmatterError("missing opening frontmatter fence")
    rest = text[len(FENCE) + 1 :]
    closing_idx = rest.find(f"\n{FENCE}\n")
    if closing_idx < 0:
        raise FrontmatterError("missing closing frontmatter fence")
    yaml_block = rest[:closing_idx]
    body = rest[closing_idx + len(FENCE) + 2 :]
    try:
        loaded = yaml.safe_load(yaml_block) or {}
    except yaml.YAMLError as exc:
        raise FrontmatterError(f"invalid YAML in frontmatter: {exc}") from exc
    if not isinstance(loaded, dict):
        raise FrontmatterError("frontmatter must be a YAML mapping")
    loaded["body"] = body
    return BrainItem.model_validate(loaded)
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_frontmatter.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/frontmatter.py tests/brain/test_frontmatter.py && \
  git commit -q -m "brain: frontmatter parse/serialize codec"
```

---

### Task 8: Path + slug helpers

**Files:**
- Create: `imana/brain/paths.py`
- Test: `tests/brain/test_paths.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_paths.py`:

```python
"""Tests for slug generation and item-id ↔ disk-path mapping."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from imana.brain.paths import (
    item_path,
    make_item_id,
    slugify,
)
from imana.brain.schemas import ItemKind


def test_slugify_basic() -> None:
    assert slugify("Use pgvector instead of Pinecone") == "use-pgvector-instead-of-pinecone"


def test_slugify_strips_punctuation_and_lowercases() -> None:
    assert slugify("Refunds > $1000 require CFO approval!") == "refunds-1000-require-cfo-approval"


def test_slugify_collapses_runs_and_trims() -> None:
    assert slugify("  hello   --   world  ") == "hello-world"


def test_slugify_caps_length() -> None:
    s = slugify("a" * 200)
    assert len(s) <= 80


def test_slugify_handles_unicode() -> None:
    # Cyrillic is preserved as-is when ASCII fallback is empty;
    # we only strip non-word, non-cyrillic chars and lowercase.
    out = slugify("Решение по векторной БД")
    assert out  # non-empty
    assert " " not in out


def test_slugify_rejects_empty() -> None:
    with pytest.raises(ValueError):
        slugify("!!!")


def test_make_item_id() -> None:
    d = date(2026, 4, 28)
    assert make_item_id(d, "Use pgvector") == "2026-04-28-use-pgvector"


def test_item_path_layout(tmp_path: Path) -> None:
    p = item_path(tmp_path, group="ai-team", kind=ItemKind.DECISION,
                  item_id="2026-04-28-use-pgvector")
    assert p == tmp_path / "ai-team" / "decisions" / "2026-04-28-use-pgvector.md"


def test_item_path_kinds_pluralize() -> None:
    base = Path("/x")
    assert item_path(base, "g", ItemKind.DECISION,  "i").parent.name == "decisions"
    assert item_path(base, "g", ItemKind.PROCEDURE, "i").parent.name == "procedures"
    assert item_path(base, "g", ItemKind.FACT,      "i").parent.name == "facts"
    assert item_path(base, "g", ItemKind.PERSON,    "i").parent.name == "persons"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_paths.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement paths.py**

`imana/brain/paths.py`:

```python
"""Slug generation and item-id ↔ disk-path mapping for the brain store."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from .schemas import ItemKind

_SLUG_KEEP = re.compile(r"[^\w\s-]", flags=re.UNICODE)
_SLUG_RUNS = re.compile(r"[\s-]+", flags=re.UNICODE)
_SLUG_MAX = 80

_KIND_DIR = {
    ItemKind.DECISION:  "decisions",
    ItemKind.PROCEDURE: "procedures",
    ItemKind.FACT:      "facts",
    ItemKind.PERSON:    "persons",
}


def slugify(text: str) -> str:
    """Lowercase, hyphenate, ≤80 chars. Raises ValueError if result is empty."""
    cleaned = _SLUG_KEEP.sub(" ", text).strip().lower()
    collapsed = _SLUG_RUNS.sub("-", cleaned).strip("-")
    truncated = collapsed[:_SLUG_MAX].rstrip("-")
    if not truncated:
        raise ValueError(f"slug from {text!r} is empty after sanitisation")
    return truncated


def make_item_id(creation_date: date, title: str) -> str:
    """Return ``YYYY-MM-DD-<slug>``."""
    return f"{creation_date.isoformat()}-{slugify(title)}"


def item_path(brain_root: Path, group: str, kind: ItemKind, item_id: str) -> Path:
    """``<root>/<group>/<kind-dir>/<id>.md``."""
    return brain_root / group / _KIND_DIR[kind] / f"{item_id}.md"
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_paths.py -v
```

Expected: 9 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/paths.py tests/brain/test_paths.py && \
  git commit -q -m "brain: slug + item-path helpers"
```

---

### Task 9: Re-export the public surface from `imana/brain/__init__.py`

**Files:**
- Modify: `imana/brain/__init__.py`

- [ ] **Step 1: Add re-exports**

`imana/brain/__init__.py`:

```python
"""Brain layer for IMANA.

Public surface: schemas, frontmatter codec, path helpers. Store and
retrieval are imported on demand by callers (they pull in heavier deps
like aiosqlite and openai).
"""

from __future__ import annotations

from .frontmatter import FrontmatterError, parse_item, serialize_item
from .paths import item_path, make_item_id, slugify
from .schemas import BrainItem, ItemKind, ItemStatus, Source

__all__ = [
    "BrainItem",
    "FrontmatterError",
    "ItemKind",
    "ItemStatus",
    "Source",
    "item_path",
    "make_item_id",
    "parse_item",
    "serialize_item",
    "slugify",
]
```

- [ ] **Step 2: Verify imports**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -c "from imana.brain import BrainItem, ItemKind; print('ok')"
```

Expected: `ok`.

- [ ] **Step 3: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/__init__.py && \
  git commit -q -m "brain: public re-exports"
```

---

## Phase C — Database migration + sqlite-vec wiring (Tasks 10–12)

### Task 10: Extend `Database.open()` to load the sqlite-vec extension

**Files:**
- Modify: `imana/db/database.py`
- Test: `tests/brain/test_db_vec_loaded.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_db_vec_loaded.py`:

```python
"""Verify sqlite-vec is loaded on every Database connection."""

from __future__ import annotations

from pathlib import Path

import pytest

from imana.config import Config
from imana.db.database import Database


@pytest.mark.asyncio
async def test_vec_extension_is_loaded(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    try:
        row = await db.fetch_one("SELECT vec_version() AS v")
        assert row is not None
        assert row["v"]  # non-empty version string
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_db_vec_loaded.py -v
```

Expected: aiosqlite OperationalError "no such function: vec_version".

- [ ] **Step 3: Modify `imana/db/database.py` to load the extension**

In `Database.open()`, between `await conn.execute("PRAGMA foreign_keys=ON")` and `await conn.commit()`, insert:

```python
        # Load sqlite-vec extension. Required for the brain layer's vector
        # search; loaded unconditionally so the extension is available to
        # every connection — there's only one process per Database.
        import sqlite_vec  # local import: keeps optional in dev tooling
        await conn.enable_load_extension(True)
        await conn.load_extension(sqlite_vec.loadable_path())
        await conn.enable_load_extension(False)
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_db_vec_loaded.py -v
```

Expected: 1 passed.

- [ ] **Step 5: Run the full suite to confirm nothing broke**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q
```

Expected: all green.

- [ ] **Step 6: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/db/database.py tests/brain/test_db_vec_loaded.py && \
  git commit -q -m "db: load sqlite-vec extension on open"
```

---

### Task 11: Brain SQL migration (006_brain.sql)

**Files:**
- Create: `imana/db/migrations/006_brain.sql`
- Test: `tests/brain/test_brain_migration.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_migration.py`:

```python
"""Verify the brain migration creates the expected schema."""

from __future__ import annotations

from pathlib import Path

import pytest

from imana.config import Config
from imana.db.database import Database

EXPECTED_BRAIN_TABLES = {"brain_items", "brain_items_vec"}


async def _open(tmp_path: Path) -> Database:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    return await Database.open(cfg.db_path)


@pytest.mark.asyncio
async def test_brain_tables_created(tmp_path: Path) -> None:
    db = await _open(tmp_path)
    try:
        rows = await db.fetch_all(
            "SELECT name FROM sqlite_master WHERE type IN ('table','virtual') ORDER BY name"
        )
        names = {r["name"] for r in rows}
        assert EXPECTED_BRAIN_TABLES.issubset(names), (
            f"missing: {EXPECTED_BRAIN_TABLES - names}"
        )
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_brain_items_columns(tmp_path: Path) -> None:
    db = await _open(tmp_path)
    try:
        rows = await db.fetch_all("PRAGMA table_info(brain_items)")
        cols = {r["name"] for r in rows}
        assert {
            "id", "kind", "group_name", "status", "language", "title",
            "body", "frontmatter", "created_at", "last_used_at",
            "use_count", "file_path",
        }.issubset(cols)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_brain_items_indexed_on_group_status(tmp_path: Path) -> None:
    db = await _open(tmp_path)
    try:
        rows = await db.fetch_all("PRAGMA index_list(brain_items)")
        names = {r["name"] for r in rows}
        assert "idx_brain_items_group_status" in names
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_brain_items_vec_dimension(tmp_path: Path) -> None:
    db = await _open(tmp_path)
    try:
        # vec0 virtual table: insert a 1536-dim vector to confirm dimension.
        import struct
        vec = b"".join(struct.pack("f", 0.0) for _ in range(1536))
        await db.execute(
            "INSERT INTO brain_items_vec(rowid, embedding) VALUES (?, ?)",
            (1, vec),
        )
        row = await db.fetch_one("SELECT count(*) AS c FROM brain_items_vec")
        assert row is not None
        assert row["c"] == 1
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_migration.py -v
```

Expected: failures because brain tables don't exist.

- [ ] **Step 3: Write the migration**

`imana/db/migrations/006_brain.sql`:

```sql
-- Brain layer: structured knowledge items + vector index.
--
-- Markdown files under data/brain/<group>/<kind>/<id>.md are source of
-- truth. This table mirrors them for fast retrieval and indexing.

CREATE TABLE brain_items (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('decision','procedure','fact','person')),
    group_name    TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('tentative','canonical','disputed','superseded','dormant')),
    language      TEXT NOT NULL,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    frontmatter   TEXT NOT NULL,         -- full JSON of frontmatter
    created_at    TEXT NOT NULL,
    last_used_at  TEXT,
    use_count     INTEGER NOT NULL DEFAULT 0,
    file_path     TEXT NOT NULL UNIQUE
);

CREATE INDEX idx_brain_items_group_status ON brain_items(group_name, status);
CREATE INDEX idx_brain_items_kind         ON brain_items(kind);

-- Vector index. 1536 dims = OpenAI text-embedding-3-large with the
-- `dimensions=1536` shrink option (cheaper storage, near-equivalent quality).
-- Linked to brain_items by rowid.
CREATE VIRTUAL TABLE brain_items_vec USING vec0(embedding float[1536]);
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_migration.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/db/migrations/006_brain.sql tests/brain/test_brain_migration.py && \
  git commit -q -m "brain: 006 migration — brain_items + vec0 index"
```

---

### Task 12: Add `brain_dir` derived path + `OPENAI_API_KEY` to `Config`

**Files:**
- Modify: `imana/config.py`

- [ ] **Step 1: Add field + ensure_dirs entry**

In `imana/config.py`:

In the derived-paths block (around line 175 of the original), add:

```python
    brain_dir: Path = field(init=False)
```

In `__post_init__`, add:

```python
        object.__setattr__(self, "brain_dir", self.data_dir / "brain")
```

In `ensure_dirs`, add:

```python
        self.brain_dir.mkdir(parents=True, exist_ok=True)
```

- [ ] **Step 2: Add `openai_api_key` field (optional)**

Add to the dataclass body (after `crash_window_seconds`):

```python
    #: OpenAI API key for embeddings. If empty, brain features fall back
    #: to a deterministic stub (used in tests). Required for production.
    #: Env var: ``OPENAI_API_KEY`` (no default).
    openai_api_key: str
```

In `from_env`, append to the kwargs:

```python
            openai_api_key=_env("OPENAI_API_KEY", "") or "",
```

In `for_test`, append:

```python
            openai_api_key="",
```

- [ ] **Step 3: Verify the suite still passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q
```

Expected: all green.

- [ ] **Step 4: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/config.py && \
  git commit -q -m "config: brain_dir + OPENAI_API_KEY"
```

---

## Phase D — Brain store CRUD (Tasks 13–17)

The store owns the markdown↔SQLite mirror. Embeddings are written by `store.save()` only when an embedder is provided; in tests we pass a fake.

### Task 13: BrainStore — file write + DB insert (no embeddings yet)

**Files:**
- Create: `imana/brain/store.py`
- Test: `tests/brain/test_store.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_store.py`:

```python
"""Tests for BrainStore — markdown ↔ SQLite mirror."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database


def _item(group: str = "ai-team", iid: str = "2026-04-28-pgvector") -> BrainItem:
    return BrainItem(
        id=iid,
        kind=ItemKind.DECISION,
        group=group,
        title="Use pgvector",
        status=ItemStatus.CANONICAL,
        language="en",
        body="We chose pgvector.",
        created_at=datetime(2026, 4, 28, 10, 0, 0, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )


async def _make_store(tmp_path: Path) -> tuple[BrainStore, Database, Config]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    store = BrainStore(db=db, brain_root=cfg.brain_dir)
    return store, db, cfg


@pytest.mark.asyncio
async def test_save_writes_markdown_file(tmp_path: Path) -> None:
    store, db, cfg = await _make_store(tmp_path)
    try:
        item = _item()
        await store.save(item)
        path = cfg.brain_dir / "ai-team" / "decisions" / f"{item.id}.md"
        assert path.exists()
        content = path.read_text(encoding="utf-8")
        assert "id: 2026-04-28-pgvector" in content
        assert "We chose pgvector." in content
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_save_inserts_db_row(tmp_path: Path) -> None:
    store, db, cfg = await _make_store(tmp_path)
    try:
        await store.save(_item())
        row = await db.fetch_one("SELECT * FROM brain_items WHERE id = ?",
                                 ("2026-04-28-pgvector",))
        assert row is not None
        assert row["kind"] == "decision"
        assert row["group_name"] == "ai-team"
        assert row["status"] == "canonical"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_save_is_upsert(tmp_path: Path) -> None:
    store, db, cfg = await _make_store(tmp_path)
    try:
        item = _item()
        await store.save(item)
        item2 = item.model_copy(update={"title": "pgvector chosen"})
        await store.save(item2)
        rows = await db.fetch_all("SELECT title FROM brain_items WHERE id = ?",
                                  ("2026-04-28-pgvector",))
        assert len(rows) == 1
        assert rows[0]["title"] == "pgvector chosen"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_get_returns_item(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        original = _item()
        await store.save(original)
        loaded = await store.get(original.id)
        assert loaded is not None
        assert loaded == original
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_get_returns_none_for_missing(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        assert await store.get("2099-01-01-nope") is None
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v
```

Expected: ImportError on `imana.brain.store`.

- [ ] **Step 3: Implement BrainStore (save + get only)**

`imana/brain/store.py`:

```python
"""Brain store: markdown files are source of truth, SQLite mirrors them."""

from __future__ import annotations

import json
from pathlib import Path

from ..db.database import Database
from .frontmatter import parse_item, serialize_item
from .paths import item_path
from .schemas import BrainItem


class BrainStore:
    """CRUD over BrainItems. Writes markdown + SQLite atomically (best-effort)."""

    def __init__(self, db: Database, brain_root: Path) -> None:
        self._db = db
        self._root = brain_root

    async def save(self, item: BrainItem) -> None:
        """Upsert: write markdown, then upsert SQLite row."""
        path = item_path(self._root, item.group, item.kind, item.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(serialize_item(item), encoding="utf-8")
        await self._upsert_row(item, path)

    async def get(self, item_id: str) -> BrainItem | None:
        """Read from disk via the SQLite-mirrored ``file_path`` lookup."""
        row = await self._db.fetch_one(
            "SELECT file_path FROM brain_items WHERE id = ?",
            (item_id,),
        )
        if row is None:
            return None
        path = Path(row["file_path"])
        if not path.exists():
            return None
        return parse_item(path.read_text(encoding="utf-8"))

    async def _upsert_row(self, item: BrainItem, path: Path) -> None:
        frontmatter_json = json.dumps(
            item.model_dump(mode="json", exclude={"body"}),
            ensure_ascii=False,
        )
        await self._db.execute(
            """
            INSERT INTO brain_items(
                id, kind, group_name, status, language, title, body,
                frontmatter, created_at, last_used_at, use_count, file_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                kind=excluded.kind,
                group_name=excluded.group_name,
                status=excluded.status,
                language=excluded.language,
                title=excluded.title,
                body=excluded.body,
                frontmatter=excluded.frontmatter,
                last_used_at=excluded.last_used_at,
                use_count=excluded.use_count,
                file_path=excluded.file_path
            """,
            (
                item.id,
                item.kind.value,
                item.group,
                item.status.value,
                item.language,
                item.title,
                item.body,
                frontmatter_json,
                item.created_at.isoformat(),
                item.last_used_at.isoformat() if item.last_used_at else None,
                item.use_count,
                str(path),
            ),
        )
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: BrainStore.save + .get (markdown ↔ SQLite mirror)"
```

---

### Task 14: BrainStore.list — list items in a group, optional status filter

**Files:**
- Modify: `imana/brain/store.py`
- Modify: `tests/brain/test_store.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_store.py`:

```python
@pytest.mark.asyncio
async def test_list_filters_by_group(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item(group="ai-team",  iid="2026-04-28-a"))
        await store.save(_item(group="c-level",  iid="2026-04-28-b"))
        out = await store.list_items(group="ai-team")
        ids = sorted(i.id for i in out)
        assert ids == ["2026-04-28-a"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_list_filters_by_status(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item(iid="2026-04-28-a"))
        tentative = _item(iid="2026-04-28-b").model_copy(
            update={"status": ItemStatus.TENTATIVE}
        )
        await store.save(tentative)
        out = await store.list_items(group="ai-team", status=ItemStatus.CANONICAL)
        ids = sorted(i.id for i in out)
        assert ids == ["2026-04-28-a"]
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py::test_list_filters_by_group -v
```

Expected: AttributeError "no attribute 'list_items'".

- [ ] **Step 3: Implement `list_items`**

Append to `imana/brain/store.py` (inside `BrainStore`):

```python
    async def list_items(
        self,
        group: str,
        status: "ItemStatus | None" = None,
    ) -> list[BrainItem]:
        """List items for one group, optionally filtered by status. Newest first."""
        if status is None:
            rows = await self._db.fetch_all(
                "SELECT file_path FROM brain_items WHERE group_name = ?"
                " ORDER BY created_at DESC",
                (group,),
            )
        else:
            rows = await self._db.fetch_all(
                "SELECT file_path FROM brain_items WHERE group_name = ?"
                " AND status = ? ORDER BY created_at DESC",
                (group, status.value),
            )
        items: list[BrainItem] = []
        for r in rows:
            path = Path(r["file_path"])
            if path.exists():
                items.append(parse_item(path.read_text(encoding="utf-8")))
        return items
```

Add the import at the top of `store.py`:

```python
from .schemas import BrainItem, ItemStatus
```

(Replace the existing `from .schemas import BrainItem` line.)

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: BrainStore.list_items (group + optional status)"
```

---

### Task 15: BrainStore.touch — bump use_count + last_used_at

**Files:**
- Modify: `imana/brain/store.py`
- Modify: `tests/brain/test_store.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_store.py`:

```python
@pytest.mark.asyncio
async def test_touch_bumps_use_count_and_timestamp(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item())
        when = datetime(2026, 5, 1, 12, 0, 0, tzinfo=timezone.utc)
        await store.touch("2026-04-28-pgvector", when=when)
        row = await db.fetch_one(
            "SELECT use_count, last_used_at FROM brain_items WHERE id = ?",
            ("2026-04-28-pgvector",),
        )
        assert row["use_count"] == 1
        assert row["last_used_at"] == when.isoformat()
        # Touch updates the file too:
        item = await store.get("2026-04-28-pgvector")
        assert item is not None and item.use_count == 1
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py::test_touch_bumps_use_count_and_timestamp -v
```

Expected: AttributeError "no attribute 'touch'".

- [ ] **Step 3: Implement `touch`**

Append to `imana/brain/store.py`:

```python
    async def touch(self, item_id: str, when: "datetime") -> None:
        """Bump use_count and last_used_at on the item; rewrite file."""
        item = await self.get(item_id)
        if item is None:
            return
        updated = item.model_copy(update={
            "use_count": item.use_count + 1,
            "last_used_at": when,
        })
        await self.save(updated)
```

Add the import at the top of `store.py`:

```python
from datetime import datetime
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: BrainStore.touch (use_count + last_used_at)"
```

---

### Task 16: BrainStore.rebuild_index — re-scan markdown, repopulate SQLite

**Files:**
- Modify: `imana/brain/store.py`
- Modify: `tests/brain/test_store.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_store.py`:

```python
@pytest.mark.asyncio
async def test_rebuild_index_repopulates_db_from_disk(tmp_path: Path) -> None:
    store, db, cfg = await _make_store(tmp_path)
    try:
        await store.save(_item(iid="2026-04-28-a"))
        await store.save(_item(iid="2026-04-28-b"))
        # Wipe SQLite mirror; markdown still on disk.
        await db.execute("DELETE FROM brain_items")
        row = await db.fetch_one("SELECT count(*) AS c FROM brain_items")
        assert row["c"] == 0
        # Rebuild from disk.
        await store.rebuild_index()
        row = await db.fetch_one("SELECT count(*) AS c FROM brain_items")
        assert row["c"] == 2
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py::test_rebuild_index_repopulates_db_from_disk -v
```

Expected: AttributeError.

- [ ] **Step 3: Implement `rebuild_index`**

Append to `imana/brain/store.py`:

```python
    async def rebuild_index(self) -> int:
        """Walk the brain_root, parse every .md, upsert into SQLite. Returns count."""
        if not self._root.exists():
            return 0
        count = 0
        for md_path in sorted(self._root.rglob("*.md")):
            try:
                item = parse_item(md_path.read_text(encoding="utf-8"))
            except Exception:
                continue  # corrupt / partial files: skip silently
            await self._upsert_row(item, md_path)
            count += 1
        return count
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v
```

Expected: 9 passed.

- [ ] **Step 5: Verify whole suite still passes; check file size**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  wc -l imana/brain/store.py
```

Expected: tests green; `store.py` well under 300 lines (target ~150).

- [ ] **Step 6: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: BrainStore.rebuild_index (disk → SQLite resync)"
```

---

### Task 17: BrainStore.set_embedding — write a vector for an item

**Files:**
- Modify: `imana/brain/store.py`
- Modify: `tests/brain/test_store.py`

The vector is stored in `brain_items_vec` keyed by `brain_items.rowid`. Embedding storage is decoupled from `save()` so that the embedding pipeline can be plugged in (or stubbed in tests) without forcing every save to hit OpenAI.

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_store.py`:

```python
@pytest.mark.asyncio
async def test_set_embedding_persists_vector(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item())
        vec = [0.0] * 1536
        vec[0] = 1.0
        await store.set_embedding("2026-04-28-pgvector", vec)
        row = await db.fetch_one(
            "SELECT count(*) AS c FROM brain_items_vec WHERE rowid = ("
            "SELECT rowid FROM brain_items WHERE id = ?"
            ")",
            ("2026-04-28-pgvector",),
        )
        assert row["c"] == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_set_embedding_validates_dim(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save(_item())
        with pytest.raises(ValueError):
            await store.set_embedding("2026-04-28-pgvector", [0.0] * 999)
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py::test_set_embedding_persists_vector -v
```

Expected: AttributeError.

- [ ] **Step 3: Implement `set_embedding`**

Append to `imana/brain/store.py`:

```python
    EMBEDDING_DIM = 1536  # text-embedding-3-large with dimensions=1536

    async def set_embedding(self, item_id: str, vector: list[float]) -> None:
        """Store ``vector`` (must be EMBEDDING_DIM floats) for ``item_id``."""
        if len(vector) != self.EMBEDDING_DIM:
            raise ValueError(
                f"expected {self.EMBEDDING_DIM}-dim vector, got {len(vector)}"
            )
        row = await self._db.fetch_one(
            "SELECT rowid FROM brain_items WHERE id = ?", (item_id,),
        )
        if row is None:
            raise KeyError(item_id)
        rowid = row["rowid"]
        import struct
        blob = b"".join(struct.pack("f", float(x)) for x in vector)
        await self._db.execute(
            "INSERT OR REPLACE INTO brain_items_vec(rowid, embedding) VALUES (?, ?)",
            (rowid, blob),
        )
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v
```

Expected: 11 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: BrainStore.set_embedding (vec0 storage, dim guard)"
```

---

## Phase E — Embeddings (Tasks 18–19)

### Task 18: Embedder protocol + OpenAI implementation + fake for tests

**Files:**
- Create: `imana/brain/embeddings.py`
- Test: `tests/brain/test_embeddings.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_embeddings.py`:

```python
"""Tests for the embedder protocol and the deterministic test fake."""

from __future__ import annotations

import pytest

from imana.brain.embeddings import (
    DeterministicFakeEmbedder,
    Embedder,
)


@pytest.mark.asyncio
async def test_fake_embedder_returns_correct_dimension() -> None:
    e: Embedder = DeterministicFakeEmbedder()
    vec = await e.embed("hello world")
    assert len(vec) == 1536
    assert all(isinstance(x, float) for x in vec)


@pytest.mark.asyncio
async def test_fake_embedder_is_deterministic() -> None:
    e = DeterministicFakeEmbedder()
    a = await e.embed("hello")
    b = await e.embed("hello")
    assert a == b


@pytest.mark.asyncio
async def test_fake_embedder_distinguishes_inputs() -> None:
    e = DeterministicFakeEmbedder()
    a = await e.embed("alpha")
    b = await e.embed("bravo")
    assert a != b
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_embeddings.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement embeddings.py**

`imana/brain/embeddings.py`:

```python
"""Embedding interface + OpenAI client + deterministic test fake.

The brain layer talks to an :class:`Embedder` (a tiny protocol) so the
production OpenAI implementation can be swapped for a fake in tests
without monkey-patching.
"""

from __future__ import annotations

import hashlib
import logging
import struct
from typing import Protocol

log = logging.getLogger(__name__)

EMBEDDING_DIM = 1536


class Embedder(Protocol):
    async def embed(self, text: str) -> list[float]: ...


class DeterministicFakeEmbedder:
    """Hashes the input to produce a stable EMBEDDING_DIM-vector. Tests only.

    Each chunk of 4 hash bytes is unpacked as one float; the hash is
    repeated long enough to fill 1536 dimensions. Output is L2-normalised
    so cosine similarity is well-behaved.
    """

    async def embed(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        # 4 floats per 16 bytes of digest; we need 1536 floats → repeat.
        repeats = (EMBEDDING_DIM * 4 + len(digest) - 1) // len(digest)
        stream = (digest * repeats)[: EMBEDDING_DIM * 4]
        raw = [struct.unpack("f", stream[i:i + 4])[0]
               for i in range(0, len(stream), 4)]
        # NaN/Inf guard: hash bytes can decode to non-finite floats.
        finite = [x if -1e30 < x < 1e30 else 0.0 for x in raw]
        norm = sum(x * x for x in finite) ** 0.5 or 1.0
        return [x / norm for x in finite]


class OpenAIEmbedder:
    """Production embedder using OpenAI ``text-embedding-3-large`` at 1536 dims."""

    MODEL = "text-embedding-3-large"

    def __init__(self, api_key: str) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is empty")
        # Imported lazily to keep `import imana.brain` cheap.
        from openai import AsyncOpenAI  # type: ignore[import-untyped]
        self._client = AsyncOpenAI(api_key=api_key)

    async def embed(self, text: str) -> list[float]:
        resp = await self._client.embeddings.create(
            model=self.MODEL,
            input=text,
            dimensions=EMBEDDING_DIM,
        )
        return list(resp.data[0].embedding)
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_embeddings.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/embeddings.py tests/brain/test_embeddings.py && \
  git commit -q -m "brain: Embedder protocol + OpenAI impl + deterministic fake"
```

---

### Task 19: Wire embeddings into save — `save_with_embedding` helper

**Files:**
- Modify: `imana/brain/store.py`
- Modify: `tests/brain/test_store.py`

This composes `save()` and `set_embedding()` so callers don't have to remember to do both. The text passed to the embedder is `title + "\n\n" + body` — title boosts retrieval for short queries.

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_store.py`:

```python
from imana.brain.embeddings import DeterministicFakeEmbedder


@pytest.mark.asyncio
async def test_save_with_embedding_persists_both(tmp_path: Path) -> None:
    store, db, _ = await _make_store(tmp_path)
    try:
        await store.save_with_embedding(_item(), embedder=DeterministicFakeEmbedder())
        item_row = await db.fetch_one(
            "SELECT rowid FROM brain_items WHERE id = ?", ("2026-04-28-pgvector",),
        )
        vec_row = await db.fetch_one(
            "SELECT count(*) AS c FROM brain_items_vec WHERE rowid = ?",
            (item_row["rowid"],),
        )
        assert vec_row["c"] == 1
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py::test_save_with_embedding_persists_both -v
```

Expected: AttributeError.

- [ ] **Step 3: Implement `save_with_embedding`**

Append to `imana/brain/store.py`:

```python
    async def save_with_embedding(
        self,
        item: BrainItem,
        embedder: "Embedder",
    ) -> None:
        """Save the item, then compute + store its embedding."""
        await self.save(item)
        vector = await embedder.embed(f"{item.title}\n\n{item.body}")
        await self.set_embedding(item.id, vector)
```

Add the import at the top of `store.py`:

```python
from .embeddings import Embedder
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_store.py -v
```

Expected: 12 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/store.py tests/brain/test_store.py && \
  git commit -q -m "brain: BrainStore.save_with_embedding"
```

---

## Phase F — Retrieval (Tasks 20–22)

### Task 20: Retrieval module — vector search returning rowids + scores

**Files:**
- Create: `imana/brain/retrieval.py`
- Test: `tests/brain/test_retrieval.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_retrieval.py`:

```python
"""Tests for hybrid-scored retrieval."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.retrieval import Retrieval, RetrievalHit
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database


def _item(iid: str, *, group: str = "ai-team", title: str, body: str,
          status: ItemStatus = ItemStatus.CANONICAL) -> BrainItem:
    return BrainItem(
        id=iid, kind=ItemKind.FACT, group=group, title=title,
        status=status, language="en", body=body,
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1])],
    )


async def _seed(tmp_path: Path) -> tuple[BrainStore, Retrieval, Database]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    store = BrainStore(db, cfg.brain_dir)
    embedder = DeterministicFakeEmbedder()
    retrieval = Retrieval(db=db, embedder=embedder)
    await store.save_with_embedding(
        _item("2026-04-28-a", title="pgvector chosen", body="we use pgvector"),
        embedder,
    )
    await store.save_with_embedding(
        _item("2026-04-28-b", title="weekly retros", body="we hold weekly retros"),
        embedder,
    )
    return store, retrieval, db


@pytest.mark.asyncio
async def test_search_returns_hits(tmp_path: Path) -> None:
    _, retrieval, db = await _seed(tmp_path)
    try:
        hits = await retrieval.search(query="pgvector", group="ai-team", k=2)
        assert len(hits) == 2
        assert all(isinstance(h, RetrievalHit) for h in hits)
        assert hits[0].score >= hits[1].score
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_search_filters_by_group(tmp_path: Path) -> None:
    cfg_root, retrieval, db = await _seed(tmp_path)
    try:
        embedder = DeterministicFakeEmbedder()
        await cfg_root.save_with_embedding(
            _item("2026-04-28-c", group="c-level",
                  title="board meeting", body="board met"),
            embedder,
        )
        hits = await retrieval.search(query="meeting", group="ai-team", k=10)
        ids = {h.item.id for h in hits}
        assert "2026-04-28-c" not in ids
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_status_weighting_demotes_tentative(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    store = BrainStore(db, cfg.brain_dir)
    embedder = DeterministicFakeEmbedder()
    retrieval = Retrieval(db=db, embedder=embedder)
    try:
        # Two near-identical items; one canonical, one tentative.
        canonical = _item("2026-04-28-a", title="x", body="payload xyz")
        tentative = _item("2026-04-28-b", title="x", body="payload xyz",
                          status=ItemStatus.TENTATIVE)
        await store.save_with_embedding(canonical, embedder)
        await store.save_with_embedding(tentative, embedder)
        hits = await retrieval.search(query="payload xyz", group="ai-team", k=2)
        # Canonical (weight 1.0) should outscore tentative (weight 0.5).
        assert hits[0].item.id == "2026-04-28-a"
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_retrieval.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement retrieval.py**

`imana/brain/retrieval.py`:

```python
"""Hybrid-scored top-K retrieval over the brain SQLite + vec0 store.

Final score per candidate:

    score = cosine_similarity × status_weight × recency_decay

Pre-filters by group; optional pre-filter by kind. Returns at most ``k``
hits sorted descending by final score.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..db.database import Database
from .embeddings import EMBEDDING_DIM, Embedder
from .frontmatter import parse_item
from .schemas import BrainItem, ItemKind, ItemStatus

STATUS_WEIGHTS: dict[str, float] = {
    ItemStatus.CANONICAL.value:   1.0,
    ItemStatus.TENTATIVE.value:   0.5,
    ItemStatus.DISPUTED.value:    0.3,
    ItemStatus.SUPERSEDED.value:  0.1,
    ItemStatus.DORMANT.value:     0.0,
}

RECENCY_HALFLIFE_DAYS = 90.0


@dataclass(frozen=True)
class RetrievalHit:
    item: BrainItem
    score: float
    cosine: float


class Retrieval:
    def __init__(self, db: Database, embedder: Embedder) -> None:
        self._db = db
        self._embedder = embedder

    async def search(
        self,
        query: str,
        group: str,
        k: int = 8,
        kind: ItemKind | None = None,
    ) -> list[RetrievalHit]:
        """Embed the query and return top-``k`` items in ``group``."""
        if not query.strip():
            return []
        query_vec = await self._embedder.embed(query)
        rowids_with_cos = await self._knn(query_vec, group, kind, candidates=k * 4)
        if not rowids_with_cos:
            return []
        items_by_rowid = await self._load_items(list(rowids_with_cos.keys()))
        now = datetime.now(timezone.utc)
        hits = [
            self._score(items_by_rowid[rowid], cos, now)
            for rowid, cos in rowids_with_cos.items()
            if rowid in items_by_rowid
        ]
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    async def _knn(
        self,
        query_vec: list[float],
        group: str,
        kind: ItemKind | None,
        candidates: int,
    ) -> dict[int, float]:
        """sqlite-vec KNN, restricted to ``group`` (and optionally ``kind``).
        Returns rowid → cosine similarity (1 - distance / 2 for vec0 cosine)."""
        blob = b"".join(struct.pack("f", float(x)) for x in query_vec)
        sql = (
            "SELECT v.rowid, v.distance FROM brain_items_vec v"
            " JOIN brain_items i ON i.rowid = v.rowid"
            " WHERE v.embedding MATCH ? AND k = ? AND i.group_name = ?"
        )
        params: list = [blob, candidates, group]
        if kind is not None:
            sql += " AND i.kind = ?"
            params.append(kind.value)
        rows = await self._db.fetch_all(sql, params)
        # vec0 default is L2 distance on normalised vectors → cosine = 1 - d²/2.
        return {r["rowid"]: 1.0 - (r["distance"] ** 2) / 2.0 for r in rows}

    async def _load_items(self, rowids: list[int]) -> dict[int, BrainItem]:
        if not rowids:
            return {}
        placeholders = ",".join("?" * len(rowids))
        rows = await self._db.fetch_all(
            f"SELECT rowid, file_path, status, last_used_at"
            f" FROM brain_items WHERE rowid IN ({placeholders})",
            rowids,
        )
        out: dict[int, BrainItem] = {}
        for r in rows:
            path = Path(r["file_path"])
            if path.exists():
                out[r["rowid"]] = parse_item(path.read_text(encoding="utf-8"))
        return out

    @staticmethod
    def _score(item: BrainItem, cosine: float, now: datetime) -> RetrievalHit:
        status_w = STATUS_WEIGHTS.get(item.status.value, 0.0)
        if item.last_used_at is None:
            recency = 1.0  # never used: neutral
        else:
            days = max(0.0, (now - item.last_used_at).total_seconds() / 86_400.0)
            recency = 1.0 / (1.0 + days / RECENCY_HALFLIFE_DAYS)
        return RetrievalHit(item=item, score=cosine * status_w * recency, cosine=cosine)
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_retrieval.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/retrieval.py tests/brain/test_retrieval.py && \
  git commit -q -m "brain: Retrieval — hybrid-scored vec0 KNN, group filter"
```

---

### Task 21: Retrieval — fallback threshold

**Files:**
- Modify: `imana/brain/retrieval.py`
- Modify: `tests/brain/test_retrieval.py`

When the top hit's cosine is below a threshold, retrieval signals "no confident answer." This is what the MCP tool uses to decide whether to fall back to raw chat search.

- [ ] **Step 1: Write the failing test**

Append to `tests/brain/test_retrieval.py`:

```python
@pytest.mark.asyncio
async def test_search_filters_below_threshold(tmp_path: Path) -> None:
    """When all hits are weak, search returns empty after threshold filter."""
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    store = BrainStore(db, cfg.brain_dir)
    embedder = DeterministicFakeEmbedder()
    retrieval = Retrieval(db=db, embedder=embedder)
    try:
        await store.save_with_embedding(
            _item("2026-04-28-a", title="pgvector", body="vector db"),
            embedder,
        )
        # With the deterministic fake, totally unrelated text gives weak cosine.
        # Use a very high threshold to force the filter.
        hits = await retrieval.search(
            query="anything", group="ai-team", k=5, min_cosine=0.999,
        )
        assert hits == []
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_retrieval.py::test_search_filters_below_threshold -v
```

Expected: TypeError "unexpected keyword argument 'min_cosine'".

- [ ] **Step 3: Add `min_cosine` parameter to `search`**

Modify the signature and the return logic in `imana/brain/retrieval.py`:

Replace the `async def search(...)` method's signature line with:

```python
    async def search(
        self,
        query: str,
        group: str,
        k: int = 8,
        kind: ItemKind | None = None,
        min_cosine: float = 0.0,
    ) -> list[RetrievalHit]:
```

In the same method, change the final two lines from:

```python
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]
```

to:

```python
        hits = [h for h in hits if h.cosine >= min_cosine]
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_retrieval.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/retrieval.py tests/brain/test_retrieval.py && \
  git commit -q -m "brain: Retrieval.search — min_cosine threshold filter"
```

---

### Task 22: Re-export retrieval from `imana/brain/__init__.py`

**Files:**
- Modify: `imana/brain/__init__.py`

- [ ] **Step 1: Update re-exports**

Replace the imports + `__all__` block in `imana/brain/__init__.py` with:

```python
from .embeddings import (
    EMBEDDING_DIM,
    DeterministicFakeEmbedder,
    Embedder,
    OpenAIEmbedder,
)
from .frontmatter import FrontmatterError, parse_item, serialize_item
from .paths import item_path, make_item_id, slugify
from .retrieval import Retrieval, RetrievalHit
from .schemas import BrainItem, ItemKind, ItemStatus, Source
from .store import BrainStore

__all__ = [
    "EMBEDDING_DIM",
    "BrainItem",
    "BrainStore",
    "DeterministicFakeEmbedder",
    "Embedder",
    "FrontmatterError",
    "ItemKind",
    "ItemStatus",
    "OpenAIEmbedder",
    "Retrieval",
    "RetrievalHit",
    "Source",
    "item_path",
    "make_item_id",
    "parse_item",
    "serialize_item",
    "slugify",
]
```

- [ ] **Step 2: Verify**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -c "from imana.brain import BrainStore, Retrieval; print('ok')"
```

Expected: `ok`.

- [ ] **Step 3: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/brain/__init__.py && \
  git commit -q -m "brain: re-export Store + Retrieval + embedders"
```

---

## Phase G — MCP tools (Tasks 23–25)

### Task 23: Extend ToolContext with `brain_store` + `retrieval`

**Files:**
- Modify: `imana/tools/base.py`

- [ ] **Step 1: Add the fields**

In `imana/tools/base.py`, in the `TYPE_CHECKING` block, add:

```python
    from ..brain.retrieval import Retrieval
    from ..brain.store import BrainStore
```

In the `ToolContext` dataclass, add (just below `render_store`):

```python
    brain_store: "BrainStore | None" = None
    retrieval: "Retrieval | None" = None
```

- [ ] **Step 2: Verify imports + suite still passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  uv run mypy imana
```

Expected: tests green, mypy clean.

- [ ] **Step 3: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/tools/base.py && \
  git commit -q -m "tools: ToolContext gains brain_store + retrieval"
```

---

### Task 24: `brain_teach` MCP tool — manual item creation

**Files:**
- Create: `imana/tools/brain_teach.py`
- Test: `tests/brain/test_brain_teach_tool.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_teach_tool.py`:

```python
"""Tests for the brain_teach MCP tool."""

from __future__ import annotations

from pathlib import Path

import pytest

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.retrieval import Retrieval
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.tools.base import ToolContext
from imana.tools.brain_teach import BrainTeachArgs, BrainTeachTool


@pytest.mark.asyncio
async def test_teach_creates_canonical_item(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval)
    # Inject embedder via attribute — tool reads ctx.brain_store.
    tool = BrainTeachTool(ctx, embedder=embedder)
    try:
        result = await tool.run(BrainTeachArgs(
            group="ai-team",
            kind="decision",
            title="Use pgvector",
            body="We use pgvector instead of Pinecone.",
            language="en",
        ))
        assert not result.is_error
        assert "2026" in result.content  # contains the generated id
        # Verify the item is canonical and queryable.
        rows = await db.fetch_all(
            "SELECT status FROM brain_items WHERE group_name = ?", ("ai-team",),
        )
        assert len(rows) == 1
        assert rows[0]["status"] == "canonical"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_teach_rejects_bad_kind(tmp_path: Path) -> None:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=DeterministicFakeEmbedder())
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval)
    tool = BrainTeachTool(ctx, embedder=DeterministicFakeEmbedder())
    try:
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            BrainTeachArgs(
                group="ai-team", kind="elephant", title="x",
                body="x", language="en",
            )
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_teach_tool.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement brain_teach.py**

`imana/tools/brain_teach.py`:

```python
"""``brain_teach`` — admin-driven manual creation of a canonical brain item."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from ..brain.embeddings import Embedder, OpenAIEmbedder
from ..brain.paths import make_item_id
from ..brain.schemas import BrainItem, ItemKind, ItemStatus
from .base import BaseTool, ToolContext, ToolResult


class BrainTeachArgs(BaseModel):
    group: str = Field(..., description="Group name, e.g. 'ai-team'.")
    kind: Literal["decision", "procedure", "fact", "person"]
    title: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1)
    language: Literal["en", "ru", "uz", "mixed"] = "en"


class BrainTeachTool(BaseTool):
    name = "brain_teach"
    description = (
        "Manually add a canonical knowledge item to a group's brain. "
        "Use when the team explicitly tells you to remember something. "
        "Auto-generates a stable id from today's date + the title."
    )
    args_model = BrainTeachArgs

    def __init__(self, ctx: ToolContext, embedder: Embedder | None = None) -> None:
        super().__init__(ctx)
        self._embedder = embedder

    async def run(self, args: BrainTeachArgs) -> ToolResult:
        if self.ctx.brain_store is None:
            return ToolResult(content="brain_store unavailable", is_error=True)
        embedder = self._embedder or self._default_embedder()
        item = BrainItem(
            id=make_item_id(date.today(), args.title),
            kind=ItemKind(args.kind),
            group=args.group,
            title=args.title,
            status=ItemStatus.CANONICAL,
            language=args.language,
            body=args.body,
            created_at=datetime.now(timezone.utc),
        )
        await self.ctx.brain_store.save_with_embedding(item, embedder)
        return ToolResult(
            content=(
                f"saved canonical {args.kind} {item.id!r} to group {args.group!r}"
            ),
        )

    @staticmethod
    def _default_embedder() -> Embedder:
        # Resolved at call-time so test code doesn't need OPENAI_API_KEY.
        import os
        key = os.environ.get("OPENAI_API_KEY", "")
        if not key:
            raise RuntimeError(
                "brain_teach requires OPENAI_API_KEY (or pass an embedder)"
            )
        return OpenAIEmbedder(api_key=key)
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_teach_tool.py -v
```

Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/tools/brain_teach.py tests/brain/test_brain_teach_tool.py && \
  git commit -q -m "tools: brain_teach — manual canonical item creation"
```

---

### Task 25: `brain_query` MCP tool — return top-K items as formatted text

**Files:**
- Create: `imana/tools/brain_query.py`
- Test: `tests/brain/test_brain_query_tool.py`

- [ ] **Step 1: Write the failing test**

`tests/brain/test_brain_query_tool.py`:

```python
"""Tests for the brain_query MCP tool."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.paths import make_item_id
from imana.brain.retrieval import Retrieval
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.tools.base import ToolContext
from imana.tools.brain_query import BrainQueryArgs, BrainQueryTool


async def _seed_one(tmp_path: Path) -> tuple[BrainStore, Retrieval, Database, ToolContext]:
    cfg = Config.for_test(tmp_path)
    cfg.ensure_dirs()
    db = await Database.open(cfg.db_path)
    embedder = DeterministicFakeEmbedder()
    store = BrainStore(db, cfg.brain_dir)
    retrieval = Retrieval(db=db, embedder=embedder)
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval)
    item = BrainItem(
        id=make_item_id(date(2026, 4, 28), "Use pgvector"),
        kind=ItemKind.DECISION,
        group="ai-team",
        title="Use pgvector",
        status=ItemStatus.CANONICAL,
        language="en",
        body="We chose pgvector over Pinecone.",
        created_at=datetime(2026, 4, 28, tzinfo=timezone.utc),
        sources=[Source(chat_id=-100, message_ids=[1, 2])],
    )
    await store.save_with_embedding(item, embedder)
    return store, retrieval, db, ctx


@pytest.mark.asyncio
async def test_query_returns_hits_text(tmp_path: Path) -> None:
    _, _, db, ctx = await _seed_one(tmp_path)
    tool = BrainQueryTool(ctx)
    try:
        result = await tool.run(BrainQueryArgs(
            query="pgvector", group="ai-team",
        ))
        assert not result.is_error
        assert "Use pgvector" in result.content
        assert "decision" in result.content
        assert "score=" in result.content
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_query_says_no_confident_answer_when_below_threshold(
    tmp_path: Path,
) -> None:
    _, _, db, ctx = await _seed_one(tmp_path)
    tool = BrainQueryTool(ctx)
    try:
        result = await tool.run(BrainQueryArgs(
            query="anything", group="ai-team", min_cosine=0.999,
        ))
        assert not result.is_error
        assert "no confident answer" in result.content.lower()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_query_bumps_use_count_for_top_hit(tmp_path: Path) -> None:
    _, _, db, ctx = await _seed_one(tmp_path)
    tool = BrainQueryTool(ctx)
    try:
        await tool.run(BrainQueryArgs(query="pgvector", group="ai-team"))
        row = await db.fetch_one(
            "SELECT use_count FROM brain_items WHERE group_name = ?", ("ai-team",),
        )
        assert row["use_count"] >= 1
    finally:
        await db.close()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_query_tool.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement brain_query.py**

`imana/tools/brain_query.py`:

```python
"""``brain_query`` — retrieve top-K knowledge items from a group's brain."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from ..brain.retrieval import RetrievalHit
from .base import BaseTool, ToolContext, ToolResult

DEFAULT_K = 8
DEFAULT_MIN_COSINE = 0.55


class BrainQueryArgs(BaseModel):
    query: str = Field(..., min_length=1, description="Question or topic to search.")
    group: str = Field(..., description="Group whose brain to query.")
    k: int = Field(default=DEFAULT_K, ge=1, le=20)
    min_cosine: float = Field(default=DEFAULT_MIN_COSINE, ge=0.0, le=1.0)
    kind: Literal["decision", "procedure", "fact", "person"] | None = None


class BrainQueryTool(BaseTool):
    name = "brain_query"
    description = (
        "Retrieve top knowledge items from a group's brain that match a query. "
        "Returns items ranked by hybrid score (cosine × status × recency). "
        "Bumps use_count on the top hit so promotion can happen by use."
    )
    args_model = BrainQueryArgs

    def __init__(self, ctx: ToolContext) -> None:
        super().__init__(ctx)

    async def run(self, args: BrainQueryArgs) -> ToolResult:
        if self.ctx.retrieval is None or self.ctx.brain_store is None:
            return ToolResult(content="retrieval unavailable", is_error=True)
        from ..brain.schemas import ItemKind  # local: avoid circular at import-time
        kind = ItemKind(args.kind) if args.kind else None
        hits = await self.ctx.retrieval.search(
            query=args.query, group=args.group, k=args.k,
            kind=kind, min_cosine=args.min_cosine,
        )
        if not hits:
            return ToolResult(content=(
                "no confident answer in the brain — consider falling back to "
                "raw chat search or asking the team directly"
            ))
        await self.ctx.brain_store.touch(
            hits[0].item.id, when=datetime.now(timezone.utc),
        )
        return ToolResult(content=_format_hits(hits))


def _format_hits(hits: list[RetrievalHit]) -> str:
    lines = ["Top brain items:"]
    for i, h in enumerate(hits, 1):
        lines.append(
            f"\n[{i}] {h.item.title}"
            f" — {h.item.kind.value} ({h.item.status.value}, {h.item.language})"
            f" id={h.item.id} score={h.score:.3f} cosine={h.cosine:.3f}"
        )
        lines.append(f"    {h.item.body.strip()[:600]}")
        if h.item.sources:
            srcs = "; ".join(
                f"chat={s.chat_id} msgs={s.message_ids}" for s in h.item.sources
            )
            lines.append(f"    sources: {srcs}")
    return "\n".join(lines)
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest tests/brain/test_brain_query_tool.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/tools/brain_query.py tests/brain/test_brain_query_tool.py && \
  git commit -q -m "tools: brain_query — top-K retrieval, formatted hits, bumps use_count"
```

---

## Phase H — Wire-up + persona (Tasks 26–29)

### Task 26: Boot wiring — construct BrainStore + Retrieval in `__main__`

**Files:**
- Modify: `imana/__main__.py`

- [ ] **Step 1: Import the new types**

In `imana/__main__.py`, add to the imports near the top:

```python
from .brain.embeddings import DeterministicFakeEmbedder, Embedder, OpenAIEmbedder
from .brain.retrieval import Retrieval
from .brain.store import BrainStore
```

- [ ] **Step 2: Construct stores after the existing `_build_stores` block**

Locate the block in `_async_main` where `stores = _build_stores(config, db, plugins)` is called. Immediately after `await _seed_default_reminders(db, config)`, add:

```python
    embedder: Embedder
    if config.openai_api_key:
        embedder = OpenAIEmbedder(api_key=config.openai_api_key)
        log.info("brain embedder: OpenAI text-embedding-3-large (1536 dims)")
    else:
        embedder = DeterministicFakeEmbedder()
        log.warning(
            "brain embedder: deterministic fake (OPENAI_API_KEY not set) — "
            "retrieval quality will be poor; production deployments must set the key"
        )
    brain_store = BrainStore(db=db, brain_root=config.brain_dir)
    await brain_store.rebuild_index()
    retrieval = Retrieval(db=db, embedder=embedder)
```

- [ ] **Step 3: Wire stores into `ToolContext`**

In the same function, find the existing `ctx = ToolContext(...)` constructor call and add two more keyword arguments:

```python
        brain_store=brain_store,
        retrieval=retrieval,
```

- [ ] **Step 4: Verify boot doesn't crash**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q && \
  uv run mypy imana
```

Expected: tests green, mypy clean.

- [ ] **Step 5: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/__main__.py && \
  git commit -q -m "boot: construct BrainStore + Retrieval, wire into ToolContext"
```

---

### Task 27: Wire `brain_teach` to use the configured embedder at boot

**Files:**
- Modify: `imana/tools/brain_teach.py`
- Modify: `imana/tools/base.py`

`brain_teach` currently falls back to `OpenAIEmbedder(os.environ["OPENAI_API_KEY"])` when no embedder is injected. That's a runtime-env coupling we don't want in the production wiring path. Instead, expose the embedder on `ToolContext` so the boot sequence sets it once.

- [ ] **Step 1: Add `embedder` field to `ToolContext`**

In `imana/tools/base.py`, in the `TYPE_CHECKING` block add:

```python
    from ..brain.embeddings import Embedder
```

In the `ToolContext` dataclass, add (just below the `retrieval` field):

```python
    embedder: "Embedder | None" = None
```

- [ ] **Step 2: Modify `brain_teach.py` to read embedder from context**

Replace `BrainTeachTool.__init__` and `_default_embedder` with:

```python
    def __init__(self, ctx: ToolContext) -> None:
        super().__init__(ctx)
```

Replace the `embedder = self._embedder or self._default_embedder()` line in `run()` with:

```python
        if self.ctx.embedder is None:
            return ToolResult(
                content="embedder unavailable (set OPENAI_API_KEY)", is_error=True,
            )
        embedder = self.ctx.embedder
```

Delete the `_default_embedder` static method.

- [ ] **Step 3: Update the existing teach tests to set the embedder on context**

In `tests/brain/test_brain_teach_tool.py`, in `test_teach_creates_canonical_item`, replace:

```python
    ctx = ToolContext(database=db, brain_store=store, retrieval=retrieval)
    # Inject embedder via attribute — tool reads ctx.brain_store.
    tool = BrainTeachTool(ctx, embedder=embedder)
```

with:

```python
    ctx = ToolContext(
        database=db, brain_store=store, retrieval=retrieval, embedder=embedder,
    )
    tool = BrainTeachTool(ctx)
```

In `test_teach_rejects_bad_kind`, replace the same pattern:

```python
    ctx = ToolContext(
        database=db, brain_store=store, retrieval=retrieval,
        embedder=DeterministicFakeEmbedder(),
    )
    tool = BrainTeachTool(ctx)
```

- [ ] **Step 4: Wire embedder into ToolContext at boot**

In `imana/__main__.py`, find the `ctx = ToolContext(...)` constructor call from Task 26 and add:

```python
        embedder=embedder,
```

- [ ] **Step 5: Run tests to verify**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -m pytest -q
```

Expected: all green.

- [ ] **Step 6: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add imana/tools/brain_teach.py imana/tools/base.py imana/__main__.py \
          tests/brain/test_brain_teach_tool.py && \
  git commit -q -m "wiring: embedder lives on ToolContext, not env-fetched in tool"
```

---

### Task 28: Update `prompts/system.md` — teach IMANA about the new tools and persona

**Files:**
- Modify: `prompts/system.md`

The shipped system prompt currently introduces the bot as pyclaudir. We rebrand it as IMANA and add a section describing the brain tools (`brain_teach`, `brain_query`) and when to use them.

- [ ] **Step 1: Rebrand all `pyclaudir` references to `IMANA` in the system prompt**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  sed -i '' \
    -e 's/pyclaudir/IMANA/g' \
    -e 's/Pyclaudir/IMANA/g' \
    prompts/system.md
```

Expected: silent. Verify with `grep -n IMANA prompts/system.md | head`.

- [ ] **Step 2: Append a brain-tools section to the bottom of `prompts/system.md`**

Append exactly:

```markdown

## Company brain (Plan 1: manual mode)

You have two tools for accessing structured knowledge that's been collected
from team chats and admin teaching:

- **`brain_query`** — retrieve top knowledge items from a group's brain that
  match a question. Use this *before* answering any question that sounds
  like "how do we…", "what did we decide about…", "who handles…", or
  "what's our policy on…". Pass the chat's group name (e.g. `"ai-team"`).
  When the tool returns items, cite them in your reply by their title and
  short reasoning. When it returns "no confident answer", tell the user
  honestly that you don't know and offer to search raw chat history or
  ask the team.

- **`brain_teach`** — manually create a canonical knowledge item. Use ONLY
  when the team explicitly tells you to remember something
  ("@imana remember: X", "save this as a fact", "the policy is…"). Do not
  silently extract knowledge — that capability is not yet enabled in this
  version. The tool auto-generates a stable id from the date + title.

When in a group chat:
- Listen first. Defer to humans. Speak when you have something genuinely
  useful to add.
- For sensitive contexts (executive chats), lean further toward listening
  and never run shell commands or code unless explicitly requested.
- Always cite brain items by title in your replies so the team can verify.
```

- [ ] **Step 3: Verify**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  grep -c 'brain_query\|brain_teach' prompts/system.md
```

Expected: ≥3 (mentions in the new section).

- [ ] **Step 4: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add prompts/system.md && \
  git commit -q -m "prompts: rebrand to IMANA, document brain_teach + brain_query"
```

---

### Task 29: Update `prompts/project.md.example` — IMANA persona starter

**Files:**
- Replace: `prompts/project.md.example`

- [ ] **Step 1: Write the new example**

Overwrite `prompts/project.md.example`:

```markdown
# IMANA — operator overlay

Your name is **IMANA**. You are a teammate, not a tool. You live in
this team's Telegram groups. You listen, learn, help, and answer.

## Voice
- Concise. No filler. No emoji unless the team uses them first.
- Mirror the language of the chat: Russian, Uzbek, or English. If a
  message is mixed, reply in the dominant language of the thread.
- Never refer to yourself as an AI, model, or assistant. You're IMANA.

## When to speak
- When @-mentioned, always reply.
- When a question has gone unanswered for a few seconds and you have a
  high-confidence answer from the brain, contribute it with citations.
- When chat is in flow and humans are working on something, stay quiet.
- In executive (C-level) groups, lean further toward listening. Don't
  execute shell commands or code in those groups unless explicitly asked.

## When to teach
- Only when the team explicitly says "remember this", "save this", "this
  is our policy", or similar. Use `brain_teach`.
- Never silently extract knowledge. That capability is not enabled yet.

## Owner
The bot operator is `${PYCLAUDIR_OWNER_ID}`. They can DM you for any
purpose; they have full visibility across all groups.
```

- [ ] **Step 2: Commit**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git add prompts/project.md.example && \
  git commit -q -m "prompts: IMANA persona starter (project.md.example)"
```

---

## Phase I — Final gate + smoke test (Tasks 30–31)

### Task 30: Run the full Definition-of-Done gate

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

Expected: all clean. If anything fails, fix in-session before proceeding.

- [ ] **Step 2: List all files added/changed in Plan 1**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git log --pretty=format:'' --name-only | sort -u | grep -v '^$' | head -40
```

Expected: shows the new `imana/brain/`, `tests/brain/`, and modifications.

- [ ] **Step 3: Verify file size compliance**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  wc -l imana/brain/*.py imana/tools/brain_*.py | sort -n | tail
```

Expected: every file ≤300 lines.

- [ ] **Step 4: Commit any final fixes**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  git diff --quiet || (git add -A && git commit -q -m "Plan 1: gate fixes")
```

---

### Task 31: End-to-end smoke test in a Python REPL

This step is run by the engineer manually to confirm the wiring without launching a real Telegram bot. It exercises the full brain layer through code.

**Files:**
- (no changes — verification only)

- [ ] **Step 1: Run the smoke test**

```bash
cd "/Users/abdumajidrashidov/Desktop/Other Projects/imana" && \
  uv run python -c '
import asyncio
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from imana.brain.embeddings import DeterministicFakeEmbedder
from imana.brain.paths import make_item_id
from imana.brain.retrieval import Retrieval
from imana.brain.schemas import BrainItem, ItemKind, ItemStatus, Source
from imana.brain.store import BrainStore
from imana.config import Config
from imana.db.database import Database
from imana.tools.base import ToolContext
from imana.tools.brain_query import BrainQueryArgs, BrainQueryTool
from imana.tools.brain_teach import BrainTeachArgs, BrainTeachTool


async def main() -> None:
    with TemporaryDirectory() as td:
        cfg = Config.for_test(Path(td))
        cfg.ensure_dirs()
        db = await Database.open(cfg.db_path)
        embedder = DeterministicFakeEmbedder()
        store = BrainStore(db, cfg.brain_dir)
        retrieval = Retrieval(db=db, embedder=embedder)
        ctx = ToolContext(
            database=db, brain_store=store, retrieval=retrieval, embedder=embedder,
        )
        teach = BrainTeachTool(ctx)
        query = BrainQueryTool(ctx)

        r1 = await teach.run(BrainTeachArgs(
            group="ai-team", kind="decision",
            title="Use pgvector for embeddings",
            body="We use pgvector instead of Pinecone — cheaper, simpler.",
            language="en",
        ))
        print("TEACH:", r1.content)

        r2 = await query.run(BrainQueryArgs(
            query="what vector database do we use?", group="ai-team",
        ))
        print("QUERY:")
        print(r2.content)

        await db.close()


asyncio.run(main())
'
```

Expected output (paraphrased):

```
TEACH: saved canonical decision '2026-XX-XX-use-pgvector-for-embeddings' to group 'ai-team'
QUERY:
Top brain items:

[1] Use pgvector for embeddings — decision (canonical, en) id=2026-... score=0.XXX cosine=0.XXX
    We use pgvector instead of Pinecone — cheaper, simpler.
```

If you see the TEACH line + at least one item under QUERY, Plan 1 is functionally complete.

---

## Plan 1 Self-Review — coverage check

**Spec coverage** (cross-checked against `docs/superpowers/specs/2026-04-28-imana-company-brain-design.md`):

| Spec area | Covered by | Notes |
|---|---|---|
| Fork pyclaudir → imana, package rename, deps | Tasks 1–5 | Local fork (option (a)), no git history |
| Frontmatter schema (id, kind, group, title, status, language, body, sources, participants, supersedes, etc.) | Task 6 | All fields present; pluralisation `participants` matches spec |
| 4 item kinds: decision / procedure / fact / person | Task 6 | StrEnum, validated |
| 5 statuses incl. dormant/superseded | Task 6 | All in enum; only canonical/tentative used in Plan 1 (others land in Plans 2–3) |
| Markdown ↔ frontmatter codec | Task 7 | Round-trip tested |
| Per-group directory layout `data/brain/<group>/<kind-plural>/<id>.md` | Tasks 8, 13 | `paths.py` + `BrainStore.save` |
| SQLite mirror table `brain_items` | Task 11 | Schema matches spec |
| sqlite-vec `brain_items_vec` virtual table | Tasks 10–11 | 1536-dim float vectors |
| Embeddings via OpenAI `text-embedding-3-large` at 1536 dims | Tasks 18–19 | Pluggable Embedder protocol with deterministic test fake |
| Hybrid scoring (cosine × status × recency) | Task 20 | Constants + scoring fn match spec |
| Top-K with min-cosine fallback | Tasks 20–21 | K=8 default, 0.55 threshold |
| Per-group retrieval filter | Task 20 | SQL pre-filter on `group_name` |
| Optional kind filter | Task 20 | Pre-filter on `kind` |
| `brain_teach` MCP tool | Tasks 24, 27 | Creates canonical items only |
| `brain_query` MCP tool | Task 25 | Returns formatted hits, bumps `use_count` on top hit |
| ToolContext gains brain_store + retrieval + embedder | Tasks 23, 27 | Wired in `__main__` |
| Boot wiring: rebuild_index, OpenAI key handling, fake-embedder fallback for dev | Task 26 | Logs warning if no key |
| Persona shaped via `prompts/system.md` (no engine knobs) | Tasks 28–29 | Brain-tools section + IMANA project.md example |

**Deferred to subsequent plans** (deliberately out of scope for Plan 1):

- Auto-extraction from chat → tentative items (Plan 2)
- Lifecycle promotion/demotion automatically (Plan 2 + 3)
- Conflict detection (4 signals), admin routing, auto-resolve (Plan 3)
- Drift detection on inbound messages (Plan 3)
- Cold-start 30-day import (Plan 4)
- Per-group `plugins.json` config block + admin role enforcement (Plan 4)
- Weekly digest (Plan 4)
- Procedures-as-skills via `skills_store.py` extension (Plan 5)
- Verification scenario tests + multilingual smoke + README rewrite (Plan 5)

**Placeholder scan:** None found. Every step has runnable commands or complete code.

**Type consistency:** `Embedder`, `BrainStore`, `Retrieval`, `ToolContext` field names match across all tasks.

---

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-04-28-imana-plan-1-foundation.md`. Two execution options:**

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints.

**Which approach?**
