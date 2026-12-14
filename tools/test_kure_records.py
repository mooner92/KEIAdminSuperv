#!/usr/bin/env python3
"""test_kure_records.py — 기록물 검색 연결(2026-11-13, docs/75 §15) 회귀. 가짜 전송층(MockTransport)·합성 데이터만,
data05·네트워크·실제 기록물 무접촉.

지키는 것:
  · 허용 목록: POST /v1/records/search · GET /v1/records/doc만 열리고, 메서드 불일치·/v1/records/<다른 것>·
    /v1/metrics·점 경로 조각은 요청 전에 막힌다(가짜 전송층에 요청이 0건).
  · doc_id의 '|'는 쿼리 문자열에서 %7C로 인코딩된다. k는 5 이하, 날짜·구분은 형식이 맞을 때만 보낸다.
  · 429·503은 Retry-After만큼 기다렸다 최대 2회 재시도. 기록물 장애의 냉각이 규정 호출을 막지 않는다.
  · 꺼짐(KURE_RECORDS_ENABLED≠1)이면 에이전트 도구 목록·시스템 프롬프트에서 빠진다.
  · 기록물 실패(403·503·접속)는 예외 없이 failed 표지 → 답변은 규정만으로 완성 + '기록물 검색 실패' 노트.
  · 근거 목록·호출 이력·로그에 기록물 질의·doc_id·구절이 남지 않는다.

실행: .venv/bin/python tools/test_kure_records.py
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time as _time
import types
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.pop("RAG_SEARCH_PROVIDER", None)
import kure_client  # noqa: E402
import kure_records  # noqa: E402
import agent_core  # noqa: E402
import rag_core  # noqa: E402
import refusal_detect  # noqa: E402

KEY = "TEST-KEY-NEVER-LOGGED"
DOC_ID = "RMS|2023|000123"          # 합성 — '|' 포함 형식만 흉내
QUERY = "합성질의-국외출장복명서"
HIT = {"rank": 1, "doc_id": DOC_ID, "title": "합성 기록물 제목 A", "doc_date": "20230105", "department": "합성부서",
       "doc_kind": "일반", "gubun": "생산", "content_status": "body", "passage": "합성 구절 내용 — 원문 일부",
       "score": {"kind": "rerank", "value": 0.9}, "quality": {}, "warnings": []}
HIT_TITLE_ONLY = dict(HIT, rank=2, doc_id="RMS|2022|000999", title="합성 제목만 문서 B", content_status="title_only",
                      passage="")


def _client(handler):
    c = kure_client.KureClient(base="https://kure.invalid")
    c._key = KEY
    c._client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(handler), trust_env=False)
    return c


def _use(c):
    kure_client._default = c


def _no_sleep(log=None):
    kure_client.time = types.SimpleNamespace(sleep=(lambda s: log.append(s)) if log is not None else (lambda s: None),
                                             monotonic=_time.monotonic, time=_time.time)


def _restore():
    kure_client.time = _time
    kure_client._default = None


# ── 허용 목록 ──
def test_allowlist_exact_records_paths():
    ok = [("POST", "/v1/records/search"), ("GET", "/v1/records/doc"), ("GET", "/healthz"),
          ("POST", "/v1/search"), ("GET", "/v1/toc"), ("GET", "/v1/article"), ("GET", "/v1/docs"), ("GET", "/v1/unit"),
          ("GET", "/v1/card"), ("GET", "/v1/page"), ("GET", "/v1/playbook")]   # 통합 지식(2026-12-14 사용자 결정, §17)
    bad = [("GET", "/v1/records/search"), ("POST", "/v1/records/doc"), ("GET", "/v1/records/xxx"),
           ("POST", "/v1/records/search/x"), ("GET", "/v1/records/"), ("GET", "/v1/records"),
           ("GET", "/v1/metrics"), ("GET", "/v1/version"), ("GET", "/v1/tools"),
           ("POST", "/v1/regs/search"), ("GET", "/v1/health"),                       # 옛 경로(2026-12-11 내림)
           ("GET", "/v1/search"), ("POST", "/v1/article"), ("POST", "/v1/card"), ("POST", "/v1/page"),
           ("POST", "/v1/playbook"), ("POST", "/mcp"), ("GET", "/mcp"),              # MCP 엔드포인트는 쓰지 않는다(같은 지식을 REST로)
           ("GET", "/v1/../metrics"), ("GET", "/v1/%2e%2e/metrics"), ("GET", "/v1/./toc"),
           ("GET", "/v1/docs?x=1")]
    for m, p in ok:
        assert kure_client.path_allowed(m, p), (m, p)
    for m, p in bad:
        assert not kure_client.path_allowed(m, p), (m, p)


def test_blocked_paths_never_reach_network():
    seen = []
    c = _client(lambda req: (seen.append(req.url.path), httpx.Response(200, json={}))[1])
    for m, p in (("GET", "/v1/metrics"), ("GET", "/v1/records/xxx"), ("GET", "/v1/records/search")):
        try:
            c._request(m, p)
        except kure_client.KureError as e:
            assert e.kind == "config" and "허용되지 않은 경로" in str(e)
        else:
            raise AssertionError(p)
    assert seen == [], seen


# ── 요청 형식 ──
def test_doc_id_pipe_encoded_and_annotation_false():
    got = {}

    def h(req):
        got["raw"] = req.url.raw_path.decode()
        got["key"] = req.headers.get("X-API-Key")
        return httpx.Response(200, json={"original": {"title": "t", "body": "b"}})
    c = _client(h)
    st, body = c.records_doc(DOC_ID)
    assert st == 200
    assert got["raw"].startswith("/v1/records/doc?"), got["raw"]
    assert "id=RMS%7C2023%7C000123" in got["raw"], got["raw"]
    assert "annotation=false" in got["raw"]
    assert "|" not in got["raw"]
    assert got["key"] == KEY


def test_search_payload_clamped_and_validated():
    got = {}

    def h(req):
        got.update(json.loads(req.content))
        assert req.method == "POST"
        return httpx.Response(200, json={"hits": [], "method": "kure"})
    c = _client(h)
    c.records_search("q" * 3000, k=50, date_from="2023-01-01", date_to="20231231", gubun="기타", dept="부" * 80)
    assert got["k"] == 5 and got["rerank"] is True and got["exact"] is False
    assert len(got["query"]) == 2000
    assert "date_from" not in got and got["date_to"] == "20231231"   # 형식 틀린 날짜는 보내지 않는다
    assert "gubun" not in got and len(got["dept"]) == 50
    c.records_search("문서번호 123", exact=True, gubun="접수")
    assert got["exact"] is True and got["gubun"] == "접수"


def test_doc_not_found_returns_404_body():
    c = _client(lambda req: httpx.Response(404, json={"error": "doc_not_found"}))
    st, body = c.records_doc("RMS|0|0")
    assert st == 404 and body["error"] == "doc_not_found"


# ── 재시도·냉각 ──
def test_retry_after_then_success():
    waits, n = [], {"i": 0}
    _no_sleep(waits)
    try:
        def h(req):
            n["i"] += 1
            if n["i"] <= 2:
                return httpx.Response(503, json={"error": "wait_timeout"}, headers={"Retry-After": "5"})
            return httpx.Response(200, json={"hits": []})
        c = _client(h)
        c.records_search("x")
        assert n["i"] == 3 and waits == [5.0, 5.0], (n, waits)
    finally:
        _restore()


def test_records_failure_does_not_block_regs():
    _no_sleep()
    try:
        def h(req):
            if req.url.path.startswith("/v1/records/"):
                return httpx.Response(503, json={"error": "wait_timeout"}, headers={"Retry-After": "5"})
            return httpx.Response(200, json={"query": "q", "units": [], "cards": [], "rules": []})
        c = _client(h)
        try:
            c.records_search("x")
        except kure_client.KureError as e:
            assert e.kind == "unavailable"
        else:
            raise AssertionError("3회 503이면 실패해야 한다")
        assert not c.available("records") and c.available("regs")
        c.search("국외출장")    # 규정은 계속 호출된다
    finally:
        _restore()


# ── 도구 결과 형식·실패 처리 ──
def _enabled(on=True):
    kure_records.ENABLED = on


def test_search_format_sources_without_doc_id_or_passage():
    _enabled(True)
    try:
        _use(_client(lambda req: httpx.Response(200, json={"hits": [HIT, HIT_TITLE_ONLY], "method": "kure"})))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = kure_records.search(QUERY)
        assert not r.get("failed")
        blocks = r["text"].split(kure_records.SEP)
        assert len(blocks) == 2
        assert "과거 처리 사례(규정 아님)" in blocks[0].split("\n", 1)[0]
        assert "문서일자 2023.01.05" in blocks[0] and "부서 합성부서" in blocks[0]
        assert DOC_ID in blocks[0]                       # 모델은 read_record에 쓸 문서ID를 받는다
        assert "본문 없음" in blocks[1].split("\n", 1)[0] and "합성 구절" not in blocks[1]
        for s in r["sources"]:
            dump = json.dumps(s, ensure_ascii=False)
            assert DOC_ID not in dump and "RMS|" not in dump and "합성 구절" not in dump, dump
            assert s["type"] == "record" and s["분류"] == "기록물"
        assert all(s["tag"] in b.split("\n", 1)[0] for s, b in zip(r["sources"], blocks))  # 러너의 머리줄 대조
        log = buf.getvalue()
        assert QUERY not in log and "RMS|" not in log and "합성" not in log, log
        assert "records_search status=200" in log
    finally:
        _restore(); _enabled(False)


def test_read_title_only_and_body():
    _enabled(True)
    try:
        _use(_client(lambda req: httpx.Response(200, json={"original": {"title": "합성 제목", "doc_date": "20240201",
                                                                          "department": "합성부서", "gubun": "접수",
                                                                          "body": "", "body_tail": "",
                                                                          "attachments_names_only": ["a.hwp"]}})))
        with contextlib.redirect_stdout(io.StringIO()):
            r = kure_records.read(DOC_ID)
        assert "본문 없음" in r["text"] and r["sources"][0]["content_status"] == "title_only"
        assert "첨부(파일명만): a.hwp" in r["text"]
        _use(_client(lambda req: httpx.Response(200, json={"original": {"title": "t", "body": "합성 본문"},
                                                           "annotation": {"text": "합성 해설", "unverified": True}})))
        with contextlib.redirect_stdout(io.StringIO()):
            r = kure_records.read(DOC_ID)
        assert "합성 본문" in r["text"] and "[미검증 해설" in r["text"]
    finally:
        _restore(); _enabled(False)


def test_failures_return_failed_flag_not_exception():
    _enabled(True)
    _no_sleep()
    try:
        for status, body, kind in ((403, {"error": "forbidden", "reason": "insufficient_scope"}, "auth"),
                                   (503, {"error": "wait_timeout"}, "unavailable")):
            _use(_client(lambda req, s=status, b=body: httpx.Response(s, json=b)))
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                r = kure_records.search(QUERY)
            assert r["failed"] and "기록물 검색 실패" in r["text"] and r["sources"] == []
            assert QUERY not in buf.getvalue()
            assert kure_records.STATS["last_error_kind"] == kind
        assert kure_records.state() == "error"
        _use(_client(lambda req: httpx.Response(403, json={"error": "forbidden", "reason": "insufficient_scope"})))
        with contextlib.redirect_stdout(io.StringIO()):
            kure_records.read(DOC_ID)
        assert kure_records.state() == "auth"            # 기록물 권한 오류는 /health에서 숨기지 않는다

        def boom(req):
            raise httpx.ConnectTimeout("t")
        _use(_client(boom))
        with contextlib.redirect_stdout(io.StringIO()):
            r = kure_records.search(QUERY)
        assert r["failed"]
    finally:
        _restore(); _enabled(False)


# ── 켜기/끄기 ──
def test_disabled_removes_tools_and_prompt():
    _enabled(False)
    assert agent_core.records_on(None) is False and agent_core.records_on(True) is False
    sp = agent_core.system_prompt(agent_core.records_on(None))
    assert "search_records" not in sp and "기록물 사용 규칙" not in sp
    r = kure_records.search("x")
    assert r["failed"] and "꺼져" in r["text"]
    _enabled(True)
    try:
        assert agent_core.records_on(None) is True and agent_core.records_on(False) is False
        sp = agent_core.system_prompt(True)
        assert "search_records" in sp and "read_record" in sp and "기록물 사용 규칙" in sp
        assert sp.endswith(rag_core.SYSTEM)              # 서비스 SYSTEM(가드레일) 불변 — 앞에 덧붙이기만
        assert f"규정 도구는 최대 {agent_core.MAX_TOOLS}회" in sp
    finally:
        _enabled(False)


def _bun():
    return agent_core._bun()


def test_runner_tool_list_follows_switch():
    bun = _bun()
    if not bun:
        print("  (bun 없음 — 건너뜀)")
        return
    d = tempfile.mkdtemp()
    for on, want in ((False, {"search_regs", "read_article", "list_articles"}),
                     (True, {"search_regs", "read_article", "list_articles", "search_records", "read_record"})):
        inp = {"dryTools": True, "records": on, "agentDir": d,
               "model": {"baseUrl": "http://127.0.0.1:9", "id": "x"}}
        p = subprocess.run([bun, str(HERE / "agent" / "kei_agent.ts")], input=json.dumps(inp), text=True,
                           capture_output=True, cwd=str(HERE / "agent"), timeout=60, env=agent_core._env())
        line = next(ln for ln in p.stdout.splitlines() if ln.startswith("{"))
        assert set(json.loads(line)["names"]) == want, (on, line)


# ── 에이전트 결과 처리 ──
def _fake_spawn(tool_calls, evidence):
    def f(bun, payload, on_progress=None):
        f.payload = payload
        return {"answer": "**국외출장 복명서는 귀국 후 제출합니다.** [여비규정 제33조]", "evidence": evidence,
                "toolCalls": tool_calls, "ms": 10, "draft": ""}
    return f


def _run_with(spawn, records=None):
    orig_spawn, orig_bun = agent_core._spawn, agent_core._bun
    agent_core._spawn, agent_core._bun = spawn, (lambda: "/bin/true")
    try:
        seed = ("[여비규정 제33조]\n복명서 제출 조문(합성)", [{"규정명": "여비규정", "조": "제33조", "tag": "여비규정 제33조"}])
        return agent_core.run_agent("국외출장 복명서는 예전에 어떻게 냈어?", [], seed=seed, records=records)
    finally:
        agent_core._spawn, agent_core._bun = orig_spawn, orig_bun


def test_records_failure_answer_continues_with_note_and_redacted_trace():
    _enabled(True)
    try:
        ev = [{"tool": "seed", "args": {}, "context": "[여비규정 제33조]\n복명서 제출 조문(합성)",
               "sources": [{"규정명": "여비규정", "조": "제33조", "tag": "여비규정 제33조"}]}]
        tcs = [{"tool": "search_records", "args": {"query": QUERY}, "ms": 30000, "chars": 0, "failed": True}]
        sp = _fake_spawn(tcs, ev)
        with contextlib.redirect_stdout(io.StringIO()):
            r = _run_with(sp)
        assert r is not None and "국외출장 복명서" in r["answer"]
        assert agent_core.RECORDS_FAIL_NOTE in r["answer"]
        assert not refusal_detect.is_refusal(r["answer"]) and not refusal_detect.is_full_refusal(r["answer"])
        assert QUERY not in json.dumps(r["trace"], ensure_ascii=False)
        assert sp.payload["records"] is True and "search_records" in sp.payload["system"]
    finally:
        _enabled(False)


def test_records_off_for_request_false_and_success_has_no_note():
    _enabled(True)
    try:
        rec_src = kure_records._src(HIT)
        ev = [{"tool": "seed", "args": {}, "context": "[여비규정 제33조]\n합성", "sources": [{"규정명": "여비규정", "조": "제33조"}]},
              {"tool": "search_records", "args": {}, "context": "[기록물 · 합성]\n합성", "sources": [rec_src]}]
        sp = _fake_spawn([{"tool": "search_records", "args": {}, "ms": 1200, "chars": 50}], ev)
        with contextlib.redirect_stdout(io.StringIO()):
            r = _run_with(sp)
        assert agent_core.RECORDS_FAIL_NOTE not in r["answer"]
        assert any(s.get("type") == "record" for s in r["srcs"])
        sp2 = _fake_spawn([], ev[:1])
        with contextlib.redirect_stdout(io.StringIO()):
            _run_with(sp2, records=False)
        assert sp2.payload["records"] is False and "search_records" not in sp2.payload["system"]
    finally:
        _enabled(False)


def test_progress_labels_hide_query_and_doc_id():
    a = agent_core.progress_label({"stage": "tool", "tool": "search_records", "args": {"query": QUERY}})
    b = agent_core.progress_label({"stage": "tool", "tool": "read_record", "args": {"doc_id": DOC_ID}})
    assert a == {"stage": "records", "label": "관련 기록물을 찾는 중…"}
    assert b["label"] == "기록물 원문을 읽는 중…" and DOC_ID not in b["label"]


def test_fail_note_is_registered_tail_note():
    assert agent_core.RECORDS_FAIL_NOTE.startswith(kure_records.FAIL_NOTE_TITLE)
    assert kure_records.FAIL_NOTE_TITLE in refusal_detect.NOTE_TITLES


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"✓ {name}")
            except Exception as e:  # noqa: BLE001
                fails += 1
                print(f"✗ {name}: {type(e).__name__}: {e}")
    print(f"\n{'OK' if not fails else f'FAIL {fails}'}")
    sys.exit(1 if fails else 0)
