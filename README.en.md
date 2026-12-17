<div align="center">

# 🏮 Horong · KEI Admin Guide

**An on-premise admin assistant that answers from internal documents**<br/>
When someone new to admin work asks "how do I handle this?", Horong finds and reads the internal regulations and answers with `[Regulation, Article N]` citations.

[![Deploy](https://img.shields.io/badge/deploy-on--premise_100%25-3a3b3e)](#security--internal-only)
[![LLM](https://img.shields.io/badge/LLM-Qwen4--35B--A3B_GGUF-3a3b3e)](#tech-stack)
[![Search](https://img.shields.io/badge/search-in--house_data05_knowledge_server-3a3b3e)](#tech-stack)
[![Web](https://img.shields.io/badge/web-Next.js_14-17181a)](#2-web-app-web)
[![Version](https://img.shields.io/badge/live-v1.16.0-17181a)](docs/60-브랜치-커밋-버전-규칙.md)
[![Internal](https://img.shields.io/badge/access-internal_only_🔒-8a1c1c)](#internal-only-notice)

<p align="center">
  <a href="README.md">한국어</a> &bull;
  <b>English</b>
</p>

<img src="docs/img/gif/horong-intro.gif" width="880" alt="Horong landing page — scrolling from the 'Ask, and the documents answer' hero through the glass-sphere and porcelain-lamp scenes, the four promises, document counts and the login card">

<sub>The landing page before login (gray design, 2026-12-14)</sub>

</div>

---

> The Korean README ([README.md](README.md)) is the canonical version. Most deep-dive links below lead to Korean documents under `docs/`.

## What Horong is for

In admin, accounting and audit work, **a wrong answer becomes a real incident**. Horong puts "never wrong" ahead of "sounds right".

- **It does not make things up.** If the sources don't say it, Horong answers "not confirmed in the regulations". If an amount, period or date in the answer is not in the sources, code attaches a ⚠️ warning (a deterministic check, not the model's choice).
- **Every answer cites its article.** Answers end with `[Regulation, Article N]`; clicking a source opens that article in place.
- **It searches, reads and checks before answering.** Find related regulations → read more source text if needed → check the evidence is enough → write the answer → verify it against the sources. Each step shows on screen as one line and folds away when done.
- **It filters out stale articles and broken tables.** Deleted articles are demoted, and numbers from tables broken during document conversion are never quoted.
- **It never leaves the building.** Generation, search and reranking all run on in-house servers and GPUs, and only logged-in employees can see the screens.
- **It grades itself.** Questions are generated and graded automatically every day, and the results go to the quality board.

## How to use it

After login, the left menu has **Ask · Find documents · Work tools**.

### 1. Ask

<img src="docs/img/gif/horong-ask.gif" width="880" alt="Ask — after typing a question, steps such as 'found related regulations' and 'reading the source' appear one line at a time, fold up when the answer arrives, and the sources button opens the evidence panel">

1. Ask in plain language in the box at the bottom, or tap a situation chip on the first screen (first business trip, first time using a corporate card, …).
2. Horong's working steps show as one line — read the question → find related regulations → check the evidence → read source articles → write the answer → verify against the sources. When the answer is done the steps fold into a one-line summary; click it to unfold.
3. Click **N sources · view articles** under the answer to open the evidence panel on the right. Clicking a source opens the original text at that article.
4. Tell Horong whether the answer helped with 👍/👎. Regulations that are often wrong move up the review queue.

### 2. Find documents and work tools

<img src="docs/img/gif/horong-tools.gif" width="880" alt="Find documents and work tools — search documents and open the source in a side panel, switch to the forms tab, then go to work tools, the one-page journey (domestic trip) and the work calendar">

- **Find documents** — search regulations, guides, terms and internal-system docs by title and content, and narrow down with the filters on the left. Clicking a row opens the source in a side panel without leaving the page. The **Forms** tab finds attached forms with PDF/HWP download; the **Graph** tab shows how documents link.
- **One-page journey** — common tasks (business trips, annual leave, corporate cards, …) laid out from preparation → request → approval → settlement → report, with the article and ERP screen for each step.
- **Work calendar** — this month's to-dos and the yearly recurring schedule on one screen.
- Also: **approval-line finder · travel allowance calculator · deadline dictionary · amendment impact · drafting helper · quality board · help · feedback**.

Screen-by-screen details (Korean): [docs/73 screen guide](docs/73-화면-사용법.md).

> [!note]
> This repository is public, so in the GIFs the **answer text, source excerpts, document bodies, past conversations, calendar items and ERP screen codes** are blurred from the very first frame. Buttons and menus needed to follow the flow stay sharp. In the Ask GIF the ~50-second wait for the answer is sped up **8×**, with a badge in the top-right corner during that stretch.

---

## Architecture at a glance

One markdown vault, `KEI-행정가이드/`, is the single source of truth. The **document screens** people browse and the **chat** that answers questions both read the same documents.

```mermaid
flowchart LR
    U["Employee browser"] --> S["web/server.js<br/>login gate · static screens"]
    S -->|"/api/rag · /api/app"| A["RAG API<br/>tools/04_rag_api.py"]
    A --> AG["Agent harness<br/>search → check → read source → answer → verify"]
    AG --> L["Qwen4-35B-A3B<br/>in-house Ollama"]
    A --> K["In-house data05 knowledge server<br/>regulation & guide search (REST)"]
    A -.->|"on failure"| C[("Chroma index<br/>KURE-v1 + reranker")]
    A --> G["Trust gates<br/>numbers · tables · deleted articles · scope"]
    A --> DB[("SQLite<br/>users · chats · sources · feedback")]
    V["Vault KEI-행정가이드/"] -->|"build"| S
    V -->|"index"| C
```

- The screens are a Next.js 14 static site. `server.js` checks the login and shows only the landing page to anonymous visitors ([docs/44](docs/44-보안-로그인게이트.md)).
- Since 2026-12-14, search uses the in-house data05 knowledge server. If it fails, Horong falls back automatically to this repo's Chroma index ([docs/75](docs/75-data05-KURE-v2-검색제공자.md)).
- Answers are produced by the agent harness on the in-house model and go through the same post-processing and trust gates as before ([docs/74](docs/74-에이전트-답변.md)).

## Current status (2026-12-14, v1.16.0)

| Item | Status |
| --- | --- |
| Live | 🟢 v1.16.0 · web on 3101 (new gray screens) + 3100 (previous screens, same data) · one live API |
| Search | Regulation & guide source search on the in-house data05 knowledge server + local reranker. The integrated knowledge layer (summary cards, past-practice from records) is being trialled on the preview server |
| Answers | Agent path (working steps shown, then folded) · Qwen4-35B-A3B GGUF · all on in-house GPUs |
| Documents | 599 — 111 regulations · 76 research-admin guides · 307 terms · 68 internal-system docs · 15 external-affairs docs · 22 national statutes (reference) · 16 one-page journeys (corpus as of 2026-06-19) |
| Design | White · gray · black palette + Paperlogy typeface · glass scenes on the landing page ([docs/76](docs/76-소개-청록유리.md)) |
| Review | ⏳ Human review is the largest open item — only people change review states |

Version history: [docs/60 §3](docs/60-브랜치-커밋-버전-규칙.md). Progress by feature: [docs/README.md](docs/README.md).

---

## Quickstart (developers)

> [!warning] Prerequisites
> - Source regulations (`.hwp`/`.hwpx`) and the vault — the vault is internal and not in this repo. See [vault-example/](vault-example/) for its structure.
> - A GPU server (in-house: 2× Quadro RTX 6000 24GB) and Ollama v0.40.22 (`127.0.0.1:11437/v1`, model `hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M`). Settings: [deploy/ecosystem.llm-ollama.config.js](deploy/ecosystem.llm-ollama.config.js).
> - Build the web app with **nvm Node 22** — Node 18 silently fails to emit `out/docdata/*.json` and the document panel breaks.

### 1) Pipeline (`tools/`)

```bash
git clone https://github.com/mooner92/KEIAdminSuperv.git && cd KEIAdminSuperv
git config core.hooksPath .githooks          # hook that blocks committing internal content (once)
git config core.quotepath false              # show Korean paths as-is

python -m venv tools/.venv && . tools/.venv/bin/activate
pip install -r tools/requirements.txt

python tools/01_hwp_to_md.py --src <regulation HWP dir> --vault KEI-행정가이드   # regulations → 20_규정원문/
python tools/01b_autolink.py --vault KEI-행정가이드                               # cross-references → [[ ]] links
python tools/02_chunk_and_embed.py --vault KEI-행정가이드 --db tools/chroma       # article-level chunks + KURE-v1 index
python tools/03_rag_query.py --db tools/chroma --q "출장 여비는 어떻게 정산하나요?" --retrieve-only
```

The full command list — guides, ERP, glossary, article-refinement indexes (deleted articles, defined terms, deadlines, approval lines), attached forms, national statutes — is in [CLAUDE.md "실행 커맨드"](CLAUDE.md) and [docs/04 pipeline](docs/04-pipeline.md).

### 2) Web app (`web/`)

```bash
cd web && npm install
NEXT_PUBLIC_BUILD_ID=$(git rev-parse --short HEAD) VAULT_DIR=../KEI-행정가이드 npm run build   # → web/out/ (+ out/docdata/*.json)
```

`web/out/` is served by `web/server.js`, a zero-dependency Node server. ⛔ Serving with plain nginx removes the login gate, so always go through `server.js`.

### 3) Serving (PM2)

| Role | Web | API | Config |
| --- | --- | --- | --- |
| **Live** (`main`) | `kei-guide` 3101 | `kei-rag-api` 9001 | `deploy/ecosystem.prod.config.js` |
| Previous screens (same live data) | `kei-guide-classic` 3100 | live 9001 | `deploy/ecosystem.classic.config.js` |
| **Test** (`dev`) | `kei-guide-test` 3102 (normally off) | `kei-rag-api-test` 9000 | `deploy/ecosystem.test.config.js` |

- The config files are the source of truth for environment variables; values set only with `--update-env` disappear on the next restart.
- New features land on `dev` first; going live means promoting `dev → main` (tag `v1.X.0`) and then merging `main → dev` back — [docs/60](docs/60-브랜치-커밋-버전-규칙.md).
- The screen-check scripts (`web/verify-*.mjs`) target the 3199 preview by default. ⛔ Never run them against 3101 or 3100 — both serve live data.

---

## Repository layout

```text
KEIAdminSuperv/
├── KEI-행정가이드/   🔒 the vault (single source of truth) — not in git; public sample in vault-example/
│   ├── 10_업무가이드/   plain-language task guides (written by people, always linked to the source)
│   ├── 20_규정원문/     regulations converted from HWP — no paraphrasing
│   ├── 25_상위법령/     national statutes & common rules (reference, not internal regulations)
│   ├── 30_용어집/       one concept = one note
│   ├── 40_시스템/       how to use ERP and other internal systems
│   ├── 50_대외업무/     statistics on recurring external data requests (not regulations)
│   └── 90_관리/         templates, revision history, release notes
├── tools/            pipeline 01–02 · RAG API (04_rag_api.py) · rag_core · agent_core · kure_* · tests (test_*.py)
│   └── agent/        agent harness (kei_agent.ts, bun)
├── web/              Next.js 14 app · server.js (login gate) · verify-*.mjs (screen checks)
├── eval/             daily self-evaluation and evaluation harness
├── deploy/           PM2 configs (live · test · previous screens) and deploy scripts
├── design/           design sources (Horong brand)
├── docs/             design, decisions and progress records (index: docs/README.md) · adr/ · runbooks/
├── specs/            feature specs
├── vault-example/    synthetic public vault (zero real data)
├── CLAUDE.md         working rules and commands (for development sessions)
└── SECURITY.md       data classification, threat model, controls
```

## Docs map

The full list with status is [docs/README.md](docs/README.md) (Korean). Good places to start:

| Docs | About |
| --- | --- |
| [docs/01 overview](docs/01-overview.md) · [docs/02 architecture](docs/02-architecture.md) | why it exists and how it fits together |
| [docs/03 content model](docs/03-content-model.md) · [docs/04 pipeline](docs/04-pipeline.md) | vault structure, conversion and indexing |
| [docs/05 RAG design](docs/05-rag-design.md) · [docs/22 trust gates](docs/22-신뢰게이트.md) | search, evidence injection, guardrails |
| [docs/74 agent answers](docs/74-에이전트-답변.md) · [docs/75 data05 search provider](docs/75-data05-KURE-v2-검색제공자.md) | how answering and search work today |
| [docs/76 gray design](docs/76-소개-청록유리.md) · [docs/design-system.md](docs/design-system.md) | design principles and tokens |
| [docs/73 screen guide](docs/73-화면-사용법.md) | how each screen works |
| [docs/06 deployment](docs/06-deployment.md) · [docs/10 operations](docs/10-operations.md) · [docs/60 branches & versions](docs/60-브랜치-커밋-버전-규칙.md) | serving, promotion, incident response |
| [docs/07 security](docs/07-security-governance.md) · [docs/44 login gate](docs/44-보안-로그인게이트.md) · [SECURITY.md](SECURITY.md) | security policy |
| [docs/53 documentation rules](docs/53-문서관리-규약.md) · [requirements ledger](docs/요구사항-처리대장.md) | which doc to update, and when |
| [docs/adr/](docs/adr/README.md) | hard-to-reverse decisions |

## Tech stack

| Area | Choice | Notes |
| --- | --- | --- |
| Answer model | Qwen4-35B-A3B GGUF Q4_K_M | one Ollama v0.40.22 (`11437`, 32K context) shared by plain and agent answers under the same model name — [docs/15 §10](docs/15-LLM-교체-Qwen3.5.md) |
| Agent | oh-my-pi harness (`tools/agent/kei_agent.ts`, bun) | read-only tools only, zero outbound network |
| Search | in-house data05 knowledge server (REST) + `bge-reranker-v2-m3` | falls back to Chroma (`kei_regs`, KURE-v1) dense search + reranker |
| RAG API | FastAPI + uvicorn | `04_rag_api.py` = OpenAI-compatible `/v1` + login/chat `/app` |
| Auth & history | bcrypt + PyJWT (httpOnly cookie) + SQLModel/SQLite | `tools/app.db` and `tools/.app_secret` are never committed |
| Web | Next.js 14 (Pages Router, static export) · React 18 | zero external UI libraries · Paperlogy (fallback Pretendard GOV), self-hosted |
| Serving | `web/server.js` + PM2 | login gate, CSP, same-origin proxy |
| Conversion | `hwp-hwpx-parser` · PyMuPDF · python-pptx | LibreOffice + H2Orestart path for broken tables |

## ⛔ Absolute rules

The full rules and reasons are in [CLAUDE.md](CLAUDE.md).

1. **Never invent regulation content** — no guessed amounts, limits, deadlines or conditions. Missing source → a `「TODO: 원문 확인」` placeholder.
2. **No paraphrasing of the source layer** (`20_규정원문/`) — keep the article structure as is.
3. **Every guide and answer carries citations** — answers end with `[Regulation, Article N]` and the disclaimer.
4. **Never weaken the guardrail** "if it is not in the evidence, say 'not confirmed in the regulations'".
5. **These are internal regulations** — no screen is ever exposed to the internet.

## Security / internal-only

- The public repo holds **code only**. The vault, source HWP/PDF files, DBs, indexes and keys are gitignored; a pre-commit hook and a CI check block Korean-path leaks.
- Server-side login gate (fail-closed) · CSP with no external origins · proxy body limits · login rate limiting · admin fail-closed (no admins when `APP_ADMINS` is empty).
- Admins have no way to read other people's chat text, and statistics show only aggregated, text-free groups of several users.
- Docs, examples and tests never use real regulation values (approval amount brackets, annex amounts, deadline day counts, …) — only obviously fake ones.
- More: [SECURITY.md](SECURITY.md) · [docs/07](docs/07-security-governance.md) · [ADR 0005](docs/adr/0005-on-prem-zero-trust.md)

## Internal-only notice

This repository holds the **code** of an internal service of KEI (Korea Environment Institute). The service, its documents and its screens are for KEI employees only and are never exposed to the internet. No open-source license is granted.

---

Last updated: 2026-12-14 (v1.16.0 — gray redesign, in-house data05 knowledge-server search, usage GIFs trimmed to three). The Korean [README.md](README.md) is canonical.
