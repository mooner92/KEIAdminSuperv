#!/usr/bin/env python3
"""test_kure_provider.py — 검색 제공자 kurev2(data05 KURE v2) 어댑터 유닛. 네트워크·모델·Chroma 미사용.

지키는 것(2026-10-22 운영자 지시):
  · 기본값 legacy — 미설정이면 data05를 부르지 않는다.
  · 규정 조회 전용 — 클라이언트가 /v1/regs/* 밖(기록물 등)을 부를 수 없다 · 키는 repr·예외에 없다 ·
    600보다 넓은 권한의 키 파일은 쓰지 않는다 · TLS 검증을 끄는 코드가 없다.
  · 자료 범위 — flat·doc_types=null·include_hidden=false로 검색(basis 97개로 줄이지 않음).
  · 유형·경고 보존 — 내부기준·현행 확인필요 표지가 근거 블록 머리와 srcs에 남는다. 확인필요를 현행으로
    확정하지 않는다(답변 노트) · 내부기준은 regulation 근거로 유지(무효화하지 않음).
  · 상위법령 분리 — 사내 근거 좌석에 섞이지 않고 '상위 법령 — 사내 규정 아님' 레이어로만 붙는다.
  · 매핑 — 경로·규정명·조문으로만. horong.v1_chunk_ids는 읽지 않는다.
  · 부칙 조문번호가 본문 제1조로 둔갑하지 않는다(효력 오버레이·적용범위 앵커 오작동 방지).
  · 강등 — data05 실패면 legacy 결과(provider_fallback 표지) · absent 도구는 로컬 핵심어 검사 그대로.

실행: .venv/bin/python tools/test_kure_provider.py
"""
import os
import stat
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.pop("RAG_SEARCH_PROVIDER", None)
import kure_client  # noqa: E402
import kure_provider as kp  # noqa: E402
import rag_core  # noqa: E402
import refusal_detect  # noqa: E402


def _hit(rank, doc_type, name, label, path, *, art=None, annex=None, part=None, warns=(), passage=None,
         chunk=None, basis=True):
    return {"rank": rank, "chunk_id": chunk or f"c{rank}-{abs(hash((name, label))) % 9999}",
            "unit_ids": [], "doc_id": "reg-000000000000", "doc_name": name, "doc_type": doc_type,
            "labels": [label] if label else [], "article_nos": [art] if art else [],
            "annex_nos": [annex] if annex else [], "heading_path": [], "part": part,
            "passage": passage or f"{name} {label} 본문", "score": {"type": "maxsim_plaid", "value": 1.0 / rank},
            "source": {"kind": "regs_md", "path": path, "char_start": 0, "char_end": 1, "body_sha256": "x"},
            "currency": {"confirmed": False}, "basis_eligible": basis,
            "horong": {"doc_path": path, "v1_chunk_ids": ["SHOULD-NOT-BE-USED#1"], "slug": None},
            "warnings": [{"code": "CURRENCY_UNCONFIRMED"}] + [{"code": w} for w in warns]}


REG = "20_규정원문/4000_보수·여비/4300_여비규정.md"
DEL = "20_규정원문/2000_감사·규정/2300_위임전결규정.md"
INT = "20_규정원문/0000_미분류/국외출장 운영 가이드.md"
LAW = "25_상위법령/법령/공공기관의 운영에 관한 법률.md"
SYS = "40_시스템/행정관리(ERP)/ERP 시스템 · 복무관리.md"


class FakeClient:
    def __init__(self, body=None, exc=None):
        self.body, self.exc, self.calls = body, exc, []

    def regs_search(self, query, k=15, mode="flat", doc_types=None, include_hidden=False):
        self.calls.append({"query": query, "k": k, "mode": mode, "doc_types": doc_types,
                           "include_hidden": include_hidden})
        if self.exc:
            raise self.exc
        return self.body


def _isolate():
    kp.reset()
    kp._cache["local"] = ({}, {})            # 로컬 Chroma 메타 미사용
    os.environ.pop("VAULT_DIR", None)        # 원문 대조 '미확인'


# ── 라벨 정규화 ──
def test_jo_article_and_branch():
    assert kp.jo_of("제33조(출장복명서)", None, "33") == ("article", "제33조")
    assert kp.jo_of("제17조의5(특례)", None, "17의5") == ("article", "제17조의5")
    assert kp.jo_of("제4조의2(정의)") == ("article", "제4조의2")


def test_jo_annex_form_preamble():
    assert kp.jo_of("별표", None, None, "2") == ("annex", "별표 2")
    assert kp.jo_of("별표") == ("annex", "별표")
    assert kp.jo_of("별표 5") == ("annex", "별표 5")
    assert kp.jo_of("별지 제3호서식") == ("form", "별지 제3호")
    assert kp.jo_of("머리말") == ("preamble", "")


def test_buchik_never_becomes_body_article():
    kind, jo = kp.jo_of("부 칙 <1997. 9. 8.>", None, "1")
    assert kind == "buchik" and jo == "부칙 <1997. 9. 8.>", jo
    assert not jo.startswith("제"), "부칙이 본문 제1조로 둔갑하면 효력 오버레이·적용범위 앵커가 오작동한다"


def test_guide_heading_and_title_chunk():
    assert kp.jo_of("□ 개인차량 이용 사유", doc_name="여비 QnA", regulation_like=False) == ("heading", "□ 개인차량 이용 사유")
    assert kp.jo_of("여비 QnA", doc_name="여비 QnA", regulation_like=False) == ("heading", "")


# ── hit 매핑 ──
def test_unknown_doc_type_fail_closed():
    _isolate()
    assert kp.to_entry(_hit(1, "관리기록", "changelog", "x", "90_관리/_changelog/a.md")) is None


def test_internal_standard_kept_as_regulation_with_label():
    _isolate()
    i, doc, m = kp.to_entry(_hit(1, "내부기준(규정번호 없음)", "국외출장 운영 가이드", "머리말", INT,
                                 part="9/11", warns=("NOT_REGULATION",), basis=False))
    assert m["type"] == "regulation", "내부기준을 무효화하지 않는다 — 104 색인과 같은 regulation"
    assert "내부기준" in kp.label_extra(m)
    assert m["분류"] == "0000_미분류" and m["부분"] == "9/11"


def test_need_check_label_and_no_v1_chunk_ids():
    _isolate()
    i, doc, m = kp.to_entry(_hit(1, "규정", "위임전결규정", "제3조(전결의 책임)", DEL, art="3",
                                 warns=("NEED_MANUAL_CHECK",), basis=False))
    assert m["조"] == "제3조" and m["type"] == "regulation"
    assert "현행 여부 확인필요" in kp.label_extra(m)
    assert "SHOULD-NOT-BE-USED" not in repr((i, doc, m)), "v1_chunk_ids 후보를 쓰면 안 된다"
    s = rag_core._src(doc, m, None)
    assert s["slug"] == "2300_위임전결규정", "출처 링크(slug)는 경로 stem"


# ── 검색(자료 범위·상위법령 분리·exact 좌석) ──
def _search_body():
    return {"release_id": "r-test", "request_id": "q1", "groups": [
        {"id": "results", "hits": [
            _hit(1, "규정", "위임전결규정", "별표", DEL, part="2/9", warns=("NEED_MANUAL_CHECK",), basis=False),
            _hit(2, "규정", "여비규정", "제16조(일비)", REG, art="16"),
            _hit(3, "상위법령", "공공기관의 운영에 관한 법률", "제44조(물품구매)", LAW, art="44"),
            _hit(4, "내부기준(규정번호 없음)", "국외출장 운영 가이드", "머리말", INT, basis=False),
            _hit(5, "규정", "여비규정", "제18조(근무지 내)", REG, art="18"),
            _hit(6, "규정", "여비규정", "제2조(여비의 종류)", REG, art="2"),
            _hit(7, "시스템설명", "ERP 시스템 · 복무관리", "국내출장정산신청", SYS, basis=False),
            _hit(12, "상위법령", "공공기관의 운영에 관한 법률", "제1조(목적)", LAW, art="1"),
        ]},
        {"id": "exact", "hits": [_hit(1, "규정", "여비규정", "제9조(정산)", REG, art="9", chunk="exact9")]},
    ]}


def test_search_scope_flat_all_types_not_basis_only():
    _isolate()
    fc = FakeClient(_search_body())
    old = kure_client._default
    kure_client._default = fc
    try:
        kp.search("질의", 5)
    finally:
        kure_client._default = old
    c = fc.calls[0]
    assert c["mode"] == "flat" and c["doc_types"] is None and c["include_hidden"] is False, c


def test_search_separates_uplaw_and_exact_seat():
    _isolate()
    old = kure_client._default
    kure_client._default = FakeClient(_search_body())
    try:
        r = kp.search("여비규정 제9조 정산", 5)
    finally:
        kure_client._default = old
    types = [r["entries"][i][1]["type"] for i in r["order"]]
    assert "uplaw" not in types, "상위법령이 사내 근거 좌석에 섞이면 안 된다"
    assert len(r["uplaw"]) == 1, "순위 게이트(8위 안) 통과한 상위법령만"
    assert r["order"][4] == "kure:exact9", "exact 1위가 top-k 밖이면 k번째 좌석"
    assert r["entries"]["kure:exact9"][1].get("kure_exact")


# ── retrieve 배선(로컬 Chroma는 가짜 — kurev2 경로가 로컬 밀집 검색을 부르지 않는지까지) ──
class FakeCol:
    def __init__(self, allow_query=False):
        self.allow_query = allow_query

    def get(self, **_k):
        return {"ids": [], "metadatas": [], "documents": []}

    def query(self, **_k):
        assert self.allow_query, "kurev2 후보 단계에서 로컬 밀집 검색을 부르면 안 된다"
        return {"ids": [["L1"]], "documents": [["legacy 본문"]],
                "metadatas": [[{"규정명": "여비규정", "조": "제16조", "type": "regulation",
                                "path": REG, "분류": "4000_보수·여비"}]], "distances": [[0.2]]}


class FakeEmbed:
    def encode(self, xs, normalize_embeddings=True):
        import numpy as np
        return np.array([[0.0, 1.0]])


def _with_retrieve(provider, client, col, env=None):
    saved = {k: os.environ.get(k) for k in ("RAG_UPLAW_LAYER", "RAG_PROCEDURE_PACK",
                                            "RAG_GRAPH_EXPAND_REGS", "RAG_GRAPH_EXPAND_ACTIONS")}
    for k in saved:
        os.environ[k] = "0"
    os.environ.update(env or {})
    old = (rag_core.SEARCH_PROVIDER, rag_core.backend, kure_client._default, rag_core.INDEX_DIR,
           rag_core.HYBRID, rag_core.RERANK, rag_core.TABLE_GUARD, rag_core.SCOPE_ANCHOR,
           rag_core.VALUE_STORE, rag_core.AMOUNT_ROUTE, rag_core.IMPACT_ROUTE, rag_core.DEFTERM_ROUTE)
    rag_core.SEARCH_PROVIDER = provider
    # 로컬 파생 인덱스(tools/index 사본이 있으면 수치 스토어 등이 붙는다)와 무관하게 배선만 본다
    rag_core.VALUE_STORE = rag_core.AMOUNT_ROUTE = rag_core.IMPACT_ROUTE = rag_core.DEFTERM_ROUTE = False
    rag_core.backend = lambda: (FakeEmbed(), col, None)
    kure_client._default = client
    rag_core.INDEX_DIR = tempfile.mkdtemp()     # 파생 인덱스 없음 → 오버레이 무발동
    rag_core.HYBRID = rag_core.RERANK = False
    rag_core._state.clear()
    _isolate()
    try:
        return rag_core.retrieve("국내 출장 일비는 얼마인가요?", k=5)
    finally:
        (rag_core.SEARCH_PROVIDER, rag_core.backend, kure_client._default, rag_core.INDEX_DIR,
         rag_core.HYBRID, rag_core.RERANK, rag_core.TABLE_GUARD, rag_core.SCOPE_ANCHOR,
         rag_core.VALUE_STORE, rag_core.AMOUNT_ROUTE, rag_core.IMPACT_ROUTE, rag_core.DEFTERM_ROUTE) = old
        rag_core._state.clear()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_retrieve_kurev2_labels_and_uplaw_layer():
    ctx, srcs = _with_retrieve("kurev2", FakeClient(_search_body()), FakeCol(), {"RAG_UPLAW_LAYER": "1"})
    heads = [b.split("\n", 1)[0] for b in ctx.split("\n\n---\n\n")]
    assert any("위임전결규정 별표" in h and "현행 여부 확인필요" in h for h in heads), heads
    assert any("국외출장 운영 가이드" in h and "내부기준" in h for h in heads), heads
    up = [h for h in heads if "상위 법령 — 사내 규정 아님" in h]
    assert len(up) == 1 and "출처: 국가 법령" in up[0], up
    assert heads.index(up[0]) >= 5, "상위법령은 사내 근거 뒤에만"
    main = [s for s in srcs if not s.get("uplaw")]
    assert all(s.get("provider") == "kurev2" for s in main)
    assert all("kure_warnings" in s and "kure_doc_type" in s for s in main)
    assert not any(s.get("provider_fallback") for s in srcs)


def test_retrieve_default_legacy_never_calls_data05():
    class Boom(FakeClient):
        def regs_search(self, *a, **k):
            raise AssertionError("legacy 기본값에서 data05를 부르면 안 된다")
    ctx, srcs = _with_retrieve("legacy", Boom(), FakeCol(allow_query=True))
    assert srcs and srcs[0]["규정명"] == "여비규정" and "provider" not in srcs[0]


def test_retrieve_kurev2_failure_falls_back_to_legacy():
    ctx, srcs = _with_retrieve("kurev2", FakeClient(exc=kure_client.KureError("HTTP 503 {}")),
                               FakeCol(allow_query=True))
    assert srcs and srcs[0]["규정명"] == "여비규정"
    assert all(s.get("provider_fallback") for s in srcs), "강등 사실이 남아야 한다"


def test_default_provider_is_legacy():
    import importlib
    os.environ.pop("RAG_SEARCH_PROVIDER", None)
    importlib.reload(rag_core)
    assert rag_core.SEARCH_PROVIDER == "legacy"


# ── 답변 노트(확인필요를 현행으로 확정하지 않음) ──
def test_currency_note_only_when_cited():
    srcs = [{"규정명": "위임전결규정", "kure_warnings": ["CURRENCY_UNCONFIRMED", "NEED_MANUAL_CHECK"]},
            {"규정명": "여비규정", "kure_warnings": ["CURRENCY_UNCONFIRMED"]}]
    n = kp.currency_note("**원장 전결입니다.** [위임전결규정 별표]", srcs)
    assert n.startswith(kp.CURRENCY_NOTE_TITLE) and "위임전결규정" in n and "여비규정" not in n
    assert kp.currency_note("**일비는 12,345원** [여비규정 별표 2]", srcs) == ""
    assert rag_core._currency_note("아무 답", [{"규정명": "여비규정", "조": "제16조"}]) == "", "legacy 불변"


def test_currency_note_corrects_current_claim():
    srcs = [{"규정명": "위임전결규정", "kure_warnings": ["NEED_MANUAL_CHECK"]}]
    assert "확정된 사실이 아닙니다" in kp.currency_note("위임전결규정은 개정되어 현행이므로 …", srcs)
    assert "확정된 사실이 아닙니다" not in kp.currency_note("위임전결규정 별표에 따르면 …", srcs)


def test_currency_note_is_registered_tail_note():
    assert kp.CURRENCY_NOTE_TITLE in refusal_detect.NOTE_TITLES
    ans = ("**출장 복명서는 11일 이내에 제출합니다.**\n\n최종 판단은 원문을 확인하세요.\n\n"
           + kp.currency_note("위임전결규정", [{"규정명": "위임전결규정", "kure_warnings": ["NEED_MANUAL_CHECK"]}]))
    assert not refusal_detect.is_refusal(ans)


# ── 클라이언트 안전장치 ──
def test_client_rejects_non_allowed_paths():
    """허용 목록 밖(지표·버전·기록물의 다른 경로·메서드 불일치)은 요청 전에 막힌다. 기록물은 2026-11-13부터
    POST /v1/records/search · GET /v1/records/doc 두 개만 허용(docs/75 §15 — 세부는 test_kure_records.py)."""
    c = kure_client.KureClient(key_file="/nonexistent", ca_file="/nonexistent")
    for m, p in (("GET", "/v1/records/search"), ("POST", "/v1/records/doc"), ("GET", "/v1/records/xxx"),
                 ("GET", "/v1/metrics"), ("GET", "/v1/version"), ("GET", "/v1/regs/../metrics")):
        try:
            c._request(m, p)
        except kure_client.KureError as e:
            assert "허용되지 않은 경로" in str(e)
        else:
            raise AssertionError(f"{m} {p} 호출이 막히지 않음")


def test_client_refuses_loose_key_permissions_and_hides_key():
    d = tempfile.mkdtemp()
    kf = os.path.join(d, "k.key")
    with open(kf, "w") as f:
        f.write("SECRET-TEST-VALUE\n")
    os.chmod(kf, 0o644)
    c = kure_client.KureClient(key_file=kf)
    try:
        c._load_key()
    except kure_client.KureError as e:
        assert "SECRET" not in str(e)
    else:
        raise AssertionError("644 키 파일을 받아들이면 안 된다")
    os.chmod(kf, stat.S_IRUSR | stat.S_IWUSR)
    assert c._load_key() == "SECRET-TEST-VALUE"
    c._key = "SECRET-TEST-VALUE"
    assert "SECRET" not in repr(c)


def test_no_tls_disable_and_only_two_records_paths_in_source():
    src = (HERE / "kure_client.py").read_text(encoding="utf-8") + (HERE / "kure_provider.py").read_text(encoding="utf-8")
    src += (HERE / "kure_records.py").read_text(encoding="utf-8")
    for bad in ("verify=False", "CERT_NONE", "check_hostname = False", "check_hostname=False"):
        assert bad not in src, bad
    import re as _re
    nodoc = _re.sub(r'"""[\s\S]*?"""', "", src)                       # 독스트링 제외(설명 문장)
    code = [ln.split("  #", 1)[0] for ln in nodoc.splitlines() if not ln.lstrip().startswith("#")]
    paths = {m for ln in code for m in _re.findall(r"/v1/records/[A-Za-z_]*", ln)}
    assert paths <= {"/v1/records/search", "/v1/records/doc", "/v1/records/"}, paths   # 두 경로(+접두 판정)만
    assert not any("/v1/metrics" in ln for ln in code), "지표 경로 호출 코드가 있으면 안 된다"
    assert not any("v1_chunk_ids" in ln for ln in code if "⛔" not in ln), "v1_chunk_ids 사용 금지"
    assert "aurora" not in src.lower()


def test_absent_tool_unchanged_semantics():
    import agent_core
    import inspect
    body = inspect.getsource(agent_core.tool_absent)
    assert "kure" not in body.lower() and "resolve" not in body, "absent는 로컬 핵심어 존재 검사 그대로"


def test_agent_dedup_keeps_currency_warnings():
    import agent_core
    route = {"규정명": "위임전결규정", "조": "별표", "amount_route": True}
    hit = {"규정명": "위임전결규정", "조": "별표", "kure_doc_type": "규정",
           "kure_warnings": ["CURRENCY_UNCONFIRMED", "NEED_MANUAL_CHECK"]}
    out = agent_core._dedup([route, hit, dict(hit)])
    # 라우팅 근거(금액 판정)와 원문 근거는 따로 남는다(2026-10-23) — 표지는 원문 근거 쪽에 그대로 있다
    assert len(out) == 2 and out[0].get("amount_route") and not out[1].get("amount_route"), out
    assert any("NEED_MANUAL_CHECK" in (s.get("kure_warnings") or []) for s in out), "중복 제거가 현행 확인 표지를 지우면 안 된다"
    assert kp.currency_note("**부서장입니다.** [위임전결규정 별표]", out), "노트가 붙어야 한다"


def test_ref_normalization():
    assert kp.ref_of(" 제 16 조 ") == "제16조"
    assert kp.ref_of("별표 2") == "별표2"
    assert kp.ref_of("16조") == "제16조"
    assert kp.ref_of("17의5") == "17의5"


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
