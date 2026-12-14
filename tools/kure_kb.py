"""kure_kb.py — data05 통합 지식(정리 카드·대표 페이지·플레이북·원문 단락)을 에이전트 근거로 바꾼다
(2026-12-14 사용자 결정 "새 MCP 활용", docs/75 §17).

data05(adminkb)는 같은 지식을 MCP(`/mcp`, 글 형식)와 REST(JSON)로 낸다. 호롱은 REST JSON을 받아
근거 블록과 근거 목록(sources)을 직접 만든다 — 층(원문·카드·안내·관행)을 화면에서 나눠 보이려면 구조가 필요하다.

층과 표시:
  원문(kind=article, trust=원문)  — 규정·가이드·상위법령 단락. 머리줄 `[규정명 제N조]`(기존 근거와 같은 꼴).
  정리 카드(kind=card, trust=후보) — 모델이 여러 자료의 규칙을 한 장으로 꿴 것(담당자 확인 전).
  일 처리 안내(kind=page)          — 대표 페이지(지금 기준·계산식·직접 확인할 값). 역시 담당자 확인 전.
카드·안내 블록 머리줄에는 `담당자 확인 전`(KB_MARK)을 넣는다 — rag_core 수치 대조가 이 블록을 '원문'에서 빼서,
카드에만 있는 금액을 답에 단정하면 '수치 확인 필요'가 붙는다.

켜기/끄기: `KURE_KB_ENABLED=1`(기본 꺼짐). 꺼지면 에이전트는 예전 도구(search_regs·read_article·list_articles)만 쓴다.
⛔ 실패(시간 초과·403·503)는 답변을 멈추지 않는다 — 1차 근거에서 빠지고, 도구는 '통합 지식 조회 실패'를 돌려준다.
⛔ 키·TLS·허용 경로는 kure_client가 맡는다(이 모듈은 HTTP를 직접 하지 않는다).
"""
from __future__ import annotations

import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import kure_client

ENABLED = os.environ.get("KURE_KB_ENABLED", "0") == "1"
KB_MARK = "담당자 확인 전"
SEED_CARDS = int(os.environ.get("KURE_KB_SEED_CARDS", "2"))
SEED_MIN_SCORE = float(os.environ.get("KURE_KB_SEED_MIN", "0.15"))   # 리랭커 관련도 하한(카드·안내 1차 근거)
SEED_PRACTICE = int(os.environ.get("KURE_KB_SEED_PRACTICE", "2"))
SEED_UNITS = int(os.environ.get("KURE_KB_SEED_UNITS", "3"))         # 원문 단락 후보(호출부가 기존 근거와 겹치는 것을 뺀다)
UNIT_MIN_SCORE = float(os.environ.get("KURE_KB_UNIT_MIN", "0.3"))
# 관행 규칙은 한 줄이라 관련도가 쉽게 높게 나온다 — 하한을 카드보다 높게. 실측(§17-5): 회식비 질문에 붙던
# '국내출장 경비정산' 식비 관행 0.51·0.42(서식 이름을 넣은 뒤), 실제 출장 식비 질문 0.99, 연차 계획서 안내 0.82
PRACTICE_MIN_SCORE = float(os.environ.get("KURE_KB_PRACTICE_MIN", "0.6"))
CARD_CHARS = 1200
PAGE_CHARS = 1500
UNIT_CHARS = int(os.environ.get("KURE_KB_UNIT_CHARS", "2400"))
SEP = "\n\n---\n\n"
FAIL = "통합 지식 조회 실패"

_TYPE = {"규정": "regulation", "업무가이드": "guide", "대외업무": "guide", "상위법령": "uplaw",
         "시스템설명": "system", "용어집": "term"}
_STALE_RE = re.compile(r"구판|숨김|폐지|삭제")

STATS = {"calls": 0, "ok": 0, "errors": 0, "last_tool": "", "last_status": None, "last_error_kind": "", "last_ms": None}
_lock = threading.Lock()


def _note(tool: str, status, ms: int, kind: str = ""):
    """통계·로그 — 도구 이름·상태·지연만(질의·본문 없음)."""
    with _lock:
        STATS["calls"] += 1
        STATS["last_tool"], STATS["last_status"], STATS["last_ms"] = tool, status, ms
        STATS["errors" if kind else "ok"] += 1
        STATS["last_error_kind"] = kind
    print(f"[kb] {'⚠ ' if kind else ''}{tool} status={status}{f' kind={kind}' if kind else ''} ms={ms}")


def state() -> str:
    """/health용 — off|ok|auth|error(마지막 호출 기준)."""
    if not ENABLED:
        return "off"
    k = STATS["last_error_kind"]
    return "ok" if not k else ("auth" if k == "auth" else "error")


def _call(tool: str, fn, *a):
    """kure_client 호출 — (상태, 본문) 또는 예외를 (상태|None, 본문|None, 오류종류)로 고른다."""
    t0 = time.monotonic()
    try:
        out = fn(*a)
    except kure_client.KureError as e:
        _note(tool, e.status, int((time.monotonic() - t0) * 1000), e.kind or "http")
        return None, None, e.kind or "http"
    except Exception as e:  # noqa: BLE001 — 형식 오류 등도 답변을 멈추지 않는다
        _note(tool, None, int((time.monotonic() - t0) * 1000), type(e).__name__)
        return None, None, "error"
    status, body = out if isinstance(out, tuple) else (200, out)
    _note(tool, status, int((time.monotonic() - t0) * 1000), "" if status == 200 else "http")
    return status, body, ""


# ── 형식(순수 함수 — 시험 대상) ─────────────────────────────────────────────
def _txt(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def _srcs_short(srcs, n: int = 3) -> str:
    srcs = [_txt(s) for s in (srcs or []) if _txt(s)]
    more = f" 외 {len(srcs) - n}곳" if len(srcs) > n else ""
    return " / ".join(srcs[:n]) + more


def _items(xs, n: int) -> list:
    """{text|what}·문자열이 섞인 목록 → 문장 n개(중복 제거)."""
    out = []
    for x in xs or []:
        t = _txt(x.get("text") or x.get("what")) if isinstance(x, dict) else _txt(x)
        if t and t not in out:
            out.append(t)
        if len(out) >= n:
            break
    return out


def card_block(c: dict, detail: bool = False) -> tuple[str, dict]:
    """정리 카드 → (근거 블록, 근거 목록 한 줄). detail이면 문장마다 읽을 단락 id까지."""
    cid, title = _txt(c.get("id")), _txt(c.get("title")) or "정리 카드"
    summary = _txt(c.get("summary"))
    flags = [f for f in (c.get("flags") or []) if f]
    lines = [f"[정리 카드 {cid} · {KB_MARK}{' · ' + '·'.join(flags) if flags else ''}] {title}"]
    if summary:
        lines.append(f"요약: {summary}")
    for st in (c.get("statements") or [])[: 8 if detail else 4]:
        t = _txt(st.get("text"))
        if not t:
            continue
        line = f"· {t}"
        if st.get("sources"):
            line += f" (근거: {_srcs_short(st.get('sources'))})"
        if detail and st.get("read"):
            line += f" [읽을 단락: {', '.join(st['read'][:3])}]"
        lines.append(line)
    conflicts = [cf for cf in (c.get("conflicts") or []) if _txt(cf.get("text"))]
    for cf in conflicts[:2]:
        lines.append(f"⚠ 근거끼리 어긋남: {_txt(cf.get('text'))}"
                     + (f" [읽을 단락: {', '.join(cf['read'][:3])}]" if detail and cf.get("read") else ""))
    stale = bool(c.get("stale"))
    if stale:
        lines.append("⚠ 구판·숨김 자료가 섞여 있음 — 그 부분은 현행 근거로 단정하지 말 것")
    checks = _items(c.get("per_case"), 5)
    if checks:
        lines.append("직접 확인할 것(ERP·전자결재): " + " · ".join(checks))
    text = "\n".join(lines)
    if len(text) > CARD_CHARS and not detail:
        text = text[:CARD_CHARS].rstrip() + "…"
    src = {"규정명": title, "조": cid, "분류": "정리 카드", "slug": "", "type": "card", "kind": "card",
           "akb_id": cid, "trust": "후보", "tag": f"정리 카드 {cid}",
           "snippet": (summary or (lines[1] if len(lines) > 1 else ""))[:240], "distance": None,
           "checks": checks, "conflict": _txt(conflicts[0].get("text"))[:240] if conflicts else "",
           "stale": stale, "관행": "관행" in flags}
    return text, src


def page_block(p: dict, label: str = "대표 페이지") -> tuple[str, dict]:
    """대표 페이지(플레이북의 pages 포함) → (근거 블록, 근거 목록 한 줄)."""
    pid, title = _txt(p.get("id")), _txt(p.get("title")) or "일 처리 안내"
    lines = [f"[일 처리 안내 {pid} · {label} · {KB_MARK}] {title}"]
    if _txt(p.get("summary")):
        lines.append(f"요약: {_txt(p.get('summary'))}")
    for name, key, n in (("지금 기준", "now", 6), ("계산식", "formulas", 2), ("바뀐 것", "changed", 2),
                         ("우리 자료에서 못 찾은 것", "missing", 2)):
        for t in _items(p.get(key), n):
            lines.append(f"· {name}: {t}")
    conflicts = _items(p.get("conflicts"), 2)
    for t in conflicts:
        lines.append(f"⚠ 근거끼리 어긋남: {t}")
    checks = _items(p.get("per_case"), 5)
    if checks:
        lines.append("직접 확인할 것(ERP·전자결재): " + " · ".join(checks))
    text = "\n".join(lines)
    if len(text) > PAGE_CHARS:
        text = text[:PAGE_CHARS].rstrip() + "…"
    src = {"규정명": title, "조": pid, "분류": label, "slug": "", "type": "page", "kind": "page", "akb_id": pid,
           "trust": "후보", "tag": f"일 처리 안내 {pid}", "snippet": _txt(p.get("summary"))[:240], "distance": None,
           "checks": checks, "conflict": conflicts[0][:240] if conflicts else "", "stale": False}
    return text, src


def unit_source(u: dict, text: str = "") -> dict:
    """원문 단락 → 근거 목록 한 줄(기존 근거와 같은 꼴: 규정명·조·slug로 문서 화면에 연결)."""
    name = _txt(u.get("name")) or _txt(u.get("doc"))
    cite = _txt(u.get("cite") or u.get("label"))
    marks = " ".join(_txt(m) for m in (u.get("marks") or []))
    return {"규정명": name, "조": cite, "분류": _txt(u.get("doc_kind")), "slug": _txt(u.get("doc")),
            "type": _TYPE.get(_txt(u.get("doc_kind")), "regulation"), "kind": "article", "akb_id": _txt(u.get("id")),
            "trust": "원문", "tag": f"{name} {cite}".strip(),
            "snippet": _txt(text or u.get("snippet") or u.get("text"))[:240], "distance": None,
            "stale": bool(_STALE_RE.search(marks))}


def unit_block(u: dict) -> tuple[str, dict]:
    """원문 단락 전문 → (근거 블록, 근거). 머리줄은 `[규정명 조]` — 기존 근거와 같은 꼴(오버레이·인용 대조가 그대로 동작)."""
    body = str(u.get("text") or "").strip()
    if len(body) > UNIT_CHARS:
        body = body[:UNIT_CHARS].rstrip() + "\n…(이하 생략 — 앞뒤 단락은 read_source로)"
    src = unit_source(u, body)
    head = f"[{src['tag']}]"
    if src["stale"]:
        head = f"[{src['tag']} · ⚠ 구판·숨김 자료 — 현행 근거로 단정 금지]"
    nav = " · ".join(f"{k}: {u[k]}" for k in ("prev", "next") if u.get(k))
    return f"{head}\n{body}" + (f"\n(id {src['akb_id']}{' · ' + nav if nav else ''})" if src["akb_id"] else ""), src


PRACTICE_SOURCES = ("기록물 관행", "안내 공문")


def _fmt_date(d) -> str:
    d = re.sub(r"\D", "", str(d or ""))
    return f"{d[:4]}.{d[4:6]}.{d[6:8]}" if len(d) == 8 else ""


def _form_name(r: dict) -> str:
    """관행 규칙이 나온 결재 서식 이름(ref 'form:…'). '~'는 서식 묶음(예: ~09_연구운영_연구관리) — 번호·밑줄을 걷는다."""
    ref = str(r.get("ref") or "")
    if not ref.startswith("form:"):
        return ""
    name = ref[5:].lstrip("~")
    return _txt(re.sub(r"^\d+_", "", name).replace("_", " "))


def practice_block(r: dict) -> tuple[str, dict]:
    """기록물·안내 공문에서 뽑은 처리 규칙 한 줄 → (근거 블록, 근거). 규정이 아니다 — 머리줄에 '규정 아님'·KB_MARK.
    새 서버에는 기록물 원문 검색이 없다(/v1/records/* 404) — 통합 지식의 이 규칙이 '과거 처리 관행'의 근거다(§17-5)."""
    rid, src_name = _txt(r.get("id")), _txt(r.get("source"))
    topic = _txt(r.get("topic")) or "과거 처리"
    doc, date = _txt(r.get("doc")), _fmt_date(r.get("date"))
    where, form = src_name, _form_name(r)
    if doc:
        where += f" 「{doc}」"
    if date:
        where += f" {date}"
    if form:   # 어느 일의 관행인지 — 실측: '국내출장 경비정산'의 식비 관행이 회식비 질문에 붙어 '회식 금지'로 오용됐다
        where += f" · 서식 「{form}」"
    if r.get("support") and not doc:
        where += f" · 문서 {_txt(r.get('support'))}건에서"
    rule = f"{_txt(r.get('condition'))} → {_txt(r.get('action'))}".strip(" →")
    if _txt(r.get("exception")):
        rule += f" (예외: {_txt(r.get('exception'))})"
    head = f"[과거 처리 관행 {rid} · 규정 아님 · {KB_MARK}] {topic}"
    text = f"{head}\n· ({where}) {rule}"
    src = {"규정명": topic, "조": rid, "분류": src_name, "slug": "", "type": "practice", "kind": "practice",
           "akb_id": rid, "trust": "관행", "tag": f"과거 처리 관행 {rid}", "snippet": f"({where}) {rule}"[:240],
           "distance": None, "checks": [], "conflict": "", "stale": False,
           **({"practice_doc": doc} if doc else {}), **({"practice_date": date} if date else {}),
           **({"practice_form": form} if form else {})}
    return text, src


def _practice_rules(d: dict) -> list:
    return [r for r in (d.get("rules") or []) if _txt(r.get("source")) in PRACTICE_SOURCES and _txt(r.get("action"))]


def search_text(d: dict, n_cards: int = 3, n_units: int = 5, n_rules: int = 2) -> tuple[str, list]:
    """kb_search 결과 → 도구 결과 글(카드 요약·원문 단락 목록·규칙 후보) + 근거(카드만 — 단락은 읽어야 근거)."""
    parts, srcs = [], []
    for c in (d.get("cards") or [])[:n_cards]:
        t, s = card_block(c)
        parts.append(t)
        srcs.append(s)
    units = (d.get("units") or [])[:n_units]
    if units:
        rows = ["[원문 단락 목록 — read_source(id)로 전문을 읽는다]"]
        for u in units:
            nm, cite = _txt(u.get("name") or u.get("doc")), _txt(u.get("cite") or u.get("label"))
            rows.append(f"· {u.get('id')} 「{nm}」 {cite} — {_txt(u.get('snippet'))[:160]}")
        parts.append("\n".join(rows))
    for r in _practice_rules(d)[:n_rules]:
        t, s_ = practice_block(r)
        parts.append(t)
        srcs.append(s_)
    rules = [r for r in (d.get("rules") or []) if _txt(r.get("source")) not in PRACTICE_SOURCES
             and (_txt(r.get("quote")) or _txt(r.get("action")))][:n_rules]
    if rules:
        rows = [f"[규칙 후보 — 모델이 뽑은 한 줄 · {KB_MARK} · 근거 단락을 읽고 쓸 것]"]
        for r in rules:
            tail = f" [읽을 단락: {r['ref']}]" if str(r.get("ref") or "").startswith("d:") else ""
            rows.append(f"· ({_txt(r.get('source')) or '출처 미상'}) {_txt(r.get('condition'))} → {_txt(r.get('action'))}{tail}")
        parts.append("\n".join(rows))
    return (SEP.join(parts) if parts else "(통합 지식에서 찾은 것이 없습니다)"), srcs


def playbook_text(d: dict, n_pages: int = 1, n_checks: int = 6) -> tuple[str, list]:
    parts, srcs = [], []
    for p in (d.get("pages") or [])[:n_pages]:
        t, s = page_block(p, "플레이북")
        parts.append(t)
        srcs.append(s)
    checks = _items(d.get("checks"), n_checks)
    if checks and not parts:
        parts.append(f"[일 처리 안내 · {KB_MARK}] 직접 확인할 것(ERP·전자결재): " + " · ".join(checks))
    forms = [_txt(f) for f in (d.get("forms") or []) if _txt(f)][:5]
    if forms:
        parts.append("관련 결재 서식: " + " · ".join(forms))
    return (SEP.join(parts) if parts else "(이 일에 대한 플레이북이 없습니다)"), srcs


def _rule_text(r: dict) -> str:
    """관련도 계산용 글 — 서식 이름을 앞에 둔다(어느 일의 관행인지가 관련도를 가른다)."""
    form = _form_name(r)
    return f"{form + ': ' if form else ''}{_txt(r.get('topic'))} {_txt(r.get('condition'))} {_txt(r.get('action'))}"


# ── 에이전트 도구 ───────────────────────────────────────────────────────────
def _fail(what: str) -> dict:
    return {"text": f"{FAIL}({what}) — 1차 근거와 다른 도구로 답하세요.", "sources": [], "failed": True}


def search(query: str) -> dict:
    query = (query or "").strip()
    if not query:
        return {"text": "검색어가 비어 있습니다.", "sources": []}
    status, body, err = _call("kb_search", kure_client.client().kb_search, query, 5)
    if err or not isinstance(body, dict):
        return _fail("검색")
    # 검색어와 관련 없는 카드는 뺀다 — 실측(2026-12-14): '주차장 정기권 가격' 검색에 ISBN 가격·인쇄비 카드가 딸려 와
    # 근거 목록에 그대로 실렸다. 원문 단락 목록은 그대로 둔다(읽어야 근거가 된다).
    cards = body.get("cards") or []
    if cards:
        sc = _relevance(query, [f"{_txt(c.get('title'))} {_txt(c.get('summary'))}" for c in cards])
        body = dict(body, cards=[c for c, x in zip(cards, sc) if x >= SEED_MIN_SCORE])
    prs = _practice_rules(body)
    if prs:
        sc = _relevance(query, [_rule_text(r) for r in prs])
        keep = {id(r) for r, x in zip(prs, sc) if x >= PRACTICE_MIN_SCORE}
        body = dict(body, rules=[r for r in (body.get("rules") or []) if r not in prs or id(r) in keep])
    text, srcs = search_text(body)
    return {"text": text, "sources": srcs}


def card(card_id: str) -> dict:
    card_id = (card_id or "").strip()
    status, body, err = _call("kb_card", kure_client.client().card, card_id)
    if err:
        return _fail("카드")
    if status != 200:
        return {"text": f"카드 '{card_id}'을(를) 찾지 못했습니다({(body or {}).get('error', status)}).", "sources": []}
    text, src = card_block(body, detail=True)
    return {"text": text, "sources": [src]}


def playbook(task: str) -> dict:
    status, body, err = _call("kb_playbook", kure_client.client().playbook, (task or "").strip())
    if err:
        return _fail("플레이북")
    if status != 200:
        return {"text": f"플레이북을 찾지 못했습니다({(body or {}).get('error', status)}).", "sources": []}
    text, srcs = playbook_text(body, n_pages=2)
    return {"text": text, "sources": srcs}


def read_unit(unit_id: str) -> tuple[str, dict] | None:
    """원문 단락 전문 → (블록, 근거). 없거나 실패면 None. 호출부(agent_core)가 오버레이(_finish)를 씌운다."""
    unit_id = (unit_id or "").strip()
    if not kure_client.UNIT_ID.fullmatch(unit_id):
        return None
    status, body, err = _call("kb_read", kure_client.client().unit, unit_id)
    if err or status != 200 or not isinstance(body, dict) or not body.get("text"):
        return None
    return unit_block(body)


# ── 1차 근거(질문마다 한 번) ─────────────────────────────────────────────────
def _relevance(question: str, texts: list) -> list:
    """로컬 리랭커 관련도(0~1). 리랭커를 못 쓰면 모두 1(거르지 않음)."""
    if not texts:
        return []
    try:
        import rag_core
        return [float(x) for x in rag_core._reranker().predict([(question, t[:600]) for t in texts])]
    except Exception as e:  # noqa: BLE001
        print(f"[kb] ⚠ 관련도 계산 실패(거르지 않음): {type(e).__name__}")
        return [1.0] * len(texts)


def seed(question: str) -> tuple[list, list]:
    """질문 → (블록 목록, 근거 목록). **통합 검색 한 번**(kind=all)으로 세 층을 함께 받는다(2026-12-14 사용자:
    "한 번에 하게끔 — 규정·기록물·암묵지 기반 knowledge base"): 원문 단락(규정·가이드·상위법령) · 정리 카드(암묵지) ·
    과거 처리 관행(기록물·안내 공문). 플레이북(대표 페이지)은 같은 때 동시에 부른다.
    순서: 원문 단락 → 카드 → 대표 페이지 → 관행. 원문 단락은 호출부(agent_core)가 기존 검색과 겹치는 것을 뺀다.
    층마다 리랭커 관련도 하한이 있다. 실패는 빈 결과(답변은 기존 근거로 계속)."""
    if not ENABLED or not (question or "").strip():
        return [], []
    c = kure_client.client()
    with ThreadPoolExecutor(max_workers=2) as ex:
        fs = ex.submit(_call, "kb_search", c.kb_search, question, 5)
        fp = ex.submit(_call, "kb_playbook", c.playbook, question)
        (_, sbody, serr), (pst, pbody, perr) = fs.result(), fp.result()
    cand = []   # (블록, 근거, 관련도 계산용 글)
    if not serr and isinstance(sbody, dict):
        for cd in (sbody.get("cards") or [])[: SEED_CARDS + 1]:
            t, s = card_block(cd)
            cand.append((t, s, f"{_txt(cd.get('title'))} {_txt(cd.get('summary'))}"))
        for r in _practice_rules(sbody)[:4]:
            t, s = practice_block(r)
            cand.append((t, s, _rule_text(r)))
    if not perr and pst == 200 and isinstance(pbody, dict):
        for pg in (pbody.get("pages") or [])[:1]:
            t, s = page_block(pg, "플레이북")
            cand.append((t, s, f"{_txt(pg.get('title'))} {_txt(pg.get('summary'))}"))
    units = []
    if not serr and isinstance(sbody, dict):
        units = [u for u in (sbody.get("units") or []) if u.get("id") and kure_client.UNIT_ID.fullmatch(str(u["id"]))]
        units = units[: SEED_UNITS + 2]
    scores = _relevance(question, [x[2] for x in cand] + [_txt(u.get("snippet")) for u in units])
    scores, uscores = scores[: len(cand)], scores[len(cand):]
    picked = [u for u, sc in zip(units, uscores) if sc >= UNIT_MIN_SCORE][:SEED_UNITS]
    ublocks, usrcs = [], []
    if picked:
        with ThreadPoolExecutor(max_workers=3) as ex:
            for got, sc in zip(ex.map(lambda u: read_unit(u["id"]), picked), [x for x in uscores if x >= UNIT_MIN_SCORE]):
                if got and not got[1]["stale"]:
                    got[1]["rerank"] = round(sc, 4)
                    ublocks.append(got[0])
                    usrcs.append(got[1])
    blocks, srcs, n_card, n_prac = list(ublocks), list(usrcs), 0, 0
    for (t, s, _), sc in zip(cand, scores):
        if sc < (PRACTICE_MIN_SCORE if s["kind"] == "practice" else SEED_MIN_SCORE):
            continue
        if s["kind"] == "card":
            if n_card >= SEED_CARDS:
                continue
            n_card += 1
        if s["kind"] == "practice":
            if n_prac >= SEED_PRACTICE:
                continue
            n_prac += 1
        s["rerank"] = round(sc, 4)
        blocks.append(t)
        srcs.append(s)
    return blocks, srcs
