"""kure_records.py — data05 기록물 검색·열람을 에이전트 도구 결과로 바꾼다(2026-11-13, docs/75 §15).

기록물 = KEI가 실제로 생산·접수한 문서 기록(약 46.7만 건). 과거 처리 사례·선례·관련 공문·문서번호·담당
부서를 찾을 때 쓴다. **규정이 아니다** — 근거 블록마다 '과거 처리 사례(규정 아님)'를 붙이고, 답변 규칙은
agent_core.records_rules()가 모델에 준다.

켜기/끄기: 환경변수 `KURE_RECORDS_ENABLED=1`(기본 꺼짐). 꺼지면 에이전트 도구 목록에서 빠지고 규정만 쓴다.
⛔ 저장·로그: 기록물 본문·doc_id·질의를 파일·로그·캐시·색인에 남기지 않는다. 로그·통계는 도구 이름·상태
   코드·지연 시간·건수만. 근거 목록(sources)에는 제목·문서일자·부서·구분·본문 유무만 싣는다(구절·doc_id 제외).
⛔ 실패(403·시간 초과·503 등)는 답변을 멈추지 않는다 — 도구가 '기록물 검색 실패'를 돌려주고 규정만으로 답한다.
"""
from __future__ import annotations

import os
import threading
import time

import kure_client

ENABLED = os.environ.get("KURE_RECORDS_ENABLED", "0") == "1"
K = 5                 # 한 번에 받는 문서 수(GPU 대기열 공유 — 5 이하)
MAX_SEARCH = 2        # 한 답변에서 기록물 검색 횟수 상한(러너가 강제)
MAX_READ = 2          # 한 답변에서 기록물 열람 횟수 상한
PASSAGE_CHARS = 400   # 검색 결과 구절(모델 입력용)
BODY_CHARS = int(os.environ.get("KURE_RECORDS_BODY_CHARS", "3500"))
SEP = "\n\n---\n\n"
FAIL_NOTE_TITLE = "ℹ️ **기록물 검색 실패**"
_SUFFIX = "과거 처리 사례(규정 아님)"

STATS = {"calls": 0, "ok": 0, "errors": 0, "auth_errors": 0, "last_tool": "", "last_status": None,
         "last_error_kind": "", "last_ms": None}
_lock = threading.Lock()


def _note(tool: str, status, ms: int, kind: str = ""):
    """통계·로그 — 도구 이름·상태·지연만(본문·doc_id·질의 없음)."""
    with _lock:
        STATS["calls"] += 1
        STATS["last_tool"], STATS["last_status"], STATS["last_ms"] = tool, status, ms
        if kind:
            STATS["errors"] += 1
            STATS["last_error_kind"] = kind
            if kind == "auth":
                STATS["auth_errors"] += 1
        else:
            STATS["ok"] += 1
            STATS["last_error_kind"] = ""
    if kind == "auth":
        print(f"[records] ⛔ {tool} status={status} ms={ms} — 기록물 권한 오류(data05 정책 확인 필요)")
    elif kind:
        print(f"[records] ⚠ {tool} status={status} kind={kind} ms={ms}")
    else:
        print(f"[records] {tool} status={status} ms={ms}")


def state() -> str:
    """/health용 — off|ok|auth|error(마지막 호출 기준)."""
    if not ENABLED:
        return "off"
    k = STATS["last_error_kind"]
    return "auth" if k == "auth" else ("error" if k else "ok")


def _fail(tool: str, e: Exception, t0: float) -> dict:
    kind = getattr(e, "kind", "") or "error"
    status = getattr(e, "status", None)
    _note(tool, status, int((time.monotonic() - t0) * 1000), kind)
    why = {"auth": "권한 오류", "unavailable": "대기열 초과·일시 장애", "connect": "접속·시간 초과",
           "cooldown": "직전 장애로 잠시 차단", "config": "설정 오류"}.get(kind, "오류")
    return {"text": f"기록물 검색 실패({why}). 기록물 없이 규정 [근거]만으로 답하라.",
            "sources": [], "failed": True, "status": status}


def _clean(v, n: int = 80) -> str:
    return " ".join(str(v or "").split())[:n]


def _date(v) -> str:
    s = "".join(ch for ch in str(v or "") if ch.isdigit())
    return f"{s[:4]}.{s[4:6]}.{s[6:8]}" if len(s) >= 8 else (_clean(v, 12) or "일자 미상")


def _src(meta: dict) -> dict:
    """근거 목록용 — 제목·일자·부서·구분·본문 유무만(구절·doc_id·본문 없음)."""
    title, dept = _clean(meta.get("title"), 60) or "(제목 없음)", _clean(meta.get("department"), 30) or "부서 미상"
    cs = meta.get("content_status") or ""
    return {"규정명": title, "조": f"{_date(meta.get('doc_date'))} · {dept}", "분류": "기록물", "type": "record",
            "tag": f"기록물 · {title[:40]}", "distance": None, "record": True,
            "snippet": "과거 처리 사례(기록물) — 규정 근거가 아님" + (" · 본문 없음(제목만)" if cs == "title_only" else ""),
            "content_status": cs, "gubun": _clean(meta.get("gubun"), 4)}


def _head(src: dict, meta: dict) -> str:
    cs = meta.get("content_status") or ""
    body = {"title_only": "본문 없음(제목만 — 제목으로 내용을 짐작하지 말 것)", "body": "본문 있음",
            "body+tail": "본문 있음"}.get(cs, "본문 상태 미상")
    return (f"[{src['tag']} · 문서일자 {_date(meta.get('doc_date'))} · 부서 {_clean(meta.get('department'), 30) or '미상'}"
            f" · {_clean(meta.get('gubun'), 4) or '구분 미상'} · {body} · {_SUFFIX}]")


def search(query: str, exact: bool = False, date_from: str | None = None, date_to: str | None = None,
           gubun: str | None = None, dept: str | None = None) -> dict:
    """에이전트 도구 search_records → {text, sources, failed?}. 문서마다 블록 하나(머리줄 = 출처 표지)."""
    if not ENABLED:
        return {"text": "기록물 검색이 꺼져 있습니다. 규정 [근거]만으로 답하라.", "sources": [], "failed": True}
    query = (query or "").strip()
    if not query:
        return {"text": "검색어가 비어 있습니다.", "sources": []}
    t0 = time.monotonic()
    try:
        body = kure_client.client().records_search(query, k=K, exact=exact, date_from=date_from, date_to=date_to,
                                                   gubun=gubun, dept=dept)
    except Exception as e:  # noqa: BLE001 — 기록물 실패는 답변을 멈추지 않는다
        return _fail("records_search", e, t0)
    _note("records_search", 200, int((time.monotonic() - t0) * 1000))
    hits = (body or {}).get("hits") or []
    if not hits:
        return {"text": "기록물 검색 결과 없음 — 관련 기록물을 찾지 못했다.", "sources": []}
    blocks, srcs = [], []
    for h in hits[:K]:
        src = _src(h)
        passage = _clean(h.get("passage"), PASSAGE_CHARS) if h.get("content_status") != "title_only" else ""
        blocks.append(f"{_head(src, h)}\n제목: {_clean(h.get('title'), 120)}\n"
                      f"문서ID(read_record용): {h.get('doc_id', '')}\n"
                      + (f"구절: {passage}" if passage else "구절: (본문 없음)"))
        srcs.append(src)
    return {"text": SEP.join(blocks), "sources": srcs}


def read(doc_id: str) -> dict:
    """에이전트 도구 read_record → 원문(가림 적용본) 한 블록. 해설(annotation)은 요청하지 않는다."""
    if not ENABLED:
        return {"text": "기록물 검색이 꺼져 있습니다. 규정 [근거]만으로 답하라.", "sources": [], "failed": True}
    doc_id = (doc_id or "").strip()
    if not doc_id:
        return {"text": "문서ID가 비어 있습니다. search_records 결과의 문서ID를 그대로 넣어라.", "sources": []}
    t0 = time.monotonic()
    try:
        status, body = kure_client.client().records_doc(doc_id, annotation=False)
    except Exception as e:  # noqa: BLE001
        return _fail("records_doc", e, t0)
    _note("records_doc", status, int((time.monotonic() - t0) * 1000))
    if status == 404:
        return {"text": "그 문서ID의 기록물이 없습니다(doc_not_found). 검색 결과의 문서ID를 그대로 써라.", "sources": []}
    o = dict((body or {}).get("original") or {})
    txt = "\n".join(x for x in ((o.get("body") or "").strip(), (o.get("body_tail") or "").strip()) if x)
    q = (body or {}).get("quality") or {}
    o["content_status"] = (o.get("content_status") or (q.get("content_status") if isinstance(q, dict) else None)
                           or ("body" if txt else "title_only"))
    src = _src(o)
    if len(txt) > BODY_CHARS:
        txt = txt[:BODY_CHARS].rstrip() + "\n…(이하 생략)"
    att = o.get("attachments_names_only") or []
    parts = [_head(src, o), f"제목: {_clean(o.get('title'), 200)}"]
    if o.get("binder"):
        parts.append(f"편철: {_clean(o.get('binder'), 80)}")
    if att:
        parts.append("첨부(파일명만): " + ", ".join(_clean(a, 60) for a in att[:10]))
    parts.append(f"본문:\n{txt}" if txt else "본문: (없음 — 제목만 있는 기록물. 내용을 짐작하지 말 것)")
    ann = (body or {}).get("annotation")
    if ann:   # 요청하지 않지만 혹시 오면 '미검증 해설'로만 싣는다
        parts.append(f"[미검증 해설(AI 생성 — 근거 아님)] {_clean(ann if isinstance(ann, str) else ann.get('text'), 400)}")
    return {"text": "\n".join(parts), "sources": [src]}
