#!/usr/bin/env python3
"""
04_rag_api.py — KEI 행정 LLM API (한 프로세스, PM2 `kei-rag-api` 진입점)

두 가지 표면을 함께 제공한다(둘 다 rag_core 공유 → 모델 1회 로드):
  1) OpenAI 호환 RAG       : /v1/chat/completions, /v1/models  (Open WebUI 등 외부 연결용, 무상태)
  2) LLM 앱(상태형) 라우터 : /app/*  (로그인 + 채팅기록 + 멀티턴 + 메시지별 근거 — app_api.py)

왜? Open WebUI 내장 RAG는 청킹/출처표기를 통제 못함. 이 서버가 제N조 검색 + 근거 주입 +
[규정명 제N조] 출처를 강제한다. 우리 프론트(/)는 /app/* 를, Open WebUI는 /v1/* 를 쓴다.

실행:  uvicorn 04_rag_api:app --host 127.0.0.1 --port 9000   (tools/ 에서, env로 설정)
환경변수: CHROMA_DIR, RAG_COLLECTION, EMBED_MODEL, VLLM_BASE(=Ollama), LLM_MODEL, RAG_MODEL_ID, RAG_TOPK
         APP_DB, APP_SECRET_FILE (LLM 앱 DB/세션키)
"""
import os
import threading
import time
import uuid

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import rag_core
import agent_core  # 에이전트 답변 경로(omp 하네스 + 로컬 Qwen, docs/74)
import app_api  # 엔진·MaintNotice 접근(관측 알림)
import obs  # P0 관측 순수 로직(docs/56)
import alerts  # 알림 단일 진입점 — MaintNotice+Slack (docs/66)
from app_api import init_db
from app_api import router as app_router

MODEL_ID = os.environ.get("RAG_MODEL_ID", "kei-admin-rag")  # OpenAI 호환 모델 목록 이름

# 보안(prod 하드닝): 대화형 문서(/docs·/redoc·/openapi.json)는 기본 비활성 — 내부 API 표면 최소화.
# dev에서 필요하면 APP_ENABLE_DOCS=1로 재노출(server.js 프록시 밖이라 직접 접근 시에만 의미).
_docs_on = os.environ.get("APP_ENABLE_DOCS") == "1"
app = FastAPI(
    title="KEI 행정 LLM (RAG + 채팅기록)",
    docs_url="/docs" if _docs_on else None,
    redoc_url="/redoc" if _docs_on else None,
    openapi_url="/openapi.json" if _docs_on else None,
)
# 내부망 전용. 정적 프론트(다른 포트)에서 직접 호출/디버깅 가능하도록 허용.
# 운영은 server.js가 같은 오리진으로 프록시하므로 CORS에 의존하지 않는다.
# ⛔ allow_credentials=True 를 절대 함께 켜지 말 것 — 와일드카드 오리진 + 자격증명이면
#    모든 외부 사이트가 사용자 인증 세션으로 /app/*(채팅기록·flags 관리·audit)를 읽는 취약점이 된다.
#    쿠키 인증은 same-origin(server.js 프록시)에서만 흐른다(현재 credentials 미허용이라 교차오리진 쿠키 차단).
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(app_router)  # /app/* (로그인·채팅기록)


# ─────────────────── P0 관측: "죽으면 안다" (docs/56) ───────────────────
# Sentry 전체 이식 대신 최소 P0만: ⓐ주기 헬스체크(_warm_loop에 얹음) ⓑ미처리 예외 알림.
# 발화는 alerts.notify 단일 진입점(docs/66) — MaintNotice(🔔, 기존 kind 보존) + Slack #horong.
# 동기 사례: 재색인 후 dev API가 옛 chroma 핸들을 물어 채팅 전부 500인데 아무도 몰랐음.

# 헬스 상태를 예외 핸들러와 공유 — service_down 중의 500은 원인이 아니라 결과라
# unhandled_error 알림을 억제한다(inhibition, docs/66 §4). 데몬 스레드가 갱신.
_HEALTHY = True


def _health_probe() -> tuple[bool, str]:
    import httpx  # noqa: PLC0415
    return obs.health_probe(rag_core.backend, httpx.get, rag_core.VLLM_BASE)


# 미처리 예외(500) 알림 — 지문+시간창 스로틀로 폭주 방지. HTTPException(4xx)는 대상 아님.
_err_throttle = obs.ErrorThrottle(int(os.environ.get("OBS_ERR_THROTTLE_SEC", "600")))


@app.exception_handler(Exception)
async def _on_unhandled(request, exc):  # noqa: ANN001
    import traceback  # noqa: PLC0415
    fp = f"{type(exc).__name__}:{request.url.path}"
    if _err_throttle.should_notify(fp):
        tb = "".join(traceback.format_exception_only(type(exc), exc))[:200]
        # ⛔ 프라이버시: 라우트 경로·예외형만 — 질문/입력값/쿼리스트링 미포함(docs/56 §5)
        alerts.notify("unhandled_error", f"⛔ 서버 오류 {type(exc).__name__} — {request.url.path}",
                      tb, engine=app_api.engine,
                      suppressed=(() if _HEALTHY else ("service_down",)))
        print(f"[obs] 미처리 예외 알림: {fp} — {tb.strip()}")
    return JSONResponse({"error": {"message": "내부 오류가 발생했습니다.", "type": "internal_error"}},
                        status_code=500)
init_db()  # SQLite 테이블 보장(idempotent)


def _warm_loop():
    """기동 시 모델 예열 + 주기적 keep-alive로 LLM을 상주시켜 첫 질문 콜드스타트를 없앤다.
    GPU 여유가 충분(GPU0 비어있음)하므로 상주가 유리. OLLAMA_PING_SECONDS=0이면 주기 핑 끔."""
    try:
        rag_core.warmup()
        print("워밍업 완료: 임베딩(KURE-v1) 로드 + LLM 상주")
    except Exception as e:
        print(f"워밍업 실패(첫 요청 때 재시도): {type(e).__name__}: {e}")
    interval = int(os.environ.get("OLLAMA_PING_SECONDS", "240"))  # Ollama 기본 언로드(5분)보다 짧게
    healthy = True  # 상태 전이(정상↔이상)에서만 알림 — 매 주기 스팸 방지
    while interval > 0:
        time.sleep(interval)
        try:
            rag_core.keepalive_once()
        except Exception as e:
            print(f"keepalive 실패: {type(e).__name__}: {e}")
        # P0 헬스체크(docs/56): 이상 전이 시 🔔+Slack(SEV1), 회복 전이 시 회복 알림(SEV3)
        try:
            ok, why = _health_probe()
            transition = obs.health_transition(healthy, ok, why)
            if transition:
                # obs는 (kind, summary, detail)을 주지만 어느 방향인지는 ok가 안다
                alerts.notify("service_recovered" if ok else "service_down",
                              transition[1], transition[2], engine=app_api.engine)
                print(f"[obs] 헬스 전이: {transition[1]}")
            healthy = ok
            global _HEALTHY
            _HEALTHY = ok
        except Exception as e:  # noqa: BLE001
            print(f"[obs] 헬스체크 예외(무시): {type(e).__name__}: {e}")


# 데몬 스레드 → import(=uvicorn 기동)는 즉시 끝나고 백그라운드로 예열
threading.Thread(target=_warm_loop, name="kei-warmup", daemon=True).start()


class ChatReq(BaseModel):
    model: str | None = None
    messages: list
    temperature: float | None = 0.1
    stream: bool | None = False  # 본 구현은 비스트리밍(필요 시 SSE로 확장)
    # 기록물 도구(docs/75 §15): 이 무상태 엔드포인트는 요청이 켤 때만 쓴다 — 일일 평가 등이 결과를 파일로
    # 남기므로 기록물 내용이 평가 파일에 섞이지 않게 기본 끔. 채팅 화면(/app/chats)은 서버 설정을 따른다.
    x_records: bool | None = None


@app.get("/health")
def health():
    """헬스체크(v1 ⑮/#49 심층화): 컬렉션 카운트 + Ollama 핑 + 조문 인덱스 로드 상태."""
    out = {"status": "ok", "collection": rag_core.COLLECTION, "model_id": MODEL_ID,
           "embed_model": rag_core.EMBED_MODEL, "llm": rag_core.LLM_MODEL}
    try:
        _, col, _ = rag_core.backend()
        out["chunks"] = col.count()
    except Exception as e:  # noqa: BLE001
        out["status"] = "degraded"; out["chroma_error"] = type(e).__name__
    try:
        import httpx
        r = httpx.get(rag_core.VLLM_BASE.rstrip("/").removesuffix("/v1") + "/api/tags", timeout=2)
        out["ollama"] = "ok" if r.status_code == 200 else f"http {r.status_code}"
    except Exception as e:  # noqa: BLE001
        out["status"] = "degraded"; out["ollama"] = type(e).__name__
    out["indexes"] = {"article_status": len(rag_core._ensure_article_status()),
                      "clause_xref": len(rag_core._ensure_clause_xref().get("edges", {}))}
    out["search_provider"] = rag_core.SEARCH_PROVIDER
    if rag_core.SEARCH_PROVIDER == "kurev2":   # 메모리 카운터만(네트워크·키 미사용)
        try:
            import kure_provider
            st = kure_provider.health_state()
            out["kure"] = {"state": st, **{k: kure_provider.STATS[k] for k in
                           ("release_id", "search", "errors", "fallbacks", "auth_errors",
                            "last_error_kind", "last_error")}}
            if st in ("auth", "config"):   # 키·권한 설정 오류는 정상처럼 숨기지 않는다(legacy로 답하고 있어도)
                out["status"] = "degraded"
        except Exception as e:  # noqa: BLE001
            out["kure"] = {"error": type(e).__name__}
    try:   # 기록물 도구(docs/75 §15) — 켜짐 여부·상태·건수만(질의·본문·doc_id 없음)
        import kure_records
        rs = kure_records.state()
        out["records"] = {"enabled": kure_records.ENABLED, "state": rs,
                          **{k: kure_records.STATS[k] for k in ("calls", "ok", "errors", "auth_errors",
                                                                "last_tool", "last_status", "last_error_kind", "last_ms")}}
        if rs == "auth":   # 기록물 권한 오류 = data05 정책 문제 — 숨기지 않는다
            out["status"] = "degraded"
    except Exception as e:  # noqa: BLE001
        out["records"] = {"error": type(e).__name__}
    try:   # 통합 지식(docs/75 §17) — 켜짐 여부·상태·건수만(질의·본문 없음)
        import kure_kb
        out["kb"] = {"enabled": kure_kb.ENABLED, "state": kure_kb.state(),
                     **{k: kure_kb.STATS[k] for k in ("calls", "ok", "errors", "last_tool", "last_status",
                                                     "last_error_kind", "last_ms")}}
    except Exception as e:  # noqa: BLE001
        out["kb"] = {"error": type(e).__name__}
    return out


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [
        {"id": MODEL_ID, "object": "model", "created": int(time.time()), "owned_by": "kei"}]}


class AgentToolReq(BaseModel):
    query: str | None = None
    doc_id: str | None = None      # /record — 기록물 문서ID
    exact: bool | None = None      # /records — 문서번호 정확 일치
    date_from: str | None = None
    date_to: str | None = None
    gubun: str | None = None
    dept: str | None = None
    regulation: str | None = None
    article: str | None = None
    question: str | None = None   # /absent — 질문 핵심어 대조용
    context: str | None = None
    id: str | None = None          # /kb_card·/kb_read — 카드 c숫자·단락 d:…#숫자(docs/75 §17)
    task: str | None = None        # /kb_playbook — 하려는 일


def _agent_auth(token: str | None):
    """도구 엔드포인트는 이 프로세스가 띄운 에이전트 전용 — 기동 시 생성한 토큰 일치만 허용."""
    if not agent_core.ENABLED or token != agent_core.TOKEN:
        raise HTTPException(status_code=403, detail="agent tools only")


@app.post("/v1/agent/search")
def agent_search(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_search(req.query or "")


@app.post("/v1/agent/article")
def agent_article(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_article(req.regulation or "", req.article or "")


@app.post("/v1/agent/toc")
def agent_toc(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_toc(req.regulation or "")


@app.post("/v1/agent/records")
def agent_records(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    """기록물 검색(docs/75 §15) — 실패도 200 + failed 표지로 돌려준다(답변은 규정만으로 계속)."""
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_records(req.query or "", exact=bool(req.exact), date_from=req.date_from,
                                   date_to=req.date_to, gubun=req.gubun, dept=req.dept)


@app.post("/v1/agent/record")
def agent_record(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    """기록물 열람(docs/75 §15)."""
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_record(req.doc_id or "")


@app.post("/v1/agent/kb_search")
def agent_kb_search(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    """통합 지식 검색(docs/75 §17) — 실패도 200 + failed 표지(답변은 1차 근거로 계속)."""
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_kb_search(req.query or "")


@app.post("/v1/agent/kb_read")
def agent_kb_read(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_kb_read(req.id or "")


@app.post("/v1/agent/kb_card")
def agent_kb_card(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_kb_card(req.id or "")


@app.post("/v1/agent/kb_playbook")
def agent_kb_playbook(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_kb_playbook(req.task or "")


@app.post("/v1/agent/absent")
def agent_absent(req: AgentToolReq, x_kei_agent_token: str | None = Header(default=None)):
    """검증 턴 힌트 — 질문 핵심어 중 근거에 없는 말(결정적, LLM 0회). 러너가 직접 부른다(LLM 도구 아님)."""
    _agent_auth(x_kei_agent_token)
    return agent_core.tool_absent(req.question or "", req.context or "")


def _agent_chat(user_msg: str, history: list, port: int, records: bool = False):
    """model=kei-agent 요청: 에이전트로 답하고 서비스와 같은 응답 형태로 반환. 실패면 None(단발로 강등).
    records: 요청이 x_records=true일 때만 기록물 도구(서버 설정도 켜져 있어야 함)."""
    res = agent_core.run_agent(user_msg, history, port=port, records=bool(records))
    if not res:
        return None
    answer, context, srcs = res["answer"], res["context"], res["srcs"]
    gates = rag_core.gate_summary(answer, context, srcs)
    return JSONResponse({
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}", "object": "chat.completion",
        "created": int(time.time()), "model": agent_core.MODEL_ID,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": answer}}],
        "usage": {},
        "x_retrieved": [s["tag"] for s in srcs if s.get("tag")],
        "x_sources": srcs,
        "x_gates": gates,
        "x_agent": res["trace"],   # 도구 호출 이력(검색어·열람 조문·소요) — 평가·디버깅용
    })


@app.post("/v1/chat/completions")
def chat(req: ChatReq, request: Request):
    """무상태 OpenAI 호환 엔드포인트. 마지막 user 메시지로 검색하고, 그 앞은 멀티턴 맥락으로 전달."""
    msgs = req.messages or []
    # 마지막 user 메시지 = 이번 질문, 그 앞 = 이전 대화 맥락
    last_user_idx = next((i for i in range(len(msgs) - 1, -1, -1)
                          if msgs[i].get("role") == "user"), None)
    user_msg = msgs[last_user_idx]["content"] if last_user_idx is not None else ""
    history = msgs[:last_user_idx] if last_user_idx is not None else []
    agent_fallback = False
    if agent_core.wants(req.model):
        # 도구 콜백 포트 = 이 서버 소켓의 포트(Host 헤더는 프록시 뒤에서 달라질 수 있다)
        port = (request.scope.get("server") or (None, 9000))[1]
        resp = _agent_chat(user_msg, history, port, records=bool(req.x_records))
        if resp is not None:
            return resp
        agent_fallback = True   # 에이전트 실패 → 아래 단발 경로로 강등(응답에 표시)
    # 후속 질문을 직전 맥락으로 재작성한 독립 검색어로 회수(멀티턴 정확도↑). 답변은 원 질문으로.
    q_search = rag_core.condense_query(user_msg, history)
    context, srcs = rag_core.retrieve(q_search)
    tags = [s["tag"] for s in srcs]
    try:
        answer = rag_core.answer(user_msg, context, history, temperature=req.temperature or 0.1)
        # 거부 복구(docs/71 ① Corrective RAG lite): 거부면 문서어 재검색 1회 — 실패 시 1차 유지
        rec = rag_core.refusal_recovery(user_msg, answer, history)
        if rec:
            answer, context, srcs = rec["답변"], rec["context"], rec["srcs"]
            tags = [s["tag"] for s in srcs]
        note = rag_core.post_answer_notes(user_msg, answer, context, srcs)  # P0-1 수치 + P0-4 귀속(docs/22)
        if note:
            answer = answer.rstrip() + "\n\n" + note
    except Exception as e:
        answer = ("⚠️ 생성 모델에 연결하지 못했습니다. 회수된 근거 조문은 아래와 같습니다.\n\n"
                  + "\n".join(f"- {t}" for t in tags)
                  + f"\n\n(관리자 확인: {rag_core.VLLM_BASE} / {rag_core.LLM_MODEL} · {type(e).__name__})")
    return JSONResponse({
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}", "object": "chat.completion",
        "created": int(time.time()), "model": MODEL_ID,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": answer}}],
        "usage": {},
        "x_retrieved": tags,    # 하위호환: 회수된 조문 태그 문자열
        "x_sources": srcs,      # 구조화 출처(규정명·조·분류·snippet·distance)
        # 게이트·인용 텔레메트리(specs/16 W1-E) — 답변 텍스트 불변, 필드로만. 평가 저장이 소비.
        "x_gates": rag_core.gate_summary(answer, context, srcs),
        **({"x_agent": {"fallback": True}} if agent_fallback else {}),
    })
