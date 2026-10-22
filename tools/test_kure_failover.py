#!/usr/bin/env python3
"""test_kure_failover.py — data05 장애·권한 오류 재현(격리 시험 클라이언트 · httpx.MockTransport · 네트워크 0).

⛔ data05 실서비스를 호출·중지하지 않는다 — 모든 응답은 이 파일의 가짜 전송층이 만든다.
지키는 것(2026-10-22 운영 전 점검):
  · 접속 실패·503(대기열 초과)은 '일시 장애'로 분류 → 냉각 + legacy 강등, 근거에 provider_fallback 표지.
  · 401·403은 **설정·권한 오류**(kind=auth)로 분류 — 정상 성공처럼 숨기지 않는다(/health degraded 근거).
  · 강등된 legacy 근거에도 구판 백업(_backup)이 섞이지 않는다(밀집·BM25 전 경로).
  · 오류 메시지·repr에 키가 없다.

실행: .venv/bin/python tools/test_kure_failover.py
"""
import os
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
import kure_provider as kp  # noqa: E402
import rag_core  # noqa: E402

KEY = "TEST-KEY-NEVER-LOGGED"


def _client(handler):
    """격리 시험 클라이언트 — 가짜 전송층(MockTransport). 실제 주소·CA·키 파일을 쓰지 않는다."""
    c = kure_client.KureClient(base="https://kure.invalid")
    c._key = KEY
    c._client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(handler), trust_env=False)
    return c


def _no_sleep():
    kure_client.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=_time.monotonic, time=_time.time)


def _restore():
    kure_client.time = _time


def _err(c, fn):
    try:
        fn(c)
    except kure_client.KureError as e:
        return e
    raise AssertionError("KureError가 나야 한다")


def test_503_retries_then_unavailable_with_cooldown():
    _no_sleep()
    try:
        calls = []

        def h(req):
            calls.append(1)
            return httpx.Response(503, json={"error": "wait_timeout"}, headers={"Retry-After": "5"})
        c = _client(h)
        e = _err(c, lambda c: c.regs_search("질의"))
        assert e.kind == "unavailable" and e.status == 503 and len(calls) == kure_client.RETRIES + 1, (e.kind, len(calls))
        e2 = _err(c, lambda c: c.regs_search("질의"))
        assert e2.kind == "cooldown" and len(calls) == kure_client.RETRIES + 1, "냉각 중엔 호출하지 않는다"
        assert KEY not in str(e) + str(e2) + repr(c)
    finally:
        _restore()


def test_connect_error_is_transient():
    def h(req):
        raise httpx.ConnectError("refused", request=req)
    c = _client(h)
    e = _err(c, lambda c: c.regs_search("질의"))
    assert e.kind == "connect" and not c.available()


def test_401_403_are_auth_errors_not_hidden():
    for status, reason in ((401, "unknown_key"), (403, "insufficient_scope")):
        calls = []

        def h(req, status=status, reason=reason):
            calls.append(1)
            return httpx.Response(status, json={"error": "x", "reason": reason})
        c = _client(h)
        e = _err(c, lambda c: c.regs_search("질의"))
        assert e.kind == "auth" and e.status == status and reason in str(e), (status, e.kind, str(e))
        assert len(calls) == 1, "권한 오류는 재시도하지 않는다"
        assert c.available(), "권한 오류는 냉각으로 숨기지 않는다(고치면 바로 복구)"
        assert KEY not in str(e)


def test_429_retries_then_unavailable():
    _no_sleep()
    try:
        c = _client(lambda req: httpx.Response(429, json={"error": "queue_full"}, headers={"Retry-After": "5"}))
        assert _err(c, lambda c: c.regs_search("q")).kind == "unavailable"
    finally:
        _restore()


# ── retrieve 강등 + 백업 배제 ──
MAIN = "20_규정원문/2000_감사·규정/2300_위임전결규정.md"
BAK = "90_관리/_backup/2300_위임전결규정-2026-08-05-000000.md"


class FakeCol:
    """legacy 색인 흉내: 같은 규정명·조 라벨의 본 파일·백업 청크가 섞여 있다."""
    rows = [("m1", "본 파일 제7조", {"규정명": "위임전결규정", "조": "제7조", "type": "regulation", "path": MAIN}),
            ("b1", "백업 제7조", {"규정명": "위임전결규정", "조": "제7조", "type": "regulation", "path": BAK}),
            ("b2", "백업 제2조", {"규정명": "위임전결규정", "조": "제2조", "type": "regulation", "path": BAK}),
            ("m2", "본 파일 제2조", {"규정명": "위임전결규정", "조": "제2조", "type": "regulation", "path": MAIN})]

    def get(self, where=None, include=None, **_k):
        rs = [r for r in self.rows if not where or all(r[2].get(k) == v for k, v in where.items())]
        return {"ids": [r[0] for r in rs], "documents": [r[1] for r in rs], "metadatas": [r[2] for r in rs]}

    def query(self, query_embeddings=None, n_results=10, where=None, include=None, **_k):
        rs = self.rows
        if where and "path" in where:
            rs = [r for r in rs if r[2]["path"] not in where["path"]["$nin"]]
        rs = rs[:n_results]
        return {"ids": [[r[0] for r in rs]], "documents": [[r[1] for r in rs]],
                "metadatas": [[r[2] for r in rs]], "distances": [[0.1] * len(rs)]}


class FakeEmbed:
    def encode(self, xs, normalize_embeddings=True):
        import numpy as np
        return np.array([[0.0, 1.0]])


def _retrieve_with(kure_exc, hybrid=False):
    saved = {k: os.environ.get(k) for k in ("RAG_UPLAW_LAYER", "RAG_PROCEDURE_PACK",
                                            "RAG_GRAPH_EXPAND_REGS", "RAG_GRAPH_EXPAND_ACTIONS")}
    for k in saved:
        os.environ[k] = "0"
    old = (rag_core.SEARCH_PROVIDER, rag_core.backend, kure_client._default, rag_core.INDEX_DIR, rag_core.HYBRID,
           rag_core.RERANK, rag_core.VALUE_STORE, rag_core.AMOUNT_ROUTE, rag_core.IMPACT_ROUTE,
           rag_core.DEFTERM_ROUTE, rag_core.EFFECTIVE_ROUTE, rag_core.APPROVAL_ROWS, rag_core.SCOPE_ANCHOR)

    class Boom:
        def regs_search(self, *a, **k):
            raise kure_exc
    rag_core.SEARCH_PROVIDER = "kurev2"
    rag_core.backend = lambda: (FakeEmbed(), FakeCol(), None)
    kure_client._default = Boom()
    rag_core.INDEX_DIR = tempfile.mkdtemp()
    rag_core.HYBRID, rag_core.RERANK = hybrid, False
    rag_core.VALUE_STORE = rag_core.AMOUNT_ROUTE = rag_core.IMPACT_ROUTE = rag_core.DEFTERM_ROUTE = False
    rag_core.EFFECTIVE_ROUTE = rag_core.APPROVAL_ROWS = rag_core.SCOPE_ANCHOR = False
    rag_core._state.clear()
    kp.reset()
    try:
        return rag_core.retrieve("위임 전결 기안자 결재는?", k=5)
    finally:
        (rag_core.SEARCH_PROVIDER, rag_core.backend, kure_client._default, rag_core.INDEX_DIR, rag_core.HYBRID,
         rag_core.RERANK, rag_core.VALUE_STORE, rag_core.AMOUNT_ROUTE, rag_core.IMPACT_ROUTE,
         rag_core.DEFTERM_ROUTE, rag_core.EFFECTIVE_ROUTE, rag_core.APPROVAL_ROWS, rag_core.SCOPE_ANCHOR) = old
        rag_core._state.clear()
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_fallback_marked_and_no_backup_dense():
    ctx, srcs = _retrieve_with(kure_client.KureError("HTTP 503 {}", status=503))
    assert srcs and all(s.get("provider_fallback") == "unavailable" for s in srcs), [s.get("provider_fallback") for s in srcs]
    assert "백업" not in ctx and all(s.get("slug") == "2300_위임전결규정" for s in srcs), ctx


def test_fallback_hybrid_bm25_no_backup():
    ctx, srcs = _retrieve_with(kure_client.KureError("접속 실패(ConnectError)", kind="connect"), hybrid=True)
    assert srcs and "백업" not in ctx, ctx
    assert all(s.get("provider_fallback") == "connect" for s in srcs)


def test_auth_error_reported_not_hidden():
    kp.STATS.update(last_ok_at=0.0, last_error_at=0.0, auth_errors=0)
    ctx, srcs = _retrieve_with(kure_client.KureError("HTTP 401 {'reason': 'unknown_key'}", status=401))
    assert all(s.get("provider_fallback") == "auth" for s in srcs)
    assert kp.STATS["auth_errors"] >= 1 and kp.health_state() == "auth", kp.STATS
    assert "백업" not in ctx


def test_health_recovers_after_success():
    kp.note_failure("auth", "HTTP 403")
    assert kp.health_state() == "auth"
    kp.STATS["last_ok_at"] = _time.time() + 1
    assert kp.health_state() == "ok"


def test_agent_chunks_exclude_backup():
    import agent_core
    old = rag_core.backend
    rag_core.backend = lambda: (FakeEmbed(), FakeCol(), None)
    try:
        got = agent_core._chunks_of("위임전결규정")
        assert got and all("_backup" not in m["path"] for _, _, m in got), got
    finally:
        rag_core.backend = old


def test_derived_index_rows_exclude_backup():
    import json
    d = tempfile.mkdtemp()
    Path(d, "defterms.json").write_text(json.dumps({"terms": {"연구원": [{"path": MAIN, "조": "제2조"}, {"path": BAK}],
                                                              "백업만": [{"path": BAK}]}}, ensure_ascii=False))
    Path(d, "article_status.json").write_text(json.dumps({"articles": {"위임전결규정#제7조": {"path": BAK},
                                                                       "여비규정#제1조": {"path": "20_규정원문/x.md"}}},
                                                         ensure_ascii=False))
    vs = Path(d, "value_store.json")
    vs.write_text(json.dumps({"rows": [{"파일": BAK, "규정명": "위임전결규정"}, {"파일": MAIN, "규정명": "위임전결규정"}]},
                             ensure_ascii=False))
    old = (rag_core.INDEX_DIR, rag_core.VALUE_STORE_PATH)
    rag_core.INDEX_DIR, rag_core.VALUE_STORE_PATH = d, str(vs)
    rag_core._state.clear()
    try:
        assert rag_core._ensure_defterms() == {"연구원": [{"path": MAIN, "조": "제2조"}]}
        assert list(rag_core._ensure_article_status()) == ["여비규정#제1조"]
        assert [r["파일"] for r in rag_core._ensure_value_store()] == [MAIN]
    finally:
        rag_core.INDEX_DIR, rag_core.VALUE_STORE_PATH = old
        rag_core._state.clear()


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
