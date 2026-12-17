<div align="center">

# 🏮 호롱 · KEI 행정 가이드

**사내 문서를 근거로 답하는 온프레미스 행정 도우미**<br/>
행정 업무를 처음 맡은 사람이 "이 업무 어떻게 처리하지?"라고 물으면, 사내 규정을 찾아 읽고 `[규정명 제N조]` 출처를 달아 답합니다.

[![배포](https://img.shields.io/badge/배포-온프레미스_100%25-3a3b3e)](#보안과-내부-전용)
[![LLM](https://img.shields.io/badge/LLM-Qwen4--35B--A3B_GGUF-3a3b3e)](#기술-스택)
[![검색](https://img.shields.io/badge/검색-사내_data05_지식_서버-3a3b3e)](#기술-스택)
[![웹](https://img.shields.io/badge/웹-Next.js_14-17181a)](#2-웹앱-web)
[![버전](https://img.shields.io/badge/운영-v1.16.0-17181a)](docs/60-브랜치-커밋-버전-규칙.md)
[![내부 전용](https://img.shields.io/badge/공개-내부_전용_🔒-8a1c1c)](#내부-전용-고지)

<p align="center">
  <b>한국어</b> &bull;
  <a href="README.en.md">English</a>
</p>

<img src="docs/img/gif/horong-intro.gif" width="880" alt="호롱 소개 페이지 — '물어보면, 문서가 답합니다' 첫 화면부터 유리 구슬과 백자 호롱 장면, 네 가지 약속, 문서 현황, 로그인 카드까지 스크롤">

<sub>로그인 전 소개 페이지 (2026-12-14 회색 디자인)</sub>

</div>

---

## 호롱은 이런 서비스예요

행정·회계·감사 일에서는 **틀린 답이 실제 사고**가 됩니다. 그래서 호롱은 그럴듯한 답보다 **틀리지 않는 답**을 먼저 생각합니다.

- **지어내지 않아요.** 근거에 없으면 "규정에서 확인되지 않습니다"라고 답합니다. 답에 나온 금액·기간·날짜가 근거에 없으면 코드가 ⚠️ 경고를 붙입니다(모델 재량이 아니라 결정적 검사).
- **모든 답에 출처가 붙어요.** 답 끝에 `[규정명 제N조]`가 붙고, 근거를 누르면 그 조문이 바로 열립니다.
- **찾고, 읽고, 점검한 뒤 답해요.** 관련 규정을 찾고 → 필요한 원문을 더 읽고 → 근거가 충분한지 점검하고 → 답을 쓴 뒤 → 근거와 다시 대조합니다. 이 과정이 화면에 한 줄씩 보이고, 끝나면 접힙니다.
- **낡은 조문과 깨진 표를 걸러요.** 삭제된 조문은 근거에서 내리고, 문서 변환 중 무너진 표의 숫자는 인용하지 않습니다.
- **사내에서만 돌아요.** 답변 생성·검색·재정렬이 전부 사내 서버와 GPU에서 돌고, 화면은 로그인한 직원만 볼 수 있습니다.
- **스스로 채점해요.** 매일 문제를 자동으로 내고 채점해 품질 게시판에 남깁니다.

## 사용법

로그인하면 왼쪽 메뉴에 **질문하기 · 문서 찾기 · 업무 도구**가 있습니다.

### 1. 질문하기

<img src="docs/img/gif/horong-ask.gif" width="880" alt="질문하기 — 질문을 입력하면 '관련 규정을 찾았어요', '원문을 읽는 중' 같은 준비 단계가 한 줄씩 보이고, 답이 오면 단계가 접히며, 근거 버튼으로 근거 패널을 연다">

1. 아래 입력창에 평소 말투로 묻습니다. 첫 화면의 상황 칩(첫 출장을 가요, 법인카드를 처음 써요 …)을 눌러도 됩니다.
2. 호롱이 일하는 단계가 한 줄로 보입니다 — 질문 살펴보기 → 관련 규정 찾기 → 근거 점검 → 원문 읽기 → 답변 작성 → 근거와 대조. 답이 끝나면 한 줄 요약으로 접히고, 누르면 다시 펼쳐집니다.
3. 답 아래 **근거 N개 · 조문 보기**를 누르면 오른쪽에 근거 패널이 열립니다. 근거를 누르면 원문이 그 조문 위치로 열립니다.
4. 답이 도움이 됐는지 👍/👎로 알려 주세요. 자주 틀리는 규정이 검수 순서 앞으로 올라갑니다.

### 2. 문서 찾기와 업무 도구

<img src="docs/img/gif/horong-tools.gif" width="880" alt="문서 찾기와 업무 도구 — 문서를 검색해 원문을 옆 창으로 열고, 서식 탭을 거쳐 업무 도구, 업무 한 장(국내출장 흐름), 업무 캘린더로 이동한다">

- **문서 찾기** — 규정·가이드·용어·사내 시스템 문서를 제목과 내용으로 검색하고, 왼쪽 필터로 좁힙니다. 목록을 누르면 페이지를 옮기지 않고 옆 창에서 원문을 읽습니다. **서식** 탭에서는 별지 서식을 찾아 PDF·HWP로 내려받고, **그래프** 탭에서는 문서끼리의 연결을 봅니다.
- **업무 한 장** — 출장·연차·법인카드처럼 자주 하는 업무를 준비 → 신청 → 결재 → 정산 → 보고까지 한 장으로 봅니다. 단계마다 근거 조문과 ERP 화면이 붙습니다.
- **업무 캘린더** — 이번 달 챙길 일과 1년 반복 일정을 달력 한 화면에서 봅니다.
- 그 밖에 **결재선 판정기 · 여비 계산기 · 기한 사전 · 개정 영향 분석 · 기안 도우미 · 품질 게시판 · 도움말 · 의견 보내기**가 있습니다.

화면별 자세한 설명은 [docs/73 화면 사용법](docs/73-화면-사용법.md)에 있습니다.

> [!note]
> 이 저장소는 공개라서, GIF에서 **답변 본문·근거 원문·문서 본문·지난 대화·캘린더 항목·ERP 화면 번호**는 처음 프레임부터 흐리게 가렸습니다. 버튼과 메뉴처럼 조작에 필요한 부분은 그대로 보입니다. 질문하기 GIF는 답을 기다리는 약 50초를 **8배 빠르게** 줄였고, 그 구간에는 오른쪽 위에 표시가 뜹니다.

---

## 한눈에 보는 구조

마크다운 볼트 `KEI-행정가이드/` 하나가 단일 진실원천입니다. 같은 문서를 사람이 둘러보는 **문서 화면**과, 질문에 답하는 **채팅**이 함께 씁니다.

```mermaid
flowchart LR
    U["직원 브라우저"] --> S["web/server.js<br/>로그인 게이트 · 정적 화면"]
    S -->|"/api/rag · /api/app"| A["RAG API<br/>tools/04_rag_api.py"]
    A --> AG["에이전트 하네스<br/>찾기 → 점검 → 원문 읽기 → 답변 → 검증"]
    AG --> L["Qwen4-35B-A3B<br/>사내 Ollama"]
    A --> K["사내 data05 지식 서버<br/>규정·가이드 검색 (REST)"]
    A -.->|"장애 시"| C[("Chroma 색인<br/>KURE-v1 + 리랭커")]
    A --> G["신뢰 게이트<br/>수치·표·삭제 조문·적용 범위"]
    A --> DB[("SQLite<br/>사용자·대화·근거·피드백")]
    V["볼트 KEI-행정가이드/"] -->|"빌드"| S
    V -->|"색인"| C
```

- 화면은 Next.js 14 정적 사이트입니다. `server.js`가 로그인을 확인하고, 로그인하지 않은 사람에게는 소개 페이지만 보여 줍니다([docs/44](docs/44-보안-로그인게이트.md)).
- 검색은 2026-12-14부터 사내 data05 지식 서버를 씁니다. 실패하면 이 저장소의 Chroma 색인으로 자동으로 내려갑니다([docs/75](docs/75-data05-KURE-v2-검색제공자.md)).
- 답변은 에이전트 하네스가 사내 모델로 만들고, 서비스와 같은 후처리·신뢰 게이트를 거칩니다([docs/74](docs/74-에이전트-답변.md)).

## 지금 상태 (2026-12-14, v1.16.0)

| 항목 | 상태 |
| --- | --- |
| 운영 | 🟢 v1.16.0 · 웹 3101(새 회색 화면) + 3100(바로 전 화면, 같은 데이터) · 운영 API 1개 |
| 검색 | 사내 data05 지식 서버의 규정·가이드 원문 검색 + 로컬 리랭커. 통합 지식(정리 카드·기록물 관행)은 미리보기에서 시험 중 |
| 답변 | 에이전트 경로(준비 단계 표시·접기) · Qwen4-35B-A3B GGUF · 모두 사내 GPU |
| 문서 | 599개 — 규정 원문 111 · 연구행정 가이드 76 · 용어 307 · 사내 시스템 68 · 대외업무 15 · 상위 법령(참고) 22 · 업무 한 장 16종 (문서 기준일 2026.06.19) |
| 디자인 | 흰·회·검 무채색 + 페이퍼로지 서체 · 소개 페이지 유리 장면([docs/76](docs/76-소개-청록유리.md)) |
| 검수 | ⏳ 사람 검수가 가장 큰 남은 일 — 검수 상태는 사람만 바꿉니다 |

버전 이력은 [docs/60 §3](docs/60-브랜치-커밋-버전-규칙.md), 기능별 진행 상황은 [docs/README.md](docs/README.md)에 있습니다.

---

## 빠른 시작 (개발자용)

> [!warning] 준비물
> - 규정 원본(`.hwp`/`.hwpx`)과 볼트 — 볼트는 내부 자료라 저장소에 없습니다. 구조 예시는 [vault-example/](vault-example/)를 보세요.
> - GPU 서버(사내 기준 Quadro RTX 6000 24GB×2)와 Ollama v0.40.22(`127.0.0.1:11437/v1`, 모델 `hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M`). 설정은 [deploy/ecosystem.llm-ollama.config.js](deploy/ecosystem.llm-ollama.config.js).
> - 웹 빌드는 **반드시 nvm Node 22** — Node 18은 `out/docdata/*.json` 생성이 조용히 실패해 문서 창이 깨집니다.

### 1) 파이프라인 (`tools/`)

```bash
git clone https://github.com/mooner92/KEIAdminSuperv.git && cd KEIAdminSuperv
git config core.hooksPath .githooks          # 내부 자료 커밋을 막는 훅 (1회)
git config core.quotepath false              # 한글 경로를 그대로 표시

python -m venv tools/.venv && . tools/.venv/bin/activate
pip install -r tools/requirements.txt

python tools/01_hwp_to_md.py --src <규정 HWP 폴더> --vault KEI-행정가이드      # 규정 원문 → 20_규정원문/
python tools/01b_autolink.py --vault KEI-행정가이드                            # 상호참조 → [[ ]] 링크
python tools/02_chunk_and_embed.py --vault KEI-행정가이드 --db tools/chroma    # 조문 단위 청킹 + KURE-v1 색인
python tools/03_rag_query.py --db tools/chroma --q "출장 여비는 어떻게 정산하나요?" --retrieve-only
```

가이드·ERP·용어집 변환, 조문 정제 인덱스(삭제 조문·정의어·기한·결재선), 별지 서식, 상위 법령까지 전체 명령은 [CLAUDE.md "실행 커맨드"](CLAUDE.md)와 [docs/04 파이프라인](docs/04-pipeline.md)에 있습니다.

### 2) 웹앱 (`web/`)

```bash
cd web && npm install
NEXT_PUBLIC_BUILD_ID=$(git rev-parse --short HEAD) VAULT_DIR=../KEI-행정가이드 npm run build   # → web/out/ (+ out/docdata/*.json)
```

`web/out/`은 `web/server.js`(의존성 없는 Node 서버)가 서빙합니다. ⛔ nginx로만 서빙하면 로그인 게이트가 사라지므로 `server.js`를 거쳐야 합니다.

### 3) 서빙 (PM2)

| 역할 | 웹 | API | 설정 파일 |
| --- | --- | --- | --- |
| **운영** (`main`) | `kei-guide` 3101 | `kei-rag-api` 9001 | `deploy/ecosystem.prod.config.js` |
| 바로 전 화면 (같은 운영 데이터) | `kei-guide-classic` 3100 | 운영 9001 | `deploy/ecosystem.classic.config.js` |
| **테스트** (`dev`) | `kei-guide-test` 3102 (평소 꺼 둠) | `kei-rag-api-test` 9000 | `deploy/ecosystem.test.config.js` |

- 환경 변수는 설정 파일이 정본입니다. `--update-env`로만 넣은 값은 다음 재시작 때 사라집니다.
- 새 기능은 `dev`에서 먼저 확인하고, 운영 반영은 `dev → main` 승격(태그 `v1.X.0`) 뒤 다시 `main → dev`로 합칩니다 — [docs/60](docs/60-브랜치-커밋-버전-규칙.md).
- 화면 검사 스크립트(`web/verify-*.mjs`)는 3199 미리보기를 기본으로 씁니다. ⛔ 3101·3100은 실데이터라 검사 스크립트를 돌리지 않습니다.

---

## 저장소 구조

```text
KEIAdminSuperv/
├── KEI-행정가이드/   🔒 볼트(단일 진실원천) — git에 올리지 않음. 공개 예시는 vault-example/
│   ├── 10_업무가이드/   쉬운 업무 설명(사람이 작성, 항상 원문 링크)
│   ├── 20_규정원문/     HWP 변환 원문 — 의역 금지
│   ├── 25_상위법령/     국가 법령·공통 규정(참고, 사내 규정 아님)
│   ├── 30_용어집/       개념 1개 = 노트 1개
│   ├── 40_시스템/       ERP 등 사내 시스템 사용법
│   ├── 50_대외업무/     대외 요구자료 반복 업무 통계(규정 아님)
│   └── 90_관리/         템플릿·개정 이력·변경 소식
├── tools/            파이프라인 01~02 · RAG API(04_rag_api.py) · rag_core · agent_core · kure_* · 테스트(test_*.py)
│   └── agent/        에이전트 하네스(kei_agent.ts, bun)
├── web/              Next.js 14 앱 · server.js(로그인 게이트) · verify-*.mjs(화면 검사)
├── eval/             일일 자가평가·평가 하베스트
├── deploy/           PM2 설정(운영·테스트·예전 화면)·배포 스크립트
├── design/           디자인 원본(호롱 브랜드)
├── docs/             설계·결정·진행 기록 (docs/README.md가 인덱스) · adr/ · runbooks/
├── specs/            기능 스펙
├── vault-example/    공개용 합성 볼트(실데이터 0)
├── CLAUDE.md         작업 규칙·실행 커맨드(개발 세션용)
└── SECURITY.md       데이터 분류·위협 모델·통제
```

## 문서 지도

전체 목록과 진행 상태는 [docs/README.md](docs/README.md)에 있습니다. 처음이라면 아래부터 보세요.

| 문서 | 내용 |
| --- | --- |
| [docs/01 개요](docs/01-overview.md) · [docs/02 아키텍처](docs/02-architecture.md) | 왜 만들었고 어떻게 짜여 있나 |
| [docs/03 콘텐츠 모델](docs/03-content-model.md) · [docs/04 파이프라인](docs/04-pipeline.md) | 볼트 구조와 변환·색인 흐름 |
| [docs/05 RAG 설계](docs/05-rag-design.md) · [docs/22 신뢰 게이트](docs/22-신뢰게이트.md) | 검색·근거 주입·가드레일 |
| [docs/74 에이전트 답변](docs/74-에이전트-답변.md) · [docs/75 data05 검색 제공자](docs/75-data05-KURE-v2-검색제공자.md) | 지금의 답변·검색 방식 |
| [docs/76 회색 디자인](docs/76-소개-청록유리.md) · [docs/design-system.md](docs/design-system.md) | 화면 디자인 원칙과 토큰 |
| [docs/73 화면 사용법](docs/73-화면-사용법.md) | 화면별 사용법 |
| [docs/06 배포](docs/06-deployment.md) · [docs/10 운영](docs/10-operations.md) · [docs/60 브랜치·버전](docs/60-브랜치-커밋-버전-규칙.md) | 서빙·승격·장애 대응 |
| [docs/07 보안](docs/07-security-governance.md) · [docs/44 로그인 게이트](docs/44-보안-로그인게이트.md) · [SECURITY.md](SECURITY.md) | 보안 정책 |
| [docs/53 문서 관리 규약](docs/53-문서관리-규약.md) · [docs/요구사항-처리대장](docs/요구사항-처리대장.md) | 문서를 언제 무엇을 고치는가 |
| [docs/adr/](docs/adr/README.md) | 되돌리기 어려운 결정 기록 |

## 기술 스택

| 영역 | 선택 | 비고 |
| --- | --- | --- |
| 답변 모델 | Qwen4-35B-A3B GGUF Q4_K_M | Ollama v0.40.22(`11437`, ctx 32K) 하나를 서비스·에이전트 답변이 같은 이름으로 쓴다 — [docs/15 §10](docs/15-LLM-교체-Qwen3.5.md) |
| 에이전트 | oh-my-pi 하네스(`tools/agent/kei_agent.ts`, bun) | 읽기 전용 도구만, 외부망 0 |
| 검색 | 사내 data05 지식 서버(REST) + `bge-reranker-v2-m3` | 장애 시 Chroma(`kei_regs`, KURE-v1) 밀집 검색 + 리랭커로 강등 |
| RAG API | FastAPI + uvicorn | `04_rag_api.py` = OpenAI 호환 `/v1` + 로그인·채팅 `/app` |
| 인증·기록 | bcrypt + PyJWT(httpOnly 쿠키) + SQLModel/SQLite | `tools/app.db`·`tools/.app_secret`은 git에 올리지 않음 |
| 웹 | Next.js 14 (Pages Router, 정적 export) · React 18 | 외부 UI 라이브러리 0 · 페이퍼로지(폴백 Pretendard GOV) self-host |
| 서빙 | `web/server.js` + PM2 | 로그인 게이트·CSP·같은 오리진 프록시 |
| 변환 | `hwp-hwpx-parser` · PyMuPDF · python-pptx | 표가 깨지면 LibreOffice + H2Orestart 경로 |

## ⛔ 절대 규칙

전체 규칙과 이유는 [CLAUDE.md](CLAUDE.md)에 있습니다.

1. **규정 내용을 지어내지 않는다.** 금액·한도·기한·조건을 추측해 쓰지 않는다. 원문이 없으면 `「TODO: 원문 확인」`을 둔다.
2. **원문층(`20_규정원문/`)은 의역하지 않는다.** 조문 구조를 그대로 지킨다.
3. **모든 가이드와 답변에 출처를 단다.** 답변 끝에는 `[규정명 제N조]`와 면책 문구를 둔다.
4. **"근거에 없으면 '규정에서 확인되지 않습니다'" 가드레일을 약하게 만들지 않는다.**
5. **내부 규정이다.** 어떤 화면도 인터넷에 공개하지 않는다.

## 보안과 내부 전용

- 공개 저장소에는 **코드만** 있습니다. 볼트·원본 HWP/PDF·DB·색인·키는 `.gitignore`로 막고, pre-commit 훅과 CI 검사가 한글 경로 유출을 막습니다.
- 서버 로그인 게이트(fail-closed) · 외부 출처 없는 CSP · 프록시 본문 상한 · 로그인 횟수 제한 · 관리자 fail-closed(`APP_ADMINS`가 비어 있으면 관리자 없음).
- 관리자도 다른 사람의 대화 본문을 읽는 경로가 없고, 통계는 본문 없이 여러 사용자 묶음으로만 보여 줍니다.
- 문서·예시·테스트에는 실제 규정 값(전결 금액 구간, 별표 금액, 기한 일수 등)을 쓰지 않고 누가 봐도 가짜인 값만 씁니다.
- 자세한 내용: [SECURITY.md](SECURITY.md) · [docs/07](docs/07-security-governance.md) · [ADR 0005](docs/adr/0005-on-prem-zero-trust.md)

## 내부 전용 고지

이 저장소는 KEI(한국환경연구원) 내부 서비스의 **코드**입니다. 서비스와 문서, 화면은 KEI 직원만 쓰며 인터넷에 공개하지 않습니다. 별도 오픈소스 라이선스를 부여하지 않습니다.

---

최종 수정: 2026-12-14 (v1.16.0 — 회색 리디자인, 사내 data05 지식 서버 검색, 사용법 GIF 3종으로 정리). 영어판은 [README.en.md](README.en.md)이며 한국어판이 정본입니다.
