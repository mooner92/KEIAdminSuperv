# 배포 — 하나의 볼트, 두 개의 웹 화면

```
        볼트 (마크다운 = 단일 진실원천 · git 아님 → Syncthing 동기화, 내부 전용)
        └──► web/ Next.js 14 한 앱 : [뇌] 문서 찾기(문서·서식·그래프) + [LLM] 출처 달린 채팅
             web/server.js(로그인 게이트) → RAG API(tools/04_rag_api.py) → Ollama(Qwen4-35B-A3B)
             운영 검색 = data05 지식 서버(adminkb) REST, 장애 시 로컬 Chroma로 강등
   data05lx(우분투)에서 PM2로 서빙 · 사내 전용 (인터넷 공개 금지)
```

> 참고: 초기 설계는 [뇌] Quartz + [LLM] Open WebUI·vLLM이었다. 2026-12-16 현재는 **Next.js 14 한 앱(`web/`, v4 회색 디자인 — docs/76 §11·§12, [docs/design-system.md](../docs/design-system.md))** 과
> **답변 LLM Ollama v0.40.22(`127.0.0.1:11437`, PM2 `kei-ollama-llm`)의 Qwen4-35B-A3B(Q4_K_M GGUF, 2026-12-16~ — [docs/15 §10](../docs/15-LLM-교체-Qwen3.5.md))** 이고, 운영 검색은 v1.16.0부터 data05 지식 서버(docs/75 §16)다. 아래 Quartz/vLLM/Open WebUI 절은 초기 설계 기록이며,
> 실제 현행 실행은 PM2 + `web/server.js`(정적 export 서빙 + `/api/*` 리버스 프록시 + **로그인 게이트 내장: JWT 쿠키 검증·CSP·XFF 위조 차단 — 레이트리밋·`[SECURITY]` 로그는 백엔드 `app_api.py`와 한 세트(docs/44) + `/forms-pdf/*` 별지 PDF 직결 서빙(docs/50)** — ⛔ nginx 단독 서빙으로 대체 금지)다.

## 서버 역할 — PM2 (2026-10-08 교체 · 2026-12-16 갱신)

| 포트 | PM2 | 무엇 | 설정 |
|---|---|---|---|
| `3101` | `kei-guide` | **운영 웹**(새 회색 디자인) → API 9001 | [`ecosystem.prod.config.js`](ecosystem.prod.config.js) — 작업트리 `/home/mhchoi/kei-dev-0703` = 브랜치 main |
| `9001` | `kei-rag-api` | **운영 API**(검색 `RAG_SEARCH_PROVIDER=kurev2`) | 〃 |
| `3100` | `kei-guide-classic` | **예전(초록) 화면 운영본** — v1.15.0 직전 빌드 복사본, 다시 빌드하지 않음 → API 9001(실데이터) | [`ecosystem.classic.config.js`](ecosystem.classic.config.js) |
| `9000` | `kei-rag-api-test` | **테스트 API** — 작업트리 `/KEIAdminSuperv` = 브랜치 dev | [`ecosystem.test.config.js`](ecosystem.test.config.js) |
| `3102` | `kei-guide-test` | 테스트 웹 → 9000 — **평소 꺼 둠** | 〃 |
| `11437` | `kei-ollama-llm` | **답변 LLM Ollama v0.40.22**(Qwen4-35B-A3B, ctx 32K × 2슬롯) — 서비스·에이전트 답변 · **Tincase 병합**(2026-12-17~, 컨테이너가 `host.docker.internal:11437`로) 공용, 0.0.0.0 바인딩·방화벽은 도커 대역만(docs/15 §10) | [`ecosystem.llm-ollama.config.js`](ecosystem.llm-ollama.config.js) (+ 시작 래퍼 [`ollama-llm-start.sh`](ollama-llm-start.sh)) |
| ~~`11438`~~ | ~~`kei-ollama-agent`~~ | **2026-12-16 퇴역** — 옛 에이전트 전용 Ollama(docs/74). Qwen3.5로 되돌릴 때만 | [`ecosystem.agent-ollama.config.js`](ecosystem.agent-ollama.config.js) (롤백용) |
| `3199`/`9003` | `kei-preview-web`/`kei-preview-api` | 미리보기(임시, `pm2 save` 안 함) — `web/verify-*.mjs` 기본 대상 | 레포 밖 |

- 운영·테스트 API의 서비스 답변과 에이전트 답변은 모두 같은 **Ollama v0.40.22(`127.0.0.1:11437`, PM2 `kei-ollama-llm`, Qwen4-35B-A3B)** 를 **같은 모델 이름**으로 부른다(2026-12-17부터 Tincase 병합도 같은 서버·같은 이름 — 그래서 0.0.0.0:11437) — 이름이나 num_ctx가 다르면 Ollama가 모델을 다시 올린다(23~26초, GPU에 두 벌 자리 없음). 재부팅 시 API(임베딩·리랭커)가 GPU를 먼저 잡고 Qwen4가 마지막에 올라가야 한다(`ollama-llm-start.sh`가 부팅 직후에만 120초 대기). 옛 `kei-ollama-v031`(v0.31.1, Qwen3.5-9B)은 퇴역 — 롤백은 docs/15 §10.7. ⚠ 공유 Ollama `11434`(v0.24.0, 동료 운용)는 미사용·변경 금지. ⚠ `11437`은 다른 앱(`tincase-ollama`, Qwen3.5) 것이다.
- ⛔ 3101·3100은 둘 다 실데이터 — `web/verify-*.mjs`를 돌리지 않는다.
- 옛 설정: `tools/ecosystem.config.js`·`ecosystem.dev-0703.config.js`는 기동을 막는 스텁이고, `web/ecosystem.config.js`는 옛 `kei-guide`(3100) 정의라 쓰지 않는다(예전 화면 운영본과 포트 충돌).
- 기동·재시작 커맨드는 각 설정 파일 머리말과 루트 `CLAUDE.md` "작업 방식"이 정본, 승격(dev→main) 절차는 docs/60 §4, 역할 교체 경위(2026-10-08 이전엔 3100=운영·3101=개발)는 docs/60 §6·§7.

### 레거시 v1.0.0 동결(재현 절차)

> ⚠ **기록용.** 레거시 슬롯(`kei-guide-legacy`/`kei-rag-api-legacy`, 3101/9001)은 회수됐고 그 포트는 2026-10-08부터 **운영**(`kei-guide`/`kei-rag-api`)이 쓴다(위 표) — `ecosystem.legacy-v1.config.js`를 그대로 띄우면 운영과 포트가 겹친다. 아래 동결 절차는 별도 스냅샷이 다시 필요할 때만, 포트를 바꿔서 참고.

`v1.0.0` 태그(= `main` 36dc3fc) 시점을 통째로 `/.legacy-v1/`에 굽는다. 동결 사본은 런타임 산출물
(out/docdata 규정 원문 · chroma · app.db · 세션키 포함)이라 **`.gitignore` 처리**되고, 설정 파일
(`deploy/ecosystem.legacy-v1.config.js`)만 레포에 추적된다.

```bash
git checkout v1.0.0                 # 동결할 시점
cd web && VAULT_DIR=../KEI-행정가이드 npm run build && cd ..   # out/ 재생성(필요 시)
rm -rf .legacy-v1 && mkdir .legacy-v1
cp -r web/out .legacy-v1/out            # 동결 프론트(정적 빌드)
cp web/server.js .legacy-v1/            # 정적 서버
cp tools/rag_core.py tools/app_api.py tools/04_rag_api.py .legacy-v1/   # 동결 백엔드
cp -r tools/chroma .legacy-v1/chroma    # 동결 벡터DB
# ⛔ 자격증명 저장소 사본 — 반드시 권한을 함께 잡는다(2차 스캔 F4, docs/65 §5).
#    plain cp는 원본의 당시 모드(0644)를 그대로 가져와, 같은 호스트의 다른 계정이
#    bcrypt 해시와 전 사용자 채팅을 통째로 읽을 수 있었다(2026-06-20부터 방치).
#    app_api의 _secure_db_perms는 DB_PATH 기준이라 이 사본은 대상 밖이다.
(umask 077 && cp tools/app.db tools/.app_secret .legacy-v1/)   # 동결 채팅DB·세션키
chmod 600 .legacy-v1/app.db .legacy-v1/.app_secret             # 사본 권한 확정(멱등)
pm2 start deploy/ecosystem.legacy-v1.config.js && pm2 save
```

검증: `curl 127.0.0.1:9001/health` → `{"status":"ok"...}`, `curl -o/dev/null -w '%{http_code}' 127.0.0.1:3101/` → `200`,
그리고 `web/verify-legacy.mjs`(Playwright 실제 렌더 — 라이트/다크/그래프 픽셀 판정).

## HWP→PDF 툴체인 (별지 파이프라인 `tools/01p_byeolji_pdf.py` 필수 의존)

별지 분리 PDF·PNG·manifest(docs/50)는 LibreOffice 변환 경로를 쓴다. `deploy/setup_ubuntu_hwp.sh`가 LibreOffice+H2Orestart를 설치하지만, **JRE와 나눔 폰트는 스크립트에 없어 별도 설치**해야 한다.

```bash
bash deploy/setup_ubuntu_hwp.sh   # LibreOffice + H2Orestart(.oxt)
# ⚠ H2Orestart는 반드시 공유 설치: sudo unopkg add --shared /tmp/H2Orestart.oxt
#   (사용자 설치는 01p의 커스텀 LO 프로필에서 인식 안 됨 — 실측, docs/50 §1)

# 1) Java(JRE) — H2Orestart 구동에 필요. 사내망이 대용량 HTTP를 차단하면
#    openjdk deb을 HTTPS 미러(kakao)로 수동 설치하거나 Adoptium(Temurin) JRE tar를 쓴다.
sudo apt-get install -y default-jre

# 2) 나눔 폰트 — 01p 서체 보정(한글 서체→나눔명조/나눔고딕 ODT 치환, BYEOLJI_FONT_FIX=1 기본)의 필수 의존.
#    없으면 LO가 Noto CJK(행높이 1.44em)로 폴백해 별지 페이지가 부풀고 분리 경계가 깨진다(docs/50 §8).
sudo apt-get install -y fonts-nanum && fc-cache -f
```

## 볼트 동기화 = Syncthing (비공개, git 아님)

볼트(`KEI-행정가이드/`)는 KEI 내부 규정이라 **공개 git 레포에 두지 않는다**(루트 [SECURITY.md](../SECURITY.md)). 대신 **Syncthing**으로 서버↔내 PC만 P2P로 동기화한다.

```bash
# 서버(data05lx)에서 — 관리 GUI는 로컬(127.0.0.1)만, 인터넷 노출 금지
docker compose -f deploy/syncthing-compose.yml up -d
```

> ⛔ GUI(8384)는 `127.0.0.1`에만 바인딩한다. 외부에서 볼 땐 SSH 터널로만: `ssh -L 8384:127.0.0.1:8384 <서버>` → 브라우저 `http://127.0.0.1:8384`. 기기 페어링(디바이스 ID 교환)은 **사람이 GUI에서 직접** 한다(자동/임의 페어링 금지).

### 내 PC에서 볼트 받기
1. Syncthing 설치 (<https://syncthing.net> — Windows/Mac/Linux).
2. 서버 GUI ↔ 내 PC GUI에서 **디바이스 ID를 서로 Add Device** 하여 페어링.
3. 서버가 공유한 **폴더(볼트)** 수신을 수락 → 내 PC 로컬 경로 지정.
4. 동기화 완료 후 **옵시디언에서 그 폴더(`KEI-행정가이드/`)를 보관소(Vault)로 열기** → 노드/링크 그래프·전문검색 사용.

규정 개정 → 서버 볼트 갱신 → Syncthing이 PC로 전파 → 옵시디언 확인·재임베딩.

## [뇌] 그래프 웹페이지 = Quartz
```bash
# Node v22+ 필요
git clone https://github.com/jackyzha0/quartz.git && cd quartz
npm i && npx quartz create        # 콘텐츠 폴더 지정
# 볼트를 content로 심볼릭 링크(옵시디언에서 편집 → 사이트 자동 반영)
ln -s /path/to/KEI-행정가이드 content
npx quartz build --serve          # 로컬 미리보기 :8080
npx quartz build                  # → public/ 정적 산출물
# public/ 을 nginx로 서빙하고 기존 Cloudflare Tunnel에 라우트 추가
```
한국어(CJK) 검색·그래프·백링크 기본 지원. 규정 개정 → 볼트 갱신 → 재빌드.

## [LLM] 채팅 = Open WebUI (+ 기존 vLLM)

> ⚠ 초기 설계 기록. 현행 기본 채팅은 `web/`(Next.js)에 통합된 RAG 채팅(로그인·채팅기록·SSE 스트리밍)이며, Open WebUI는 같은 RAG API를 쓰는 **선택적 폴백**이다(브랜딩 라이선스 이슈로 기본 채택 아님).

```bash
docker compose up -d        # open-webui + (선택)임베딩
```
모델 연결 두 갈래:
- **간편:** Open WebUI 내장 RAG. 볼트 마크다운을 'Knowledge'로 올리고, 임베딩 엔진을 KURE/BGE-M3로 지정. 청킹/출처 통제는 약함.
- **권장(감사용):** `tools/04_rag_api.py`(제N조 청킹 + [규정명 제N조] 출처 강제)를 OpenAI 호환 모델로 등록 → Open WebUI는 UI만, 정확성은 우리 RAG가.

> ⚠️ Open WebUI 연결 URL에 `localhost`/`host.docker.internal` 말고 **실제 IP**를 쓰세요(흔한 Docker 네트워크 함정).

## 보안 (중요)
KEI 내부 규정입니다. **두 화면 모두 인터넷 공개 금지.** 기존 Cloudflare Zero Trust Access 정책 뒤에 두고,
`web/server.js` 로그인 게이트(JWT 쿠키 검증 + CSP + XFF 위조 차단, 레이트리밋·`[SECURITY]` 로그는 백엔드 `app_api.py`와 한 세트 — docs/44)로 한 겹 더 — ⛔ 게이트 없는 nginx 단독 서빙으로 대체 금지. (폴백 Open WebUI를 띄울 경우에만 그 자체 인증(RBAC/SSO) 사용.) 모델·임베딩 전부 온프레미스라 데이터는 망 밖으로 안 나갑니다.
