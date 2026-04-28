# IMANA — Company Brain for IMAN

**Status:** Design (v1)
**Date:** 2026-04-28
**Owner:** Abdumajid (abdumajid.r@iman.uz)

---

## Context

YC's RFS lists "Company Brain" as an open opportunity: a system that extracts knowledge from fragmented sources (chat, email, tickets, code), structures it, and emits *executable skills files* for AI agents. YC's framing: *"a living map of how a company works"* — explicitly transcends search and document chatbots.

IMAN is an Uzbekistan-based company with many Telegram groups, one per department/team. Most decision-making and coordination happens in those chats. Today, knowledge is lost: decisions made three weeks ago get re-litigated, new hires take months to learn how things actually work, executive context never reaches teams, and team context never reaches executives.

Pyclaudir already provides the substrate for the brain layer: a Telegram bot powered by the `claude` CLI subprocess, plus markdown memory, an Agent-Skills-spec skill loader, and a self-reflection loop that promotes durable rules with owner approval. The personal-assistant features are mature.

**IMANA** is a fork of pyclaudir, productized as a team-in-Telegram brain. The name is feminine and references IMAN. v1 ships to two IMAN groups — AI team first, then C-level — over ~6 weeks. Engineering integration is deferred.

---

## Scope

### In v1
- Per-group structured knowledge layer (markdown + SQLite index).
- Nightly silent extraction from group chat → tentative items.
- Promotion through use (chat-as-validator); admin-routed conflict resolution.
- Drift detection on inbound chat.
- Multilingual extraction and retrieval (Russian / Uzbek / English).
- Procedures double as Agent-Skills-spec `SKILL.md` files (executable by any connected agent).
- DM access for group members: union of their groups + personal-memory namespace.
- Operator + group-admin + member roles.
- Cold-start via 30-day chat-history import.
- IMANA participates conversationally in group chats — answers, helps build, behaves as a teammate. Behavior shaped by `prompts/system.md`, not engine knobs.

### Deferred to v2 / later
- Cross-group queries beyond membership union (no routed/approval-gated cross-group access).
- Engineering-team integration (GitHub / Jira / PagerDuty ingestion).
- Customer-facing surfaces (web UI, Slack).
- Multi-tenant SaaS (one deployment per company in v1).
- Fine-grained per-item ACLs within a group.
- Per-user analytics dashboards.

---

## Architecture

```
        Telegram
            │
   ┌────────▼─────────┐
   │  Dispatcher      │  (existing pyclaudir, extended for multi-group)
   │  — persists msg  │
   │  — access check  │
   └────────┬─────────┘
            │
   ┌────────▼─────────┐         ┌────────────────────┐
   │  Engine          │◀────────│  Reminder loop     │
   │  (one-turn)      │         │  Nightly extractor │
   └────────┬─────────┘         │  Drift detector    │
            │                   └────────┬───────────┘
   ┌────────▼─────────┐                  │
   │  CcWorker        │                  │
   │  (claude CLI)    │                  │
   └────────┬─────────┘                  │
            │ MCP                        │
   ┌────────▼─────────┐         ┌────────▼───────────┐
   │  Local MCP       │         │  Brain store       │
   │  — pyclaudir     │◀────────│  data/brain/       │
   │    tools         │         │  + sqlite index    │
   │  — brain tools   │         │  + sqlite-vec      │
   └──────────────────┘         └────────────────────┘
```

**Key invariant:** the engine, worker, and dispatcher remain pyclaudir's. The brain is added as background tasks, new MCP tools, and a new on-disk + SQLite store. The "one turn at a time" semantics, crash recovery, MCP discovery, and Agent-Skills loader are reused unchanged.

---

## Data model

### File layout

```
data/brain/
  <group-name>/
    decisions/
      YYYY-MM-DD-<slug>.md
    procedures/
      <slug>.md           # also a valid SKILL.md
    facts/
      <slug>.md
    persons/
      <slug>.md
```

Each item is one markdown file = one *atomic* claim. Granularity rule enforced by the extractor prompt: *"We use pgvector and have weekly retros"* is two items, not one.

### Frontmatter schema

```yaml
id: <YYYY-MM-DD>-<slug>          # filename without .md
type: decision | procedure | fact | person
group: <group-name>
title: <short title>
status: tentative | canonical | disputed | superseded | dormant
language: ru | uz | en | mixed
created_at: <ISO8601 UTC>
sources:
  - chat_id: <int>
    message_ids: [<int>, ...]
participants: [<username>, ...]   # Telegram usernames or display names
supersedes: <id> | null
superseded_by: <id> | null
use_count: <int>
last_used_at: <ISO8601 UTC> | null
```

**Procedures additionally** include the [Agent Skills spec](https://agentskills.io/specification) fields (`name` matching `[a-z0-9-]+`, `description`) so they load as `SKILL.md` files via pyclaudir's existing `skills_store.py`. The skills loader is extended to glob `data/brain/*/procedures/*.md` in addition to `skills/*/SKILL.md`.

### SQLite schema (new migration)

```sql
CREATE TABLE brain_items (
  id              TEXT PRIMARY KEY,
  type            TEXT NOT NULL,
  group_name      TEXT NOT NULL,
  status          TEXT NOT NULL,
  language        TEXT NOT NULL,
  title           TEXT NOT NULL,
  body            TEXT NOT NULL,
  frontmatter     TEXT NOT NULL,        -- JSON of full frontmatter
  created_at      TEXT NOT NULL,
  last_used_at    TEXT,
  use_count       INTEGER NOT NULL DEFAULT 0,
  embedding       BLOB,                 -- via sqlite-vec
  file_path       TEXT NOT NULL UNIQUE
);
CREATE INDEX idx_brain_items_group_status ON brain_items(group_name, status);
CREATE INDEX idx_brain_items_type ON brain_items(type);

CREATE TABLE brain_uses (
  id              INTEGER PRIMARY KEY,
  item_id         TEXT NOT NULL,
  used_at         TEXT NOT NULL,
  cited_in_msg_id INTEGER,              -- bot's message id where item was cited
  chat_id         INTEGER NOT NULL,
  FOREIGN KEY(item_id) REFERENCES brain_items(id)
);

CREATE TABLE brain_conflicts (
  id              INTEGER PRIMARY KEY,
  item_id         TEXT NOT NULL,
  signal          TEXT NOT NULL,        -- direct | reaction | drift | explicit
  detected_at     TEXT NOT NULL,
  resolved_at     TEXT,
  resolution      TEXT,                 -- keep | supersede | delete | auto-superseded
  admin_user_id   INTEGER,
  source_msg_ids  TEXT,                 -- JSON array
  FOREIGN KEY(item_id) REFERENCES brain_items(id)
);
```

Markdown files are source of truth; SQLite is rebuilt from them on boot (with embeddings re-used when frontmatter+body unchanged, hashed). This means hand-edits to markdown files round-trip cleanly.

### Item lifecycle

```
extracted → tentative ──used N=2 + 7d clean──→ canonical
                ↓                                    ↓
         [conflict]                            [conflict]
                ↓                                    ↓
             disputed ←──────────────────────────────┘
                ↓
   [admin / auto-resolve at 3d AI / 5d C-level]
       ↓        ↓        ↓
   canonical superseded deleted

tentative ──no use 30d──→ dormant   (retrieval weight 0; surfaces in weekly digest)
```

---

## Self-correction loop

### Signals

| # | Signal | Confidence | Trigger |
|---|---|---|---|
| 1 | Direct correction (reply to bot's message) | High | Reply contains negation/correction language re. cited item |
| 2 | Reaction on bot's answer | Medium | 1 admin reaction OR 2 member reactions of 👎 / ❌ / similar |
| 3 | Drift detection | Medium-high | New chat msg classified as `decision`/`policy` AND embedding similarity ≥0.85 to existing canonical AND replacement language detected |
| 4 | Explicit teaching | High | `@imana ...` with corrective phrasing or `@imana item #<id> is wrong` |

### Resolution

- High-confidence (1, 4) → instant `disputed` + admin ping.
- Medium-confidence (2, 3) → instant `disputed` + admin ping with side-by-side proposal.
- Members can react but only admin's resolution is binding.
- If admin doesn't respond within **3 days (AI team) / 5 days (C-level)**, auto-resolve to `superseded` with new version winning. Conservative default: data is not lost (old item remains in audit trail, just not retrieved).

### Admin UX (single Telegram message in their DM)

> 🤖 *Possible conflict in #ai-team:*
> **Existing canonical** (since 2026-04-28, used 7×):
> *"Refunds over $1000 require CFO approval."*
> **New chat** (today, msgs 5821–5829):
> *"Aziz mentioned the new threshold is $5000."*
> [✅ supersede] [↩️ keep old] [🗑️ both wrong]

### Promotion criteria (automatic)

- `tentative → canonical`: ≥2 successful uses (cited in answer) AND ≥7 days since extraction AND zero conflict signals.
- `tentative → dormant`: 30 days, never retrieved or used.
- `disputed → canonical`: admin keeps old.
- `disputed → superseded`: admin or auto-resolve creates new version.

---

## Interaction model

### Surfaces

- **In-group**: bot in chat answers from that group's brain only. Hard isolation.
- **DM from group member**: union of brains across the user's groups + personal-memory namespace (`data/memories/<user_id>/`, pyclaudir's existing per-user dir, untouched).
- **Cross-group from within a group**: not supported (deferred to v2).
- **Cross-group via membership union**: implicit. If user is in #ai-team and #c-level, their DM lets them query both.

### Roles

- **Operator** (you): full visibility, can configure, hand-edit markdown. Pyclaudir's existing `PYCLAUDIR_OWNER_ID`.
- **Group-admin** (department lead): per-group, identified by `admin_user_id` in `plugins.json`. Resolves conflicts for their group, can force-supersede or delete items.
- **Member**: anyone in a watched group. Can ask, teach (`@imana remember: ...`), react. Cannot resolve conflicts.

### Speaking behavior

Shaped by `prompts/system.md` (IMANA-specific). Persona instruction: *"You are a teammate. Listen first. Defer to humans. Speak when you have a confident, useful answer; stay quiet otherwise. In sensitive contexts (executive chats), lean further toward listening. Don't run shell commands or code in C-level chat unless explicitly requested."*

No engine-level thresholds, no `human_grace_seconds`. The model decides.

---

## Cold start

On first install in a group:
1. Bot posts a one-time message: *"I'm new here. I'll read the last 30 days of chat to learn the team's context — give me a few minutes."*
2. Background task fetches the last 30 days via Telegram API (existing pyclaudir SQLite table `messages` if available; else direct API pull).
3. Runs the same extractor over the history in batches. Writes to `tentative` items.
4. Admin can also seed via `@imana remember: <policy>` to create canonical items immediately.
5. From day 1, IMANA also responds conversationally — she's not silent during the import.

Expected output: 200–500 tentative items for an active group. By end of week 1 the brain has a real corpus.

---

## Multilingual

- **Extraction**: Claude handles RU/UZ/EN natively in mixed content. Extractor prompt is in English; instructs Claude to preserve the original language in the body and set the `language` frontmatter field.
- **Embedding**: OpenAI `text-embedding-3-large` (multilingual, $0.13/1M tokens). One environment variable: `OPENAI_API_KEY`. Swap-in for other providers (`voyage-multilingual-2`, self-hosted) is a one-line change in `imana/brain/embeddings.py`.
- **Retrieval**: cross-lingual works for free — a Russian question can match an English item if semantically equivalent.
- **No translation layer.**

---

## Retrieval

- **Substrate**: SQLite with [`sqlite-vec`](https://github.com/asg017/sqlite-vec) extension. In-process, no external vector DB.
- **Hybrid scoring**:
  ```
  score = cosine_similarity × status_weight × recency_decay
  status_weight: canonical=1.0, tentative=0.5, disputed=0.3, dormant=0.0, superseded=0.1
  recency_decay = 1 / (1 + days_since_last_used / 90)
  ```
- **Pre-filters**: by group (per access rules) and optionally by type (`type:procedure` if user explicitly asked "how do we...").
- **Top K = 8** items into Claude's context. Each item's full frontmatter + body. ~4–8K tokens of retrieved knowledge per turn.
- **Fallback**: if top-1 score < 0.55, IMANA tells the user *"I don't have a confident answer — falling back to raw chat search"* and runs SQLite text search across `messages`. RAG as backstop, not primary path.

---

## Configuration

`plugins.json` gains a `brain` block. The rest of pyclaudir's config is unchanged:

```jsonc
{
  "tool_groups": { "bash": true, "code": true, "subagents": true },
  "brain": {
    "enabled": true,
    "groups": {
      "-100123456": { "name": "ai-team",  "admin_user_id": 12345 },
      "-100789012": { "name": "c-level",  "admin_user_id": 67890 }
    }
  },
  "mcps": [ /* unchanged */ ]
}
```

Backwards-compatible: if `brain` is absent or `enabled: false`, IMANA behaves exactly like pyclaudir. Personal-pyclaudir deployments continue to work.

New env vars:
- `OPENAI_API_KEY` — for embeddings.
- `IMANA_EXTRACTION_CRON` (default `"0 2 * * *"`, 02:00 UTC nightly).

---

## Codebase trajectory

**Fork pyclaudir → new repo `imana`.** Copy current state, rename `pyclaudir/` package to `imana/`, rebrand persona files, ship as a separate product. Personal pyclaudir keeps living independently.

### New surface area in `imana/`

| File | Purpose |
|---|---|
| `imana/brain/__init__.py` | Package |
| `imana/brain/store.py` | Markdown ↔ SQLite item store, frontmatter parser |
| `imana/brain/schemas.py` | Pydantic models for item, conflict, frontmatter |
| `imana/brain/extractor.py` | Nightly extractor: chat → candidate items, calls Claude |
| `imana/brain/lifecycle.py` | Promotion / demotion / dormancy state machine |
| `imana/brain/conflict.py` | Conflict detection + resolution flow |
| `imana/brain/drift.py` | Per-message drift detection |
| `imana/brain/retrieval.py` | Hybrid scoring, top-K, fallback |
| `imana/brain/embeddings.py` | OpenAI client, swap-in point |
| `imana/brain/cold_start.py` | 30-day history import |
| `imana/brain/digest.py` | Weekly digest composition |
| `imana/tools/brain_query.py` | MCP tool: `brain_query` |
| `imana/tools/brain_teach.py` | MCP tool: `brain_teach` |
| `imana/tools/brain_resolve.py` | MCP tool: `brain_resolve_conflict` |
| `imana/tools/brain_list.py` | MCP tool: `brain_list_items` |
| `imana/db/migrations/00X_brain.sql` | New tables |

### Modified

| File | Change |
|---|---|
| `imana/__main__.py` | Wire `_extractor_loop`, `_drift_loop`, `_digest_loop` (mirror `_reminder_loop` pattern) |
| `imana/plugins.py` | Parse `brain` config block |
| `imana/access.py` | Add `admin_user_id` per group, `is_admin(user_id, group)` helper |
| `imana/skills_store.py` | Glob `data/brain/*/procedures/*.md` in addition to `skills/*/SKILL.md` |
| `prompts/system.md` | IMANA persona — teammate behavior, citation style, deference rules |
| `prompts/project.md.example` | Reset for IMANA |
| `README.md` | Rewrite for IMANA |
| `pyproject.toml` | Rename to `imana`; add `openai`, `sqlite-vec` deps |

Estimated total: 1500–2500 LOC new code + ~150 LOC modifications. Each new file stays under pyclaudir's 300-line CI limit if split sensibly.

---

## Success metrics (week 6 review)

| Metric | Target | Source |
|---|---|---|
| Canonical items per group | ≥30 (AI team), ≥20 (C-level) | `SELECT count(*) FROM brain_items WHERE status='canonical' GROUP BY group_name` |
| % bot answers citing ≥1 canonical item | ≥60% (AI team) | `brain_uses` join `messages` |
| % cited items getting correction within 7d | <15% | `brain_conflicts` join `brain_uses` |
| Avg admin queue depth (disputed items) | never >5 simultaneously | `SELECT count(*) FROM brain_conflicts WHERE resolved_at IS NULL` |
| Subjective answer quality (1–5) | avg ≥3.5 | 3 baseline questions/week, asker scores |
| AI team admin retain interview | "would keep using" = yes | qualitative |

The first three are load-bearing for the YC pitch.

---

## Verification plan

End-to-end testable scenarios for v1:

1. **Cold-start import works.** Drop bot in a test group with seeded chat history. After import, `data/brain/<group>/` has tentative items. Spot-check 5 random items for accuracy.
2. **Extraction runs nightly.** Configure `IMANA_EXTRACTION_CRON` to 5 minutes from boot for testing. Verify candidate items appear in `tentative` after the run.
3. **Promotion works.** Manually trigger 2 uses of a tentative item via `brain_query`. Wait 7 days (or shortcut via DB time travel). Verify status transitions to `canonical`.
4. **Direct correction demotes.** Bot cites item X. Reply "that's wrong, actually Y." Verify item X moves to `disputed` and admin gets ping.
5. **Drift detection works.** Manually post a chat message contradicting a canonical item. Verify drift signal fires + admin gets ping with side-by-side.
6. **Auto-resolve fires.** Disputed item with no admin response after configured window → verify auto-supersede.
7. **Cross-language retrieval.** Russian question matches English item. Verify it's in top-K results.
8. **Procedure-as-skill works.** Create a `procedure` item. Verify pyclaudir's existing `list_skills` tool surfaces it; verify Claude can invoke it via `<skill name="...">run</skill>`.
9. **DM access scope.** User in #ai-team only DMs the bot, asks something C-level-only knows. Bot returns no result, doesn't leak.
10. **Admin role enforcement.** Non-admin user tries to call `brain_resolve_conflict`. Tool refuses.

Each scenario gets a corresponding pytest under `tests/brain/`.

### Definition of done (per project CLAUDE.md)

- `ruff check`, `ruff format --check`, `mypy`, `pytest`, `lizard -C 10 -L 40 -a 4` clean.
- Files ≤300 lines, functions ≤40 lines, complexity ≤10, params ≤4.
- All 10 verification scenarios pass.
- Pilot deployed to AI team group; 7+ days of live operation; one weekly digest reviewed.

---

## Out of scope (explicit non-goals for v1)

- Web UI / dashboard (Telegram is the only surface).
- Slack, email, GitHub, Jira ingestion (chat is the only source).
- OAuth flows for member authentication (group membership is the auth signal).
- Multi-tenant SaaS (one IMAN deployment).
- Audit/compliance reporting beyond what's queryable from SQLite.
- Voice or video understanding.
- Proactive notifications (reminders excepted — already pyclaudir).
- Generated images, voice replies.
