# 02. 아키텍처 — 시스템 구조 · 데이터 흐름 · 토폴로지

> KEI 행정 가이드 / 행정 LLM의 시스템 구조를 다룹니다.
> 핵심은 **하나의 볼트, 두 개의 화면**: 단일 마크다운 볼트를 [뇌] 탐색(그래프·둘러보기·문서)과 [LLM] RAG 채팅이 함께 먹습니다. 두 화면은 모두 한 개의 Next.js 14 앱(`web/`, 2026-12-14부터 v4 회색 디자인 — docs/76 §11·§12, [design-system.md](design-system.md))에 통합되어 있습니다.

> [!note] 2026-12-16 현재(v1.19.0)
> 운영 = 웹 3101 → API 9001(작업트리 main) · 예전 화면 운영본 3100 → 같은 API 9001 · 테스트 API 9000(dev) — 서버 역할 정본은 [60-브랜치-커밋-버전-규칙.md](60-브랜치-커밋-버전-규칙.md) §6·§7. 운영 검색 후보는 **data05 지식 서버(adminkb) REST**가 내고 로컬 Chroma(`kei_regs`)는 장애 시 강등 경로이자 테스트 API의 기본 검색이다([75-data05-KURE-v2-검색제공자.md](75-data05-KURE-v2-검색제공자.md) §16). 답변 LLM은 2026-12-16부터 **Ollama v0.40.22(PM2 `kei-ollama-llm`, `127.0.0.1:11437`)의 Qwen4-35B-A3B 하나**를 서비스·에이전트 답변이 같이 쓴다([15-LLM-교체-Qwen3.5.md](15-LLM-교체-Qwen3.5.md) §10). 운영 채팅은 에이전트 경로([74-에이전트-답변.md](74-에이전트-답변.md))로 답한다. 아래 그림의 Chroma 검색 흐름은 그 강등(legacy) 경로 기준이다.

이 문서는 개발자·운영자를 1차 독자로 하며, 일부 절(원칙·데이터 흐름)은 행정 담당자도 읽을 수 있게 풀어 씁니다.

---

## 1. 하나의 볼트, 두 개의 화면

이 시스템에는 **단 하나의 진실원천(Source of Truth)** 만 존재합니다 — 레포 안의 마크다운 볼트 `KEI-행정가이드/`. 모든 화면은 이 볼트에서 파생되며, 볼트가 바뀌면 두 화면이 따라옵니다.

두 화면은 별도 앱이 아니라 **한 개의 Next.js 14 앱(`web/`)에 통합된 두 경로**입니다. 같은 볼트를, 한쪽은 사람이 탐색하고 한쪽은 RAG로 답합니다.

| 화면 | 정체 | 무엇을 하나 | 누가 쓰나 | 어떻게 답하나 |
| --- | --- | --- | --- | --- |
| **[뇌]** | Next.js 14 앱의 둘러보기(`/browse`)·관계 그래프(`/graph`)·문서 드로어 (`web/`, Node v22+) | 노드/링크 그래프 + 검색으로 규정·가이드를 **탐색** | 구조를 파악하려는 사람 | 사람이 직접 읽고 링크를 따라감 |
| **[LLM]** | 같은 앱의 RAG 채팅(`/`) — 같은 오리진 `/api/*`로 RAG API 호출 | 질문에 `[규정명 제N조]` 출처를 달아 **답변** | 행정 초보(신입·전입자) | 텍스트 + 임베딩 검색(RAG) |

> [!note] 채팅은 통합 앱의 한 경로
> [LLM] 채팅은 별도 UI가 아니라 [뇌]와 같은 앱의 루트 경로(`/`)입니다. 로그인 + 채팅기록 영속화 + 멀티턴 기억 + 메시지별 근거 저장 + 응답 스트리밍(SSE)을 지원하며, 브라우저는 같은 오리진 `/api/*`로만 백엔드를 호출합니다(상세: §5). Open WebUI는 같은 RAG API를 쓰는 **선택적 폴백**이며 기본 채택이 아닙니다.

> [!note] 가장 흔한 오해
> 채팅 LLM은 그래프 그림을 보고 답하지 않습니다. 그래프와 채팅은 같은 마크다운을 먹는 **두 개의 독립 화면**입니다. 채팅은 임베딩 검색으로 관련 조문을 회수해 텍스트로 근거를 만들고, 그 위에서 답합니다(상세: [04-pipeline.md](04-pipeline.md), [05-rag-design.md](05-rag-design.md)).

볼트 구조와 콘텐츠 계층(가치층/원문층/용어집/관리)은 [03-content-model.md](03-content-model.md)에서 다룹니다. 여기서는 그 위를 흐르는 데이터와 컴포넌트의 토폴로지에 집중합니다.

---

## 2. 컴포넌트 다이어그램

볼트 하나가 두 갈래로 갈라져 각각의 화면이 됩니다. 두 화면 모두 최종 노출은 Cloudflare Zero Trust 뒤에서만 이뤄집니다.

```mermaid
flowchart TD
    VAULT["📁 마크다운 볼트<br/>KEI-행정가이드/<br/>(단일 진실원천)"]

    subgraph APP["통합 앱 — Next.js 14 (web/)"]
        direction TB
        NEXT["next build · output:export<br/>(Node v22+)"]
        OUT["web/out/<br/>(정적 export 산출물)"]
        SERVER["server.js (PM2 kei-guide)<br/>0.0.0.0:3101<br/>정적 서빙 + 서버 로그인 게이트(JWT kei_session)<br/>+ 보안 헤더(CSP) + /api/* 프록시<br/>+ /forms-pdf/* 직결 서빙"]
        NEXT --> OUT --> SERVER
    end

    subgraph PIPE["볼트 적재 파이프라인 (일회성)"]
        direction TB
        CONV["01 변환<br/>HWP/HWPX/PDF/PPTX → MD"]
        EMBED["02 청킹·임베딩<br/>제N조/헤딩 단위 · KURE-v1"]
        CHROMA[("Chroma<br/>collection: kei_regs<br/>hnsw:space=cosine · 강등 경로")]
        CONV --> EMBED --> CHROMA
    end

    subgraph BACK["백엔드 (PM2 kei-rag-api · 127.0.0.1:9001)"]
        direction TB
        ENTRY["04_rag_api.py (진입점)<br/>OpenAI호환 /v1/* + /app/* 마운트 + init_db"]
        CORE["rag_core.py<br/>검색·생성 공용 (retrieve/answer)"]
        APPAPI["app_api.py<br/>인증·채팅·플래그·피드백·통계 /app/*"]
        DB[("SQLite tools/app.db<br/>User·ChatSession·Message<br/>Feedback·Flag·FlagAudit")]
        ENTRY --> CORE
        ENTRY --> APPAPI
        APPAPI --> DB
    end

    OLLAMA["Ollama v0.40.22 (OpenAI 호환)<br/>Qwen4-35B-A3B Q4_K_M<br/>127.0.0.1:11437/v1 · PM2 kei-ollama-llm<br/>서비스·에이전트 공용"]
    KB["data05 지식 서버 (adminkb)<br/>REST /v1/search · /v1/unit · /v1/article<br/>운영 검색 후보 (docs/75)"]

    VAULT -- "빌드타임 read-only" --> NEXT
    VAULT -. "원문은 변환 후 볼트에 적재" .-> CONV
    VAULT --> EMBED

    SERVER -- "/api/* (same-origin 프록시)" --> ENTRY
    KB --> CORE
    CHROMA -. "강등" .-> CORE
    OLLAMA --> CORE

    SERVER --> CF["☁️ Cloudflare Zero Trust<br/>(사내 전용 · 인터넷 공개 금지)"]
    CF --> USER(["사내 사용자"])
```

> [!note] 컴포넌트 책임 분리 (백엔드 3분리)
> 백엔드는 세 모듈로 나뉩니다 — `rag_core.py`(검색·생성 공용: retrieve/answer/answer_stream/condense_query/warmup) · `app_api.py`(인증·채팅·플래그·피드백·통계 `/app/*` 라우터) · `04_rag_api.py`(진입점: OpenAI호환 `/v1/*` + `/app/*` 마운트 + `init_db`). PM2는 이 진입점 1프로세스를 띄워 모델을 1회만 로드합니다. `04_rag_api.py`가 제N조 검색 + 근거주입 + `[규정명 제N조]` 출처 강제를 담당합니다(결정 근거: [adr/0003-controlled-rag-api.md](adr/0003-controlled-rag-api.md)). Open WebUI를 선택적 폴백으로 쓸 때도 같은 RAG API를 등록합니다.

> [!note] 통합 앱 구성 — Next.js 14 (이전 방식 Quartz 대체)
> 두 화면은 레포의 `web/` 디렉터리에 있는 한 개의 **Next.js 14** 앱입니다. 서버 런타임 없이 `next.config`의 `output: 'export'`로 정적 export(`web/out/`)만 산출하고, `server.js`(의존성0 — 정적 서빙 + **서버 로그인 게이트**(JWT `kei_session` 검증 — 비로그인은 랜딩 셸 `/`·`/about`만, fail-closed, docs/44) + 보안 헤더(CSP) + `/api/*` 프록시 + `/forms-pdf/*` 직결 서빙(01p 별지 PDF, 재빌드 불필요)) → Cloudflare Zero Trust(사내 전용)로 노출합니다.
> - **경로**(2026-12-14 기준 — 화면 목록·사용법 정본은 [73-화면-사용법.md](73-화면-사용법.md)): 질문하기(`/`, 근거 패널·문서 드로어 — 비로그인 시 `/`는 소개 페이지, docs/76) · 문서 찾기(`/browse` — 문서·서식·그래프 탭, 옛 `/graph`·`/forms`는 이 탭으로 리다이렉트, 서식 다운로드는 docs/50) · 업무 도구(`/now`) · 업무 캘린더(`/calendar`, docs/43) · 결재선(`/approval`) · 여비(`/travel`) · 업무 한 장(`/journey`) · 소개(`/about`) · 운영자 대시보드/플래그(`/admin`). 모바일은 채팅·조문 중심 GNB 3탭(docs/48).
> - **라우터·런타임**: Pages Router·React 18 고정(Next 14).
> - **디자인 시스템**: 2026-12-14(v1.15.0)부터 v4 '회색 한 장' — 흰·회·검 무채색 토큰(`web/styles/globals.css`) + 페이퍼로지(Paperlogy) self-host(폴백 Pretendard GOV, `web/public/fonts/`, OFL), 외부 UI(디자인시스템) 라이브러리 0. 정본은 docs/76 §11·§12·[design-system.md](design-system.md). (TDS 제거·KRDS 토큰 전환 경위는 docs/37.)
> - **다크모드**: 라이트/다크/시스템 토글(`lib/theme.tsx` + `ThemeToggle`). 다크 토큰은 `[data-theme="dark"]`로 분기하고, FOUC 방지용 인라인 스크립트를 `_document`에 둡니다.
> - **스타일·콘텐츠**: CSS 변수 토큰 + CSS Modules(SSG 안전). 본문은 `react-markdown` + `remark-gfm`로 렌더합니다.
> - **볼트 소비**: `web/lib/vault.ts`가 볼트(`KEI-행정가이드/`, git 비추적·Syncthing)를 **빌드타임 read-only**로 읽습니다(`VAULT_DIR` 환경변수, 기본 레포 루트). 드로어용 `out/docdata/*.json`도 빌드 때 함께 산출됩니다. `web/node_modules`·`.next`·`out`은 `.gitignore` 대상입니다.
> - **기능**: 둘러보기(검색/섹션 필터 + 원문 내용 전문검색) / 문서(메타 칩·본문·백링크·제N조 앵커로 조 단위 점프) / 관계 그래프(`react-force-graph-2d`, 노드 클릭 → 문서 이동, 코드 스플릿). 단일 앱·단일 볼트 안에서 섹션(규정집/연구행정 가이드/용어집/사내 시스템/대외업무/상위 법령(참고))을 분리하며, 가이드는 `10_업무가이드/`에 문서 추가 시 자동 합류합니다.
> - **기능 플래그**: 정적 export라 빌드에 박지 않고 `lib/flags.tsx`(`useFlag`, 안전기본값 + localStorage 캐시 + 폴백)로 런타임에 `GET /app/flags`를 fetch합니다. 관리자는 `/admin`에서 즉시 토글합니다(매뉴얼: [13-feature-flags.md](13-feature-flags.md)). 현재 플래그 예: `changelog`(새로워진 점, docs/32)·`help_hub`(도움말 허브)·`source_type_badges`(채팅 근거 출처 성격 배지 📜규정 vs 📘가이드)·`content_search`(둘러보기 원문 내용 전문검색).
> - **위키링크**: 규정 상호참조 `[[ ]]`가 내부 라우트로 연결되고, 이름 변이(공백·가운뎃점·`.`·`및`)도 자동 흡수합니다(01b 정규화).
>
> 디자인 원칙·토큰·컴포넌트 규약은 [design-system.md](design-system.md)를 참고하세요.

> [!note] 코퍼스 규모 (2026-07-16)
> 볼트는 **5섹션 363문서**입니다(2026-07-16 실측, 섹션 README 제외: 규정집(`20_규정원문/`) 111 · 연구행정 가이드(`10_업무가이드/`) 65 · **용어집(`30_용어집/`) 119**(규정 정의 추출 확충, docs/49) · 사내 시스템(`40_시스템/`) 54 · **대외업무(`50_대외업무/`) 14**(신설, docs/39)). `40_시스템/`은 전사 시스템 적재(2026-07)로 ERP(행정관리) 외 통합정보시스템(EIP)·연구관리시스템(PMS)·웹메일·그룹웨어(전자결재·문서수발·기록물·PIMS·게시판)·웹디스크·전자도서관까지 **7개 사내 시스템**으로 확장되었습니다. 임베딩 청크는 **4,830개**(별지 MD 복원 179건 반영 재색인, docs/50)이며, 전건 `검수상태: 미검수`(사람 검수 전)입니다. 프론트 실렌더 검증은 `web/verify-*.mjs`(Playwright)로 합니다(headless 한글은 Noto Sans KR·나눔고딕·Noto Color Emoji 설치 + `fc-cache` 후 정상). 남은 일(미정): KEI 메인 컬러 토큰 블록 교체, first-load 번들 경량화.
>
> **2026-12-14 운영 빌드 실측**: 6섹션 599문서 — 규정 원문 111 · 연구행정 가이드 76 · 용어집 307 · 사내 시스템 68 · 대외업무 15 · 상위 법령(참고, `25_상위법령/`) 22. 문서 기준일 2026.06.19(`web/lib/site.ts` `CORPUS_AS_OF`).

> [!warning] 변환 단계는 일회성 적재 흐름
> `01 변환`은 실시간 경로가 아니라 HWP/HWPX 원문을 볼트의 `20_규정원문/`에 적재하는 **파이프라인 작업**입니다. 평상시 임베딩(`02`)은 볼트의 마크다운을 직접 읽습니다. 점선은 이 적재 관계를 나타냅니다.

> [!note] 현재 검증 상태 (2026-06-21)
> 변환·임베딩·검색·생성까지 실제 실행으로 검증되었습니다. 생성은 **Ollama v0.40.22**(OpenAI 호환, `127.0.0.1:11437/v1`, PM2 `kei-ollama-llm`, ctx 32K × 2슬롯, 모델 `Qwen4-35B-A3B Q4_K_M GGUF·lmstudio-community`, 2026-12-16~)로 구동되며 한국어 답변을 검증했습니다(vLLM 아님 — 이전 vLLM/Qwen2.5 계획을 대체, Qwen3.5-9B 대비 A/B 130문 정답 49→55/100 · 거부 27→29/30 — [15-LLM-교체-Qwen3.5.md](15-LLM-교체-Qwen3.5.md) §10). 리랭커(P1.4) 적용 후 평가 strict Hit@1 0.600→0.829, @5 1.000. 검색·근거주입·출처 표기·면책 보장도 검증되었습니다(상세: [04-pipeline.md](04-pipeline.md), [05-rag-design.md](05-rag-design.md), [12-품질강화.md](12-품질강화.md)).

---

## 3. 데이터 흐름 — 두 갈래

같은 볼트가 목적에 따라 두 가지 표현으로 갈라집니다.

| 구분 | A. 탐색용 그래프 ([뇌]) | B. 질의응답 RAG ([LLM]) |
| --- | --- | --- |
| 입력 | 볼트 마크다운 + 위키링크 | 볼트 마크다운(조문·헤딩) |
| 변환 | Next.js 정적 export → 노드/링크/검색 페이지 | 규정=제N조 단위, 가이드/시스템=헤딩 단위 청킹 → KURE-v1 임베딩 |
| 저장 | `web/out/` 정적 파일 | Chroma 벡터(`kei_regs`) |
| 서빙 | `server.js`(로그인 게이트·CSP 포함) | `server.js` `/api/*` 프록시 → `04_rag_api.py`(rag_core) |
| 소비 방식 | 사람이 링크/그래프를 탐색 | 임베딩 유사도 검색 → 리랭커 재점수로 조문 회수 |
| 출력 형태 | 백링크·그래프 시각화·검색 결과 | `[규정명 제N조]` 출처 포함 답변(SSE 스트리밍) |

> [!note] 2026-12-14(v1.16.0)부터 운영 B 경로의 후보 검색
> 운영 API는 `RAG_SEARCH_PROVIDER=kurev2`로 data05 지식 서버에 REST 검색(근거층·참고층 2회)을 하고 후보를 로컬 리랭커로 다시 줄 세운다. 그 뒤 근거 구성·자동첨부·게이트·출처 표기는 아래 Chroma 경로와 같은 코드다. 아래 그림의 Chroma 경로는 강등·테스트용이다(상세 [75-data05-KURE-v2-검색제공자.md](75-data05-KURE-v2-검색제공자.md) §1·§16).

```mermaid
flowchart LR
    V["📁 볼트 마크다운"]

    V --> A1["Next.js 정적 export<br/>(web/)"]
    A1 --> A2["노드/링크 그래프<br/>+ 목록/검색 페이지"]
    A2 --> A3["사람이 탐색<br/>(읽고 링크 따라감)"]

    V --> B1["제N조/헤딩 청킹<br/>(02_chunk_and_embed)"]
    B1 --> B2["KURE-v1 임베딩<br/>normalize_embeddings=True"]
    B2 --> B3[("Chroma · kei_regs")]
    B3 --> B4["밀집 top-20 → 리랭커 top-5<br/>→ 근거주입 (rag_core)"]
    B4 --> B5["출처 포함 답변 (SSE)"]

    classDef brain fill:#e3f2fd,stroke:#1565c0;
    classDef assist fill:#e8f5e9,stroke:#2e7d32;
    class A1,A2,A3 brain;
    class B1,B2,B3,B4,B5 assist;
```

> [!warning] 청킹 원칙
> 임베딩 흐름(B)은 규정원문을 **조문 1개 = 청크 1개**(제N조 단위)로, 가이드·시스템은 **헤딩(####/##) 단위**로 자릅니다. 고정 길이 청킹은 금지합니다 — 출처를 `[규정명 제N조]` 수준으로 정확히 달기 위함입니다(근거: [adr/0002-article-level-chunking.md](adr/0002-article-level-chunking.md)). 별표/별지는 1급 청크로 분리하고(조="별표 N"), 긴 청크는 메타를 유지한 채 항→호→문단→줄 순으로 하위분할합니다(상세: [04-pipeline.md](04-pipeline.md)). 원문층(`20_규정원문/`)은 의역 없이 원문 그대로 적재하므로, 검색·근거주입도 원문 텍스트를 그대로 다룹니다.

---

## 4. 질문 한 건의 시퀀스

사용자가 질문 하나를 던졌을 때 [LLM] 화면 안에서 일어나는 일입니다. 아래는 단발 경로·Chroma 검색 기준 그림이며, 2026-12-14 현재 운영 채팅은 에이전트 경로(1차 근거 → 점검 → 최종 답변 → 검증 턴, [74-에이전트-답변.md](74-에이전트-답변.md))이고 검색 후보는 data05 지식 서버가 낸다(§3 메모). 가드레일은 같다.

```mermaid
sequenceDiagram
    autonumber
    actor U as 사용자
    participant A as 통합 앱 (/)<br/>+ server.js 프록시
    participant R as 04_rag_api.py / rag_core<br/>(kei-admin-rag)
    participant E as 임베딩 (KURE-v1)
    participant C as Chroma (kei_regs)
    participant K as 리랭커<br/>(bge-reranker-v2-m3)
    participant L as Ollama v0.40.22 (Qwen4-35B-A3B)

    U->>A: "이 업무 어떻게 처리하지?" 질문
    A->>R: POST /api/app/chats/{id}/messages?stream=1
    R->>R: 멀티턴이면 condense_query로 검색어 재작성
    R->>E: 질의 문장 임베딩 (normalize)
    E-->>R: 질의 벡터
    R->>C: 유사도 검색 (밀집 top-20, cosine)
    C-->>R: 상위 청크 + 메타(규정명·조·type)
    R->>K: 재점수 → top-5 (실패 시 밀집 강등)
    K-->>R: 재랭킹된 근거 5건
    R->>R: [규정명 제N조] 블록으로 근거 구성<br/>+ 가드레일 시스템 프롬프트 주입
    R->>L: chat (temperature=0.1, keep_alive=-1, 근거+질문)
    L-->>R: 답변 스트림 (delta)
    R-->>A: SSE(meta→delta…→done)<br/>+ 끝에 [규정명 제N조] 출처 + 면책 보장<br/>+ x_sources(구조화 출처)
    A-->>U: 출처 포함 답변 스트리밍 표시(근거 패널)
```

답변은 항상 다음 가드레일을 지킵니다(03/04 공통, 약화 금지):

1. `[근거]`에 없는 내용(특히 금액·한도·기한)은 절대 지어내지 않고 **"규정에서 확인되지 않습니다"** 라고 말합니다.
2. 신입도 이해하게 단계로 쉽게 설명합니다.
3. 답변 끝에 사용한 출처를 **`[규정명 제N조]`** 형식으로 모두 표기합니다.
4. 마지막에 **"최종 판단은 원문과 담당 부서 확인 바랍니다."** 를 덧붙입니다.

> [!tip] 검색 추적
> `04_rag_api.py` 응답에는 회수된 출처가 `x_sources`(규정명·조·분류·type·snippet·distance) 구조화 필드로 포함되며(하위호환 `x_retrieved`는 조문 태그 문자열), 근거 패널·문서 드로어가 이를 사용합니다. 답변이 이상할 때 "어떤 조문을 근거로 삼았는지"를 먼저 확인하세요. 가드레일·프롬프트 상세는 [05-rag-design.md](05-rag-design.md).

---

## 5. 배포 토폴로지

두 화면 모두 단일 호스트에서 서빙하며, 모델·임베딩은 전부 사내 GPU에서 구동합니다. 노출은 Cloudflare Zero Trust 뒤에서만 이뤄집니다.

> [!note] 사내 GPU
> 개발·검증·배포 모두 단일 서버의 **사내 GPU(Quadro RTX 6000 24GB×2, 총 48GB)** 에서 구동합니다. 24GB×2이며 단일 통합 메모리가 아닙니다. 임베딩·검색은 1장으로도 검증되었습니다(생성용 LLM도 같은 사내 GPU에서 구동).
>
> 생성은 2026-12-16부터 **Ollama v0.40.22**(CUDA, 드라이버 595)가 `Qwen4-35B-A3B Q4_K_M(GGUF, MoE 35B·활성 3B + n-gram 표 20B, lmstudio-community, apache-2.0)` 양자화 모델로 서빙합니다. 가중치 약 20GB가 두 장에 나뉘어 상주하고(keep_alive -1), n-gram 표(`per_layer_token_embd`, 13.1GB)는 CPU 메모리에 자동으로 남습니다. API(9001/9000/9003)의 임베딩(KURE-v1)·리랭커도 GPU에 상주하므로 **API를 먼저, Qwen4를 마지막에** 올립니다([15-LLM-교체-Qwen3.5.md](15-LLM-교체-Qwen3.5.md) §10). 이전 Qwen3.5-9B(격리 v0.31.1·Vulkan)는 퇴역.

> [!warning] GPU는 공유·변동적
> 모델 배치 전 반드시 `nvidia-smi`로 실제 점유를 확인하세요(CLAUDE.md의 GPU 줄은 불안정). 리랭커(`bge-reranker-v2-m3`)와 재색인은 여유 GPU(주로 `cuda:1`)를 쓰며, 점유 시 밀집/CPU로 우아하게 강등합니다.

```mermaid
flowchart TB
    subgraph HOST["사내 서버 (Ubuntu) · 내부망"]
        subgraph GPU["GPU (Quadro RTX 6000 24GB×2)"]
            OLLAMA["Ollama v0.40.22 (kei-ollama-llm)<br/>Qwen4-35B-A3B Q4_K_M · 두 장에 나눔<br/>:11437/v1 (keep_alive=-1)"]
            EMB["임베딩 KURE-v1"]
            RERANK["리랭커 bge-reranker-v2-m3<br/>(주로 cuda:1)"]
        end
        SERVER["server.js (PM2 kei-guide)<br/>0.0.0.0:3101 · 운영 트리 main<br/>정적 서빙 + 로그인 게이트 + /api/* 프록시"]
        CLASSIC["server.js (PM2 kei-guide-classic)<br/>0.0.0.0:3100 · 예전 화면 복사본"]
        RAG["04_rag_api.py (PM2 kei-rag-api)<br/>127.0.0.1:9001 (uvicorn)<br/>rag_core + app_api"]
        CHR[("Chroma<br/>PersistentClient(path) · 강등 경로")]
        DB[("SQLite app.db")]
        TEST["테스트 API kei-rag-api-test :9000<br/>/KEIAdminSuperv (dev)<br/>웹 kei-guide-test :3102 평소 꺼 둠"]
    end

    KB["data05 지식 서버 (adminkb)<br/>사내망 REST · TLS 검증"]
    CFT["Cloudflare Tunnel /<br/>Zero Trust Access"]

    SERVER -- "/api/* (same-origin)" --> RAG
    CLASSIC -- "/api/*" --> RAG
    RAG --> EMB
    RAG --> RERANK
    RAG -- "검색 후보" --> KB
    RAG -. "강등" .-> CHR
    RAG --> DB
    RAG -- ":11437/v1" --> OLLAMA
    EMB --- GPU
    SERVER --> CFT
    CFT --> NET(["사내 사용자<br/>(인터넷 직접 노출 없음)"])
```

### 포트·엔드포인트 요약

2026-12-16 현재 배치입니다(2026-10-08 역할 교체 전에는 3100/9000=운영 · 3101/9001=개발이었다 — 경위는 [60-브랜치-커밋-버전-규칙.md](60-브랜치-커밋-버전-규칙.md) §6·§7, 설정 정본은 `deploy/ecosystem.*.config.js`).

| 컴포넌트 | 포트 | 비고 |
| --- | --- | --- |
| Ollama v0.40.22 (OpenAI 호환, 생성) | `127.0.0.1:11437/v1` | PM2 `kei-ollama-llm`, ctx 32K × 2슬롯, `VLLM_BASE`·`RAG_AGENT_LLM_BASE`=`http://127.0.0.1:11437/v1`, 모델 `Qwen4-35B-A3B Q4_K_M` — 서비스·에이전트 답변이 같은 모델 이름·같은 러너. ⚠ 공유 Ollama(`11434`, v0.24.0, 동료 운용)는 미사용 |
| ~~에이전트 전용 Ollama~~ | ~~`127.0.0.1:11438/v1`~~ | 2026-12-16 퇴역 — 옛 PM2 `kei-ollama-agent`·32K 별칭 `kei-qwen35-agent`(docs/74). 롤백용 설정만 남김 |
| 운영 `04_rag_api.py` (PM2 `kei-rag-api`) | `127.0.0.1:9001` | `/v1/*` + `/app/*`. 작업트리 `/home/mhchoi/kei-dev-0703`(main), `deploy/ecosystem.prod.config.js` |
| 운영 앱 `server.js` (PM2 `kei-guide`) | `0.0.0.0:3101` | 운영 트리 `web/out/` 정적 서빙 + `/api/*` → 9001 프록시 |
| 예전 화면 운영본 (PM2 `kei-guide-classic`) | `0.0.0.0:3100` | v1.15.0 직전 빌드 복사본(다시 빌드 안 함) → 9001(실데이터), `deploy/ecosystem.classic.config.js` |
| 테스트 API (PM2 `kei-rag-api-test`) | `127.0.0.1:9000` | 작업트리 `/KEIAdminSuperv`(dev), 검색 기본 legacy. 테스트 웹 `kei-guide-test`는 3102·평소 꺼 둠 |
| 미리보기 (PM2 `kei-preview-web`/`kei-preview-api`) | `3199`/`9003` | 임시(`pm2 save` 안 함), `web/verify-*.mjs` 기본 대상 |

> [!note] 개발 미리보기
> 개발 중에는 `cd web && VAULT_DIR=<볼트> npm run dev`로 미리보기를 띄울 수 있습니다(⚠ 스크립트 기본 포트 3100은 2026-12-14부터 예전 화면 운영본이 쓰므로 빈 포트로 띄울 것. ⚠️ 빌드는 반드시 nvm Node 22 — 기본 node18은 docdata emit이 조용히 실패해 드로어가 깨집니다). 운영 서빙은 `server.js`(PM2 `kei-guide`) + Cloudflare Zero Trust로 합니다(nginx 단독 정적 서빙은 게이트 소멸로 금지 — 아래 보안 경고).

> [!warning] 연결 URL / CORS 함정
> 브라우저는 백엔드를 **같은 오리진 `/api/*`로만** 호출하고, `server.js`가 로컬 RAG API(127.0.0.1:`RAG_PORT` — 운영 9001, 코드 기본 9000)로 프록시합니다 → CORS 불필요 + API가 LAN에 직접 노출되지 않습니다(쿠키 인증은 same-origin 전제). `allow_credentials=True`를 와일드카드 오리진과 함께 켜지 마세요. SSE 스트리밍은 `server.js`가 hop-by-hop 헤더(`transfer-encoding`·`content-length`·`connection`)를 제거한 뒤 파이프해 버퍼링/중복청크 없이 흐릅니다. Open WebUI를 선택적 폴백으로 등록할 때는 컨테이너 네트워크 함정에 유의해 `localhost`가 아니라 서버 실제 IP/서비스명을 쓰세요(Base URL `http://<서버IP>:<API 포트>/v1`, API Key=`EMPTY`).

> [!warning] 보안 — 인터넷 공개 금지
> 두 화면 모두 **KEI 내부 규정**을 다룹니다. 어떤 화면도 인터넷에 공개하지 않습니다. Cloudflare Zero Trust Access 정책 뒤에 두고, 통합 앱 자체 인증(bcrypt+PyJWT 쿠키 로그인, 관리자 기능은 `APP_ADMINS` fail-closed)으로 한 겹 더 보호합니다. server.js 서버 게이트가 비로그인 콘텐츠(문서·docdata·검색인덱스·챗 API)를 전면 차단하며(docs/44), 이 때문에 **nginx 단독 정적 서빙은 금지**입니다(게이트 소멸). 모델·임베딩이 전부 온프레미스라 데이터는 망 밖으로 나가지 않습니다(상세: [06-deployment.md](06-deployment.md), [07-security-governance.md](07-security-governance.md), [adr/0005-on-prem-zero-trust.md](adr/0005-on-prem-zero-trust.md)).

> [!todo] 확인 필요: 인프라 상세
> 다음 값은 본 문서에서 단정하지 않습니다(정본 사실에 없거나 변동적) — 정해지면 채울 것.
> - 정확한 배포 호스트명/IP
> - Cloudflare 팀/도메인명
>
> (해소됨) 사내 GPU=Quadro RTX 6000 24GB×2(총 48GB, 단일 통합 메모리 아님). Chroma 경로는 `tools/chroma/`(`.gitignore` 대상이라 `02_chunk_and_embed.py`로 재생성), 컬렉션 `kei_regs`. SQLite는 `tools/app.db`, JWT 서명키 `tools/.app_secret`(0600) — 모두 gitignore.

---

## 6. 기술 선택 요약

각 결정의 배경·대안·트레이드오프는 ADR(Architecture Decision Record)에 있습니다.

| 영역 | 선택 | 핵심 이유 | 결정 기록 |
| --- | --- | --- | --- |
| 임베딩 모델 | `nlpai-lab/KURE-v1` (대안 `BAAI/bge-m3`) | 한국어 규정 검색 품질 · 양자화 안 함 · `normalize_embeddings=True` | [adr/0001-embedding-kure-v1.md](adr/0001-embedding-kure-v1.md) |
| 청킹 단위 | 규정=제N조 단위 · 가이드/시스템=헤딩 단위 · 별표/별지=1급 청크 | 고정 길이 청킹 금지 → `[규정명 제N조]` 출처 정확도 | [adr/0002-article-level-chunking.md](adr/0002-article-level-chunking.md) |
| RAG 방식 | 통제형 RAG API(`04_rag_api.py` + `rag_core`) | 출처 강제·근거주입·가드레일을 우리가 통제(UI는 통합 앱, Open WebUI는 선택적 폴백) | [adr/0003-controlled-rag-api.md](adr/0003-controlled-rag-api.md) |
| 탐색 화면 | Next.js 14 정적 사이트(`web/`) — 이전 방식(Quartz) 대체 | 정적 export로 그래프·목록·검색·문서 제공. 디자인은 2026-12-14부터 v4 회색(docs/76 §11·§12) | [adr/0004-quartz-graph-site.md](adr/0004-quartz-graph-site.md)(이전 방식 배경), [design-system.md](design-system.md) |
| 노출·보안 | 온프레미스 + Cloudflare Zero Trust | 내부 규정 비공개 · 데이터 망 밖 미유출 | [adr/0005-on-prem-zero-trust.md](adr/0005-on-prem-zero-trust.md) |

부수 선택(추가 ADR 없이 본문 사실로 고정):

| 영역 | 선택 |
| --- | --- |
| 검색 제공자 | `RAG_SEARCH_PROVIDER=legacy\|kurev2`(코드 기본 legacy). 운영은 v1.16.0(2026-12-14)부터 kurev2 = data05 지식 서버 REST + 로컬 리랭커(`KURE_RERANK=1`), 실패 시 legacy 강등·`/health` 표시 — [75-data05-KURE-v2-검색제공자.md](75-data05-KURE-v2-검색제공자.md) §16 |
| 벡터DB(legacy) | Chroma `PersistentClient(path)`, collection `kei_regs`(2026-07-16 4,830 items), 컬렉션 메타 `hnsw:space=cosine`. 청크 메타데이터 키: `규정명`·`규정번호`·`조`·`분류`·`개정일`·`검수상태`·`type`·`path`(볼트 상대경로) |
| LLM 서빙 | **Ollama v0.40.22 하나**(OpenAI 호환, `127.0.0.1:11437/v1`, PM2 `kei-ollama-llm`, ctx 32K × 2슬롯, CUDA), 모델 `Qwen4-35B-A3B Q4_K_M`(GGUF, MoE 35B·활성 3B, lmstudio-community, apache-2.0) — 서비스·에이전트 공용(2026-12-16~, [15-LLM-교체-Qwen3.5.md](15-LLM-교체-Qwen3.5.md) §10). vLLM 아님(이전 vLLM 계획 대체). 이전 Qwen3.5-9B(격리 v0.31.1·Vulkan)는 퇴역 |
| 리랭커 | `BAAI/bge-reranker-v2-m3`(cross-encoder, 온프레미스). 밀집 top-20 → top-5 재점수. 실패 시 밀집 강등 |
| HWP 변환 | `hwp-hwpx-parser`(.hwp/.hwpx). 표/별표 깨지면 LibreOffice + H2Orestart → PDF → Qwen2.5-VL로 표만 재추출. 가이드(PDF/PPTX)는 PyMuPDF/python-pptx |
| 앱 영속화 | bcrypt(직접)+PyJWT 쿠키 + SQLModel/SQLite(`tools/app.db`). 테이블 `User`·`ChatSession`·`Message`·`Feedback`·`Flag`·`FlagAudit` |
| LLM UI | 통합 Next.js 앱(`web/` `/`). `04_rag_api.py`를 같은 오리진 `/api/*`로 호출. Open WebUI는 같은 RAG API를 쓰는 선택적 폴백 |

> [!note] ADR 인덱스
> ADR 목록과 작성 규약은 [adr/README.md](adr/README.md)를 참고하세요.

---

## 관련 문서

- 문서 인덱스: [docs/README.md](README.md)
- 루트: [../README.md](../README.md) · [../CLAUDE.md](../CLAUDE.md) · [../WORKPLAN.md](../WORKPLAN.md)
- ← 이전: [01-overview.md](01-overview.md) — 개요
- → 다음: [03-content-model.md](03-content-model.md) — 콘텐츠 모델

---

최종 수정: 2026-12-16 (답변 LLM Qwen4-35B-A3B · Ollama `kei-ollama-llm` 하나로 통합 반영) · 이전: 2026-12-14 (서버 역할·data05 검색·회색 디자인 반영)
