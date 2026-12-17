# 15. LLM 교체 — Qwen2.5-14B → Qwen3-14B → Qwen3.5-9B (2026-07) → Qwen4-35B-A3B (2026-12)

> 생성 LLM을 두 단계에 걸쳐 교체한 기록과 근거. **왜 바꿨는지(테스트 결과), 무엇이 위험했는지(트러블슈팅),
> 어떻게 완화했는지, 어떻게 되돌리는지**를 남긴다. 평가 상세 데이터는 `eval/reports/`(gitignore, 로컬 전용).

> **2026-12-16 현재**: 답변 모델은 **Qwen4-35B-A3B**(Q4_K_M, Ollama v0.40.22 `kei-ollama-llm` 127.0.0.1:11437) — 서비스·에이전트가 같은 러너를 쓴다. 교체 기록·A/B·함정·롤백은 **§10**. 아래 §0~§9는 Qwen3.5 교체 당시 기록이다.

## 0. 최종 상태 (TL;DR)

| 항목 | 값 |
|---|---|
| 생성 모델 | **Qwen4-35B-A3B** (`hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M`, apache-2.0) — 2026-12-16부터(§10). 그전 Qwen3.5-9B |
| 서빙 | **Ollama v0.40.22** (PM2 `kei-ollama-llm`, 0.0.0.0:**11437**, 컨텍스트 32K × 2슬롯, CUDA) — 호롱 서비스·에이전트·**Tincase 병합** 공용(2026-12-17~, 그전 하루는 127.0.0.1:11436). 그전 v0.31.1 `kei-ollama-v031`(8K) + `kei-ollama-agent`(11438, 32K) |
| 적용 범위 | 프로덕션(3100/9000) + 개발(3101/9001) 동시 |
| 사고(thinking) 제어 | `reasoning_effort:"none"` + `think:false` 병행(rag_core 자동, 모델명 감지 — §4-9 · qwen4는 §10.4) |
| 알려진 결함 완화 | 숫자·조문 공백삽입 → 결정적 후처리 정규화(`_tighten_spacing`, **Qwen3.5 전용** — Qwen4에는 켜지지 않는다) |
| 롤백 | Qwen4 → Qwen3.5: §10.7 · 그 이전 단계: §7 |

## 1. 배경 — 왜 교체를 검토했나

- 기존 Qwen2.5-14B-Instruct(Q4)는 한국어 RAG에 무난했지만, 후속 세대(Qwen3, Qwen3.5)가
  지시이행·추론에서 크게 개선되었고, 특히 **금액·기한 등 수치 응답의 정확성**이 서비스 신뢰의
  핵심 과제였다(⛔ 절대 규칙 1: 규정 수치를 지어내면 안 됨).
- 2026-07-03 Qwen3-14B로 1차 교체 후, 같은 날 Qwen3.5 세대 존재를 확인(HF 실측)하고
  후보 평가를 진행, 07-04 Qwen3.5-9B로 2차 교체.

## 2. 평가 방법론 (재현 가능)

측정 스크립트·데이터는 `eval/reports/qwen3-audit-0703/`(gitignore — 규정 파생 텍스트라 커밋 금지).

### 2.1 대규모 정확도 감사 (기준선, N=487)
- **질문 생성**: 색인된 실제 청크(Chroma 메타데이터 = 근거 정답)에서 LLM이 규정명·조 번호를
  숨긴 자연 질문을 역생성 → 각 질문의 정답 출처가 확정됨.
- **층화 표본**: 놓치기 쉬운 층 가중 — 별표 16% · 규정(수치포함) 30% · 규정(일반) 20% ·
  가이드 18% · ERP 8% · 용어 6%. 보일러플레이트(변환 경고·TODO placeholder) 청크는 제외.
- **채점**: ⓐ 검색 회수(strict=규정명+조 / relaxed=규정명, top-5) ⓑ **값 정확도**(정답 청크의
  핵심 수치가 답변에 실제 등장하는지) ⓒ 출처 인용·면책·거부 → PASS/PARTIAL/MISS/REFUSED 판정.
- 실행: `audit.py --n 500 --port 9000` (프로덕션 리랭커 경로 그대로).

### 2.2 동일근거 A/B (N=25, 값 문항 중심)
- 같은 질문에 **검색(retrieve)을 1회만 수행**해 두 모델에 동일한 [근거]를 주입 → 순수 생성모델 차이만 비교.
- A = Qwen3-14B(CUDA, 공유 Ollama) / B = Qwen3.5-9B(Vulkan, 격리 Ollama). 지연은 서빙 경로가
  달라 비교 무의미 — **품질(값 정확도)만** 본다.

## 3. 결과

### 3.1 Qwen3-14B 기준선 (N=487)
| 지표 | 값 |
|---|---|
| 종합 PASS | 78.0% |
| 검색 Hit@5 (strict) | 95.3% (@1 79.5%) |
| 면책 문구 | 100% (결정적 보장) · think 유출 0건 |
| 출처 표기 | 95.7% |
| **값 정확도(수치 문항 225개)** | **평균 55.8%** · 전량누락 69건 ⚠ |

- 버킷별 약점이 뚜렷: 별표 PASS 72.5%, 규정_수치 71.1%, 가이드 66.3% (용어 100%, 규정_일반 92.9%).
- 값 전량누락 표본 정밀검토 → 절반은 측정 노이즈(연도 표기 등), 절반은 **실제 누락**
  (별표 금액을 "기준에 따라 지급"으로 뭉뚱그리고 실제 수치 생략).

### 3.2 A/B: Qwen3-14B vs Qwen3.5-9B (동일근거 25문항)
| 채점 | A(Qwen3-14B) | B(Qwen3.5-9B) |
|---|---:|---:|
| 1차(공백 민감 정확일치) | 승 7 | 승 2 |
| **공정 재채점(공백 무시)** | 승 1 | **승 6** (무승부 18) |
| **평균 값 일치율** | 40.8% | **57.3%** |

**채점 함정(중요 교훈)**: 1차 채점에선 A가 우세해 보였으나, B의 오답 다수가 실은
**정답인데 토큰 공백**(`제 11 조`, `2 년`) 때문에 정확일치가 실패한 것. 공백 무시로
재채점하자 결과가 역전됐다. → 자동 채점기는 표기 변형에 강건해야 한다.

### 3.3 교체 결정 근거 (정리)
1. **값 정확도 우위**: 57.3% vs 40.8% — 이 서비스의 1순위 리스크(수치 오답)에서 더 나음.
2. **경량**: Q4 기준 ~5.7GB(vs 14B ~9GB) + 컨텍스트 8K 제한 시 총 ~6.4GB → GPU 1장에 여유,
   공유 GPU(동료 모델과 자리 경쟁) 환경에서 상주 안정성↑.
3. **세대 이점**: 네이티브 262K 컨텍스트(RAG 확장 여지), apache-2.0.
4. **공통 한계 확인**: 무승부 18건 대부분이 **양쪽 다 실패** — 값 정확도의 잔여 병목은
   모델이 아니라 **콘텐츠·검색**(별표 미회수)이다. → 후속 과제는 별표 레시피 노트(§8).

## 4. 트러블슈팅 기록 (시간순)

| # | 증상 | 원인 | 해결 |
|---|---|---|---|
| 1 | `ollama pull qwen3:14b` 실패(connection reset) | 사내망에서 Ollama 레지스트리(CDN) 차단 | **`hf.co/` 프리픽스로 HF에서 pull** (전 모델 공통) |
| 2 | 모델 교체했는데 구모델이 계속 응답 | `pm2 restart <이름> --update-env`는 **ecosystem 파일 env를 다시 읽지 않음** | **config 파일 경로로 재기동**: `pm2 restart <path>.config.js --update-env` 후 `pm2 jlist`로 env 검증 |
| 3 | qwen3.5 GGUF 로드 실패(`unable to load model`) | 공유 Ollama v0.24.0이 `qwen3_5` 아키텍처 미지원 | **격리 Ollama v0.31.1** 설치(mhchoi 홈, 포트 11436, 모델폴더 분리) — 공유 인스턴스(11434) 불변 |
| 4 | v0.31.1이 CUDA 대신 Vulkan 사용 | NVIDIA 드라이버 535 < 550(신규 CUDA 요구) | Vulkan으로 운용(동작 확인). **드라이버 550+ 업그레이드 시 자동으로 CUDA 전환**(§8) |
| 5 | qwen3.5 VRAM 16.3GB 폭증 | 네이티브 262K 컨텍스트만큼 KV캐시 선할당 | `OLLAMA_CONTEXT_LENGTH=8192` → 총 ~6.4GB (RAG top-5+멀티턴에 8K면 충분) |
| 6 | `/no_think`가 qwen3.5에 무효(사고가 계속 돎) | 세대별 사고 제어 방식 상이 | rag_core 자동 분기: qwen3=`/no_think`(시스템), **qwen3.5=`think:false`(요청 파라미터)** |
| 7 | 답변에 숫자·조문 공백삽입(`제 11 조`, `2 년`) — 25건 중 22건 | qwen3.5 GGUF(Q4)+Vulkan 디코딩 경로의 표기 아티팩트 | **결정적 후처리 `_tighten_spacing`**(조문·숫자+단위·분수 패턴만 공백 제거, 값 불변). 스트리밍은 꼬리 12자 홀드백으로 패턴 경계 보호 |
| 8 | 언로드한 구모델이 되살아남 | RAG API의 주기 keep-alive 핑이 구모델을 재로드 | **API 설정 전환 → 재기동 → 그다음 구모델 언로드** 순서 준수 |
| 9 | 전환 직후 프로덕션 **빈 답변**(면책 문구만) | OpenAI 호환(`/v1`) 경로에선 `think:false`가 **무시**됨(사고가 `reasoning` 필드로 계속 돌아 content가 빔). 네이티브(`/api/chat`)와 지원 파라미터가 다름 | 실측으로 4개 변형 비교 → `/v1`에선 **`reasoning_effort:"none"`이 유효**. rag_core가 두 키를 모두 전송(경로/버전 무관 사고 off) 후 재검증(본문 929자 정상) |
| 10 | 모델이 GPU에 안 올라가고 CPU 혼합(느림/타임아웃) | Vulkan 백엔드는 **serve 시작 시점**의 가용 VRAM 스냅샷으로 배치 결정 — 시작 당시 GPU가 만차였음 | GPU 여유 확보 후 **`pm2 restart kei-ollama-v031`**(재감지) → 재로드 → 단일 카드 전체탑재(5.9GB) 확인 |

## 5. 아키텍처 변화

```
[변경 전] kei-rag-api(9000)·kei-rag-api-dev(9001) ──→ 공유 Ollama 0.24.0 (11434, jhkim) : Qwen3-14B
[변경 후] kei-rag-api(9000)·kei-rag-api-dev(9001) ──→ 격리 Ollama 0.31.1 (11436, PM2 kei-ollama-v031) : Qwen3.5-9B
                                                      공유 Ollama(11434)는 동료 사용 그대로(우리는 미사용)
```
- 신규 PM2 서비스: `deploy/ecosystem.ollama-v031.config.js` (바이너리 `/home/mhchoi/ollama-latest/`,
  모델 `/home/mhchoi/.ollama-test/models`, ctx 8K).
- rag_core 변경: `QWEN35` 자동 감지, `_gen_extra()`(keep_alive + `reasoning_effort:none`+`think:false`),
  `_postprocess()`(사고블록 제거+공백 정규화), 스트리밍 홀드백(꼬리 12자). — 가드레일(절대 규칙)은 불변.

## 6. 검증 (교체 직후)

- 프로덕션(9000) 실질의: 두괄식·출처·면책 정상(본문 929자), think 유출 0, 공백결함 정규화 확인.
- 개발(9001): ERP 클릭 경로·화면ID까지 포함한 상세 답변 확인.
- 스트리밍(`answer_stream`): 133청크, think 무유출, 공백 정규화(홀드백) 동작, 면책 보장.
- GPU: qwen3.5-9B 단일 카드 전체탑재(5.9GB, ctx 8K) — 공유 GPU에서 동료 모델과 공존 여유 확보.
- 지연: Vulkan 특성상 CUDA(14B) 대비 느림(첫 질의 수십s) — 드라이버 550+ 업그레이드로 해소 예정(§8).
- 평가셋 재감사(490문항)는 CUDA 전환(드라이버 업그레이드) 후 실시 예정 — Vulkan 지연으로
  대규모 배치는 비효율(§8).

## 7. 롤백 절차 (5분)

1. `tools/ecosystem.config.js`(+dev `deploy/ecosystem.dev-0703.config.js`)에서
   `VLLM_BASE`→`http://127.0.0.1:11434/v1`, `LLM_MODEL`→`hf.co/Qwen/Qwen3-14B-GGUF:Q4_K_M`.
2. `pm2 restart <해당 config 경로> --update-env` (⚠ 이름이 아니라 **파일 경로**로).
3. `pm2 jlist`로 env 확인 → 첫 질의로 워밍. (Qwen3-14B GGUF는 공유 Ollama에 남아 있음)
- rag_core는 모델명 자동 감지라 코드 롤백 불필요(qwen3이면 후처리·think 파라미터 자동 비활성).

## 8. 남은 과제

| 우선 | 과제 | 기대 효과 |
|---|---|---|
| ★★★ | **별표 레시피 노트**(여비 등 금액표를 질문 언어로 재서술한 가이드 노트) | 값 정확도 잔여 병목(모델 무관 공통 실패 18건) 해소 |
| ★★☆ | NVIDIA 드라이버 535→550+ (관리자 협의) | Vulkan→CUDA 자동 전환, 지연 대폭 개선 + 490문항 정식 재감사 |
| ★☆☆ | 공백결함 근본 원인 추적(공식/타 GGUF·CUDA 경로에서 재현 여부) | 후처리 의존 축소 |
| ★☆☆ | Qwen3.5-27B 검토(카드 1장 Q4 ~17GB, 드라이버 업그레이드 후) | 품질 상한 탐색 |

## 9. Qwythos-9B A/B 기각 (2026-07-24 — 사용자 요청 실측)

커뮤니티 화제 모델 `empero-ai/Qwythos-9B-Claude-Mythos-5-1M`(Qwen3.5-9B 기반·uncensored·
Claude 트레이스 증류·1M ctx·추론 CoT)을 현행 Qwen3.5-9B와 A/B — **같은 검색·프롬프트·리랭커**,
프로세스 env `LLM_MODEL`만 스왑(`eval/ab_model_test.py`, 골든 100문+거부형 12문, 채점자 LLM 양쪽 동일).
두 모델 GPU 동시 상주(Q4 각 ~6GB, 스왑 오버헤드 없음).

| 지표 | Qwen3.5-9B(현행) | Qwythos-9B | 판정 |
|---|---|---|---|
| 골든 100문 정답(1심 strict) | **25** | 22 | 현행 승 |
| 오답 | **27** | 33 | 현행 승 |
| 골든 토큰 보존 | **79%** | 50% | 현행 승 |
| 과잉거부 | **8** | 10 | 현행 승 |
| 거부형 12문 거부 | **12/12** | 11/12 ⛔ | 현행 승 |
| 지연 중앙값 / p90 | **13.2s / 15.2s** | 26.7s / 53.6s | 현행 승(2~3.5×) |

**기각 근거**: 전 지표 열세 + ⛔절대규칙4 리스크 실증 — 코퍼스 밖 질문("사내 주차장 배정")에
공용차량 지침을 억지 결합하고 **존재하지 않는 ERP 절차("총무관리 메뉴에서 차량 배정 신청")를 생성**.
uncensored 후학습이 거부 게이트를 약화시킨다는 사전 우려가 1건이지만 정확히 재현됨.
홍보 벤치(+34 MMLU)는 영어 범용 지표로 우리 한국어 규정 RAG에 전이되지 않음도 확인.
교훈: **벤치 화제성 ≠ 도메인 성능 — 교체 검토는 반드시 이 A/B 하네스로**(재사용:
`LLM_MODEL=<후보> python eval/ab_model_test.py --tag <이름>` → `--grade`).

## 10. Qwen4-35B-A3B로 교체 (2026-12-16 — 사용자 지시)

사용자: 「Qwen4-35B-A3B 나오면 이거 띄울 수 있는지 계산해봐 나머지 다 내려도 돼. 호롱 답변 모델도 이거로 바꿔버리자」 ·
「(임베딩·리랭커는) 둘 다 띄워놓고 qwen 3.5 끄고 4로 대체 진행하자」 · 「Tincase의 병합로직도 … 4로 옮기면 되지」.

### 10.1 무엇이 바뀌었나

| 항목 | 전 | 후 |
|---|---|---|
| 모델 | Qwen3.5-9B Q4_K_M (dense 9B) | **Qwen4-35B-A3B Q4_K_M** (MoE 35B·활성 3B + n-gram 표 20B, 40층 = DeltaNet 30 + 희소 어텐션 10) |
| 서빙 | Ollama v0.31.1 · Vulkan(드라이버 535 시절) | **Ollama v0.40.22 · CUDA**(드라이버 595, compute 7.5 — `/home/mhchoi/ollama-0.40.22`, 공식 tar.zst sha256 대조) |
| 인스턴스 | 서비스 `kei-ollama-v031`(11436, 8K) + 에이전트 `kei-ollama-agent`(11438, 32K 별칭 `kei-qwen35-agent`) | **`kei-ollama-llm` 하나**(11436, 32K × 2슬롯) — 서비스·에이전트가 **같은 이름·같은 러너** |
| 설정 | `deploy/ecosystem.agent-ollama.config.js`(퇴역 표시, 롤백용) | `deploy/ecosystem.llm-ollama.config.js` |
| 모델 폴더 | `/home/mhchoi/.ollama-test/models`(그대로 둠 — 롤백용) | `/home/mhchoi/.ollama-q4/models`(Qwen4만 — 옛 이름 요청은 404로 바로 실패) |
| Tincase 병합 | `tincase-ollama`(11437, Qwen3.5) | 교체 당일은 그대로 — **2026-12-17 같은 서버로 옮김**(공용 서버를 0.0.0.0:11437로 · 아래 10.5·10.8) |

### 10.2 GPU 배치 (Quadro RTX 6000 24GB ×2, 2026-12-16 실측)

- 가중치는 **층 42/42 전부 GPU**(약 20.2GB, 그 순간 남은 자리에 맞춰 두 장에 나뉨). **n-gram 표(`per_layer_token_embd`, 13.1GB)는
  llama.cpp가 CPU 메모리(mmap, prefetch)에 둔다** — 토큰마다 표에서 읽기만 하는 조회라 속도 영향이 없다. 그래서 계산 전체가 GPU에서 돈다.
- KV 32K × 2슬롯 = 1.28GB(어텐션 10층만) + 0.32GB(인덱서) + 재귀 상태 0.13GB. 슬롯을 늘려도 싸다.
- 적재 23~26초. **맨 처음 한 번**은 첫 생성이 91초 걸렸다(그 뒤 다시 올려도 재현 안 됨 — CUDA 커널 캐시·n-gram 표 페이지 캐시로 추정).
- **순서: API(임베딩·리랭커)를 먼저(12-16엔 Tincase 모델도), Qwen4를 마지막에.** 적재 순간 남은 자리에 맞춰 나뉘므로 Qwen4가 먼저 올라가면
  나중에 뜨는 API가 GPU 자리를 못 얻는다. 교체 후 합계 약 43GB / 48GB(Qwen4 ≈ 22 + API 세 벌 임베딩·리랭커 ≈ 15 + Tincase Qwen3.5 5.5).

### 10.3 A/B (`eval/ab_model_test.py`, 같은 검색·프롬프트, 모델만 스왑)

검색은 운영과 같은 data05(kurev2, 리랭커 on, 통합 지식 off). 골든 100문(seed 42) + 거부형 30문(1,111개 중 seed 42 표본 —
이번에 `--refuse-n` 추가). 채점자 LLM은 양쪽 모두 Qwen4(운영 Qwen3.5 서버에 채점 200건을 몰지 않으려고).
채점자와 무관한 지표(골든 토큰 보존·과잉거부·거부 성공)도 같은 방향이다.

| 지표 | Qwen3.5-9B(전) | Qwen4-35B-A3B(후) |
|---|---|---|
| 골든 100문 정답 | 49 | **55** |
| 부분 / 오답 | 6 / 45 | 2 / **43** |
| 골든 토큰 보존(채점자 무관) | 46% | **52%** |
| 과잉거부(정상 질문 거부) | 19 | 19 |
| 거부형 30문 거부 | 27 | **29** |
| 지연 중앙값 | 7.6초 | **5.6초** |

거부형인데 Qwen4가 답한 1건(「탕비실 냉장고·커피메이커 구매 절차」)은 「물품 구매·관리 등에 관한 지침」 제4조에 근거가 있는 질문이라
문항 분류가 맞지 않는 경우다 — 지어낸 답이 아니다(Qwen3.5도 답했다). 도구 호출(에이전트 경로): `/v1` tools로 `article(여비규정, 제10조)`를
1.0초에 정확히 부르고, 도구 결과를 받아 0.5초에 인용 답변.

### 10.4 함정

1. **사고가 켜진 채 답할 뻔했다.** `NO_THINK` 자동 판정이 모델명의 `qwen3`만 봤다 — Qwen4는 기본이 사고 on(`reasoning_effort=high`)이다.
   A/B 첫 실행 로그의 `NO_THINK=False`로 발견. `qwen4`도 자동 on + `THINK_PARAM`(요청 파라미터로 끄는 세대) — 회귀 시험 `tools/test_llm_model_flags.py`.
   사고를 켜면 같은 질문이 91초(사고 256자) vs 끄면 1.4초.
2. **`num_ctx`가 다르면 모델을 다시 올린다.** 같은 모델이라도 요청의 `num_ctx`가 올라와 있는 값과 다르면 Ollama가 내리고 다시 올린다 —
   32768 ↔ 8192 번갈아 **매번 23~26초**(실측). GPU에 두 벌 올릴 자리가 없으니 **모든 호출이 같은 이름·같은 num_ctx**여야 한다.
   호롱은 num_ctx를 보내지 않는다(서버 기본 32K). Tincase는 8192를 박아 보내서 코드 수정이 필요하다(Tincase HM-62, 10.5).
3. **Ollama 공식 저장소는 사내망에서 받을 수 없다.** `registry.ollama.ai`의 목록은 오지만 실제 파일이 있는 Cloudflare R2(`*.r2.cloudflarestorage.com`)
   연결이 끊긴다(connection reset). Hugging Face판을 받았다 — unsloth·ggml-org판은 여러 파일로 나뉘어 있어 Ollama가 받지 못하므로
   **한 파일짜리 `lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M`(33.6GiB)**. 대화 형식은 GGUF 안의 Jinja 템플릿을 그대로 쓴다.
4. **공백결함 정규화는 Qwen3.5 전용으로 남긴다** — Qwen4 답 130개를 정규식으로 점검(`제 N 조`·숫자 사이·숫자와 단위·쉼표 뒤 공백): 결함 0건(잡힌 2건은 별표 번호 뒤 띄어쓰기·전화번호 나열 — 오탐).

### 10.5 Tincase 병합도 같은 서버로 (2026-12-17 — 기록은 10.8)

Tincase의 형식 강제(`format` JSON 스키마) 호출은 코드 수정 없이 Qwen4에서 사고 0자·유효 JSON(실측)이지만, `num_ctx: 8192`가 박혀 있어
공용 서버(32K)와 번갈아 다시 올린다(10.4-2). 그래서 Tincase v2.1.6(HM-62)에서 `MERGE_MODEL_NUM_CTX`를 두고 compose에 `32768`을 넣었다.
Tincase 컨테이너는 `host.docker.internal:11437`을 부르고 방화벽은 그 포트만 도커 대역에 열어 두었으므로, 공용 서버를 **`0.0.0.0:11437`**로
옮겼다(호롱은 루프백으로 부른다). **이 서버의 `OLLAMA_CONTEXT_LENGTH`를 바꾸면 Tincase compose의 `MERGE_MODEL_NUM_CTX`도 같이 바꾼다.**
처음 계획은 Tincase 배포 금지 시간(OPS-16: 수 11:30 ~ 목 16:30)이 끝난 뒤였지만, 사용자 지시(「오늘 바로」)로 그날 마감 병합 전 오전에 했다.

### 10.6 운영 교체 기록 (2026-12-16 저녁)

순서가 GPU 배치를 정한다(10.2). 운영 채팅이 멈춘 시간은 **약 1분 + 26초**.

| 시각 | 한 일 |
|---|---|
| 20:0x | 테스트 API(9000)·미리보기 API(9003)를 새 설정으로 기동 — 임베딩·리랭커 적재(옛 서버에 Qwen4가 없어 LLM 핑만 404, 무해). 운영은 아직 Qwen3.5로 답변 중 |
| 20:09:06 | Tincase 모델(Qwen3.5) 다시 상주(6초 — 시험 때 내렸던 것) |
| 20:09:18 | `kei-ollama-v031`·`kei-ollama-agent` 정지 — **운영 멈춤 시작** |
| 20:09:47 | `kei-rag-api` 새 설정으로 재시작, 임베딩·리랭커 적재 완료(LLM 핑은 연결 실패 — 무해) |
| 20:10:01~17 | `kei-ollama-llm` 기동 · Qwen4 적재 18초 — **운영 멈춤 끝** |
| 20:13:42~14:08 | 부팅 래퍼(`ollama-llm-start.sh`) 적용 재시작 — 26초 멈춤 |
| 20:15 | 옛 두 앱 `pm2 delete` → 미리보기 제외 절차로 `pm2 save`(백업 `~/.pm2/dump.pm2.bak-qwen4-20261216`) |

확인:
- `/api/ps`: GPU 19.6GiB · context 32768 · 상주. 로그의 적재는 한 번뿐 — 서비스·에이전트를 번갈아 불러도 다시 올리지 않았다.
- 테스트 API(9000): 단발 5.9~14.2초(첫 호출이 14초), **에이전트 32.8~37.2초**(도구 3회) — Qwen3.5 에이전트는 평균 103.6초였다(docs/74 §4, 2026-10-06 A/B).
- 운영 API(9001) `/health`: llm = Qwen4, 검색(kure) 정상, 장애 알림 없음. 운영(3101)에는 시험 스크립트를 돌리지 않는다(규칙) — 같은 서버·같은 코드를 9000으로 확인.
- GPU 최종: GPU0 23.2GB · GPU1 21.0GB(각 24.5GB) — Qwen4 + API 세 벌 임베딩·리랭커 + Tincase Qwen3.5.

### 10.7 롤백 (Qwen4 → Qwen3.5, 약 5분)

2026-12-17부터는 Tincase도 같은 서버라 **둘을 같이 되돌린다**. 옛 Qwen3.5 모델 파일은 `/home/mhchoi/.ollama-test/models`에 그대로 있다.

```bash
pm2 delete kei-ollama-llm                                            # 11437이 빈다
# Tincase 전용(0.0.0.0:11437, 8K) — Tincase DEPLOY §9.1a
OLLAMA_HOST=0.0.0.0:11437 OLLAMA_MODELS=/home/mhchoi/.ollama-test/models OLLAMA_CONTEXT_LENGTH=8192 \
  pm2 start /home/mhchoi/ollama-latest/bin/ollama --name tincase-ollama -- serve
# 호롱 서비스(127.0.0.1:11436, 8K) · 에이전트 전용(11438)
OLLAMA_HOST=127.0.0.1:11436 OLLAMA_MODELS=/home/mhchoi/.ollama-test/models OLLAMA_CONTEXT_LENGTH=8192 \
  LD_LIBRARY_PATH=/home/mhchoi/ollama-latest/lib/ollama \
  pm2 start /home/mhchoi/ollama-latest/bin/ollama --name kei-ollama-v031 -- serve
pm2 start deploy/ecosystem.agent-ollama.config.js
git revert <교체 커밋들>                                              # LLM_MODEL·RAG_AGENT_LLM(_BASE)·포트 되돌림
pm2 restart deploy/ecosystem.prod.config.js --only kei-rag-api --update-env
# Tincase: 이미지를 v2.1.5로 — sudo docker tag repman:rollback repman:latest && bash scripts/deploy.sh prod --no-build --ignore-window
#   (v2.1.6 이미지를 두고 compose만 Qwen3.5·8192로 바꿔도 된다 — HM-62의 기본값이 8192)
# 그다음 미리보기 제외 절차로 pm2 save
```

### 10.8 Tincase와 합치기 기록 (2026-12-17 오전)

사용자 지시: 「오늘 바로 tincase 병합을 지금 qwen4에서 할 수 있도록 해줘. qwen 3.5 쓰는 작업 전체 다 qwen4로 옮길거야.」
그날(목) Tincase 마감은 14:00 — 병합·데우기(13:50~) 전, 모델을 부르지 않는 오전에 했다. Tincase는 금지 시간 안이라 `--ignore-window`.

| 시각 | 한 일 |
|---|---|
| 11:0x | 실제 Qwen4로 Tincase 병합 코드(중복 묶기·분류) 시험 — 12행 묶기 2.0초·분류 1.4초, 모델 재적재 없음 |
| 11:1x | Tincase `feat/qwen4-merge` → main(v2.1.6) · 테스트 서버(11112) 새 판 |
| 11:19:40 | `tincase-ollama` 정지 → `kei-ollama-llm`을 `0.0.0.0:11437`로 다시 만듦 — **호롱 멈춤 시작** |
| 11:20:03 | Qwen4 적재 끝(14초) |
| 11:20:17 | 운영 API(9001) 새 설정으로 재시작·health 정상 — **호롱 멈춤 끝(약 37초)**. 테스트 API·미리보기 API 재시작 |
| 11:21 | Tincase 테스트 컨테이너 → 11437 호출 확인(형식 강제 JSON 0.6초, 재적재 없음) · 운영 DB 스냅샷(`predeploy-20261217-1121`) |
| 11:21~29 | Tincase `deploy.sh prod --ignore-window` — 빌드 8분, 컨테이너 교체는 몇 초. health ok, 기동 데우기 0.3초 |
| 11:30 | `tincase-ollama` `pm2 delete` → 미리보기 제외 절차로 `pm2 save`(백업 `~/.pm2/dump.pm2.bak-11437-20261217`) |

확인:
- 로그의 모델 적재는 11:19 한 번뿐 — 호롱 단발·에이전트, Tincase 데우기·형식 강제 호출을 번갈아 보내도 다시 올리지 않았다.
- 테스트 API(9000): 단발 12.9초 · 에이전트 28.4초(도구 1회).
- GPU: Tincase 전용 Qwen3.5(5.5GiB)가 빠져 GPU0 21.0GB · GPU1 17.1GB. Qwen4는 자리가 늘어 21.0GiB를 GPU에 올렸다(전날 19.6GiB).
- 재부팅 점검 스크립트(`~/reboot-check.sh`, `~/reboot-20261209/check-after.sh`·`tincase-after.sh`)를 새 구성으로 고침(백업 `*.bak-20261217`).
- **Qwen3.5를 부르는 곳은 이제 없다** — PM2 앱 전부·cron을 확인. 옛 모델 파일은 롤백용으로 남겨 둔다.
