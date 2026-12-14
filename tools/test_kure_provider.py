#!/usr/bin/env python3
"""test_kure_provider.py — 검색 제공자 kurev2(data05 행정 지식 베이스 adminkb) 어댑터 유닛. 네트워크·모델·Chroma 미사용.

지키는 것(2026-10-22 운영자 지시 + 2026-12-13 서버 교체):
  · 기본값 legacy — 미설정이면 data05를 부르지 않는다.
  · 규정 조회 전용 — 클라이언트는 허용 목록(메서드+경로 정확히) 밖을 부를 수 없다 · 키는 repr·예외에 없다 ·
    600보다 넓은 권한의 키 파일은 쓰지 않는다 · TLS 검증을 끄는 코드가 없다.
  · 검색은 kind="docs"만(규칙 카드·후보 미수신) · 근거(규정·상위법령)/참고(그 밖) 두 번 → 근거부터 번갈아 합침 ·
    전 유형 사용(basis로 줄이지 않음).
  · LLM이 읽는 본문은 단락 전문(/v1/unit) — 발췌(snippet)를 전문처럼 쓰지 않는다. 전문을 못 받은 단락은 버린다.
  · 숨김 — 104 exclude.json·_backup 문서는 근거로 쓰지 않는다(새 서버는 구판 숨김 구분이 없다).
  · 상위법령 분리 — 사내 근거 좌석에 섞이지 않고 '상위 법령 — 사내 규정 아님' 레이어로만 붙는다.
  · 매핑 — 경로·규정명·조문으로만. 규정명은 104 로컬 메타(경로) → 없으면 번호 접두를 뗀 제목.
  · 부칙 조문번호가 본문 제1조로 둔갑하지 않는다(효력 오버레이·적용범위 앵커 오작동 방지).
  · 원문대조 — 전문이 104 볼트 같은 파일에 있는지(위치를 char_start/end로).
  · 강등 — data05 실패면 legacy 결과(provider_fallback 표지) · absent 도구는 로컬 핵심어 검사 그대로.

실행: .venv/bin/python tools/test_kure_provider.py
"""
import os
import stat
import sys
import tempfile
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.pop("RAG_SEARCH_PROVIDER", None)
import kure_client  # noqa: E402
import kure_provider as kp  # noqa: E402
import rag_core  # noqa: E402
import refusal_detect  # noqa: E402

REG = "20_규정원문/4000_보수·여비/4300_여비규정.md"
DEL = "20_규정원문/2000_감사·규정/2300_위임전결규정.md"
GUI = "10_업무가이드/4000_보수·여비/국외출장 운영 가이드.md"
LAW = "25_상위법령/법령/공공기관의 운영에 관한 법률.md"
SYS = "40_시스템/행정관리(ERP)/ERP 시스템 · 복무관리.md"
OLD = "20_규정원문/0000_미분류/국외출장 운영 가이드_2.md"       # exclude.json에 든 구판·중복
BAK = "90_관리/_backup/2300_위임전결규정-2026-08-05-173453.md"


def _u(uid, kind, doc, path, label=None, heading="", snippet="…발췌…"):
    return {"id": uid, "doc_id": uid.split("#")[0], "doc": doc, "doc_kind": kind, "path": path,
            "heading": heading, "label": label, "snippet": snippet}


TEXT = {}   # 단락 id → 전문(가짜 /v1/unit)


class FakeClient:
    """새 서버 흉내: search(근거/참고 doc_kinds로 갈라 응답)·unit·docs·toc·article."""
    def __init__(self, basis=(), ref=(), exc=None, docs=(), toc=None, article=None):
        self.basis, self.ref, self.exc = list(basis), list(ref), exc
        self._docs, self._toc, self._article = list(docs), toc or {}, article or {}
        self.calls = []

    def search(self, q, limit=10, doc_kinds=None):
        self.calls.append({"q": q, "limit": limit, "doc_kinds": doc_kinds})
        if self.exc:
            raise self.exc
        if doc_kinds and "규정" in doc_kinds:
            units = self.basis
        elif doc_kinds:
            units = self.ref
        else:
            units = self.basis + self.ref
        return {"query": q, "units": units[:limit], "cards": [], "rules": [], "note": ""}

    def unit(self, uid):
        self.calls.append({"unit": uid})
        if uid in TEXT:
            return 200, {"id": uid, "text": TEXT[uid]}
        return 404, {"error": "그런 단락이 없습니다"}

    def docs(self, q=None, kind=None):
        return {"docs": self._docs}

    def toc(self, doc):
        if doc in self._toc:
            return 200, {"doc": {}, "units": self._toc[doc]}
        return 404, {"error": "그런 문서가 없습니다"}

    def article(self, doc, ref):
        self.calls.append({"article": (doc, ref)})
        if (doc, ref) in self._article:
            return 200, {"ref": ref, "doc": {}, "units": self._article[(doc, ref)], "later": []}
        return 404, {"error": "그 문서에 그런 조문이 없습니다", "doc": doc, "ref": ref}


def _isolate(local=None, exclude=("국외출장 운영 가이드_2",)):
    kp.reset()
    kp._cache["local"] = local or ({}, {})   # 로컬 Chroma 메타 미사용
    kp._cache["exclude"] = set(exclude)
    os.environ.pop("VAULT_DIR", None)        # 원문 대조 '미확인'


def _with_client(fc, fn):
    old = kure_client._default
    kure_client._default = fc
    try:
        return fn()
    finally:
        kure_client._default = old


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


def test_unit_jo_buchik_never_becomes_body_article():
    kind, jo = kp.unit_jo("제1조", "부 칙 <1997. 9. 8.>", "제1조(시행일) 이 규정은 …", "여비규정", True)
    assert kind == "buchik" and jo == "부칙 <1997. 9. 8.>", jo
    assert not jo.startswith("제"), "부칙이 본문 제1조로 둔갑하면 효력 오버레이·적용범위 앵커가 오작동한다"


def test_unit_jo_article_annex_preamble_guide():
    assert kp.unit_jo("제9조", "제1장 총칙", "제9조(정산) …", "여비규정", True) == ("article", "제9조")
    assert kp.unit_jo("제16조의2", "제3장", "…", "여비규정", True) == ("article", "제16조의2")
    assert kp.unit_jo(None, "[별표 2] 국외 여비 지급표", "…", "여비규정", True) == ("annex", "별표 2")
    assert kp.unit_jo(None, "제3장", "[별표 1] 국내 여비 지급표\n…", "여비규정", True) == ("annex", "별표 1")
    assert kp.unit_jo(None, "", "이 규정은 …", "여비규정", True) == ("preamble", "")
    assert kp.unit_jo(None, "4300_여비규정", "…", "여비규정", True) == ("preamble", "")
    assert kp.unit_jo(None, "□ 개인차량 이용 사유", "…", "여비 QnA", False) == ("heading", "□ 개인차량 이용 사유")
    assert kp.unit_jo(None, "여비 QnA", "…", "여비 QnA", False) == ("heading", "")


def test_doc_name_prefers_local_meta_then_strips_number():
    _isolate(local=({GUI: {"규정명": "국외출장 운영 가이드(요약)"}}, {}))
    assert kp.doc_name("국외출장 운영 가이드", GUI) == "국외출장 운영 가이드(요약)", "104 규정명이 출처 태그 기준"
    assert kp.doc_name("4300_여비규정", REG) == "여비규정", "번호 접두는 뗀다(legacy 태그와 같게)"
    assert kp.doc_name("KEI Library Guide", "10_업무가이드/x/KEI Library Guide.md") == "KEI Library Guide"


# ── 단락 매핑 ──
def test_unknown_kind_hidden_and_empty_fail_closed():
    _isolate()
    assert kp.to_entry(_u("d:x#1", "관리기록", "changelog", "90_관리/_changelog/a.md"), "본문") is None
    assert kp.to_entry(_u("d:o#1", "규정", "국외출장 운영 가이드_2", OLD), "본문") is None, "exclude.json 구판·중복"
    assert kp.to_entry(_u("d:b#1", "규정", "2300_위임전결규정-2026-08-05-173453", BAK), "본문") is None, "_backup"
    assert kp.to_entry(_u("d:r#1", "규정", "4300_여비규정", REG, "제9조"), "") is None, "전문 없으면 버린다"


def test_entry_maps_types_and_keeps_full_text_not_snippet():
    _isolate()
    i, doc, m = kp.to_entry(_u("d:r#10", "규정", "4300_여비규정", REG, "제9조", "제1장 총칙", snippet="발췌만"),
                            "제9조(정산) ① 전문 …", rank=3, lane="basis")
    assert i == "kure:d:r#10" and doc.startswith("제9조(정산)") and "발췌만" not in doc
    assert m["규정명"] == "여비규정" and m["조"] == "제9조" and m["type"] == "regulation"
    assert m["kure_rank"] == 3 and m["kure_lane"] == "basis" and m["kure_chunk_id"] == "d:r#10"
    assert m["분류"] == "4000_보수·여비" and m["원문대조"] == "미확인"
    s = rag_core._src(doc, m, None)
    assert s["slug"] == "4300_여비규정" and s["tag"] == "여비규정 제9조", s
    for kind, typ in (("대외업무", "guide"), ("시스템설명", "system"), ("용어집", "term"), ("상위법령", "uplaw")):
        assert kp.to_entry(_u("d:z#1", kind, "x", "10_업무가이드/x/x.md"), "본문")[2]["type"] == typ


def test_passage_check_against_vault():
    d = tempfile.mkdtemp()
    p = Path(d, REG)
    p.parent.mkdir(parents=True)
    p.write_text("# 여비규정\n\n제9조(정산) ① 출장자는\n  돌아온 날부터 13일 이내에 정산한다.\n", encoding="utf-8")
    _isolate()
    os.environ["VAULT_DIR"] = d
    try:
        st, a, b = kp.locate(REG, "제9조(정산) ① 출장자는\n  돌아온 날부터 13일 이내에 정산한다.")
        assert st == "일치" and a == len("# 여비규정\n\n"), (st, a, b)
        st, a, b = kp.locate(REG, "제9조(정산) ① 출장자는 돌아온 날부터 13일 이내에 정산한다.")
        assert st == "일치" and a is not None, "공백만 다르면 일치"
        assert kp.locate(REG, "제9조(정산) ① 출장자는 돌아온 날부터 30일 이내에 정산한다.")[0] == "불일치"
        assert kp.locate("20_규정원문/없는파일.md", "x")[0] == "미확인"
        m = kp.to_entry(_u("d:r#10", "규정", "4300_여비규정", REG, "제9조"), "30일 이내")[2]
        assert m["원문대조"] == "불일치" and "PASSAGE_HASH_MISMATCH" in m["kure_warnings"]
        assert "불일치" in kp.label_extra(m)
    finally:
        os.environ.pop("VAULT_DIR", None)


# ── 검색(두 번 부르기·합치기·상위법령 분리·숨김·전문) ──
def _bodies():
    basis = [_u("d:del#5", "규정", "2300_위임전결규정", DEL, None, "[별표] 위임전결 기준표"),
             _u("d:reg#17", "규정", "4300_여비규정", REG, "제16조", "제3장 일비"),
             _u("d:law#3", "상위법령", "공공기관의 운영에 관한 법률", LAW, "제44조", ""),
             _u("d:old#1", "규정", "국외출장 운영 가이드_2", OLD, None, ""),
             _u("d:reg#19", "규정", "4300_여비규정", REG, "제18조", "제3장 일비"),
             _u("d:reg#3", "규정", "4300_여비규정", REG, "제2조", "제1장 총칙"),
             _u("d:reg#99", "규정", "4300_여비규정", REG, "제50조", "")]   # 전문 없음(404) → 버림
    ref = [_u("d:gui#2", "업무가이드", "국외출장 운영 가이드", GUI, None, "□ 출장 준비"),
           _u("d:sys#4", "시스템설명", "ERP 시스템 · 복무관리", SYS, None, "국내출장정산신청")]
    for u in basis + ref:
        if u["id"] != "d:reg#99":
            TEXT[u["id"]] = f"{u['doc']} {u['label'] or u['heading']} 전문"
    return basis, ref


def test_search_two_calls_docs_only_basis_and_reference():
    _isolate()
    fc = FakeClient(*_bodies())
    _with_client(fc, lambda: kp.search("질의", 5))
    s = [c for c in fc.calls if "q" in c]
    assert len(s) == 2 and s[0]["doc_kinds"] == ["규정", "상위법령"], s
    assert set(s[1]["doc_kinds"]) == {"업무가이드", "대외업무", "시스템설명", "용어집"}, "참고 자료도 쓴다(basis로 줄이지 않음)"


def test_search_interleaves_basis_first_and_separates_uplaw():
    _isolate()
    r = _with_client(FakeClient(*_bodies()), lambda: kp.search("여비 정산", 5))
    names = [(r["entries"][i][1]["규정명"], r["entries"][i][1]["조"]) for i in r["order"]]
    assert names[:4] == [("위임전결규정", "별표"), ("국외출장 운영 가이드", "□ 출장 준비"),
                         ("여비규정", "제16조"), ("ERP 시스템 · 복무관리", "국내출장정산신청")], names
    types = [r["entries"][i][1]["type"] for i in r["order"]]
    assert "uplaw" not in types, "상위법령이 사내 근거 좌석에 섞이면 안 된다"
    assert r["uplaw"] == ["kure:d:law#3"], "순위 게이트(8위 안) 통과한 상위법령만"
    assert "kure:d:old#1" not in r["entries"], "exclude.json 구판·중복은 근거로 쓰지 않는다"
    assert "kure:d:reg#99" not in r["entries"], "전문을 못 받은 단락은 버린다"
    assert all("발췌" not in r["entries"][i][0] for i in r["order"]), "LLM 본문은 발췌가 아니라 전문"


def test_search_single_call_when_split_off():
    _isolate()
    old = kp.SPLIT
    kp.SPLIT = False
    try:
        fc = FakeClient(*_bodies())
        r = _with_client(fc, lambda: kp.search("질의", 5))
    finally:
        kp.SPLIT = old
    s = [c for c in fc.calls if "q" in c]
    assert len(s) == 1 and s[0]["doc_kinds"] is None
    assert r["uplaw"] == ["kure:d:law#3"] and r["order"][0] == "kure:d:del#5"


def test_search_uplaw_rank_gate():
    _isolate()
    basis = [_u(f"d:reg#{n}", "규정", "4300_여비규정", REG, f"제{n}조") for n in range(1, 9)]
    basis.append(_u("d:law#9", "상위법령", "공공기관의 운영에 관한 법률", LAW, "제1조"))
    for u in basis:
        TEXT[u["id"]] = "전문"
    r = _with_client(FakeClient(basis, []), lambda: kp.search("질의", 5, pool=10))
    assert r["uplaw"] == [], "근거 검색 9위 상위법령은 레이어에 붙이지 않는다"


# ── 에이전트 도구(조문·별표·목차) ──
_DOCS = [{"id": "d:reg", "title": "4300_여비규정", "kind": "규정", "path": REG, "units": 81, "articles": 69},
         {"id": "d:del", "title": "2300_위임전결규정", "kind": "규정", "path": DEL, "units": 40, "articles": 12},
         {"id": "d:delt", "title": "위임전결규정", "kind": "용어집", "path": "30_용어집/x/위임전결규정.md",
          "units": 1, "articles": 0},
         {"id": "d:old", "title": "국외출장 운영 가이드_2", "kind": "규정", "path": OLD, "units": 3, "articles": 0}]
_TOC = {"d:reg": [
    {"id": "d:reg#0", "label": None, "heading": "", "first": "> [!warning] 자동 변환", "chars": 60},
    {"id": "d:reg#1", "label": None, "heading": "여비규정", "first": "제정 1997. 9. 8.", "chars": 50},
    {"id": "d:reg#2", "label": "제1조", "heading": "제1장 총칙", "first": "제1조(목적) 이 규정은 …", "chars": 80},
    {"id": "d:reg#17", "label": "제16조", "heading": "제3장 일비･숙박비 및 식비",
     "first": "제16조(일비･숙박비･식비의 지급) ① …", "chars": 900},
    {"id": "d:reg#39", "label": "제38조", "heading": "제6장 보칙", "first": "제38조(규정 해석 등) …", "chars": 60},
    {"id": "d:reg#40", "label": "제1조", "heading": "제6장 보칙", "first": "제1조(시행일) 이 규정은 1997년 …", "chars": 55},
    {"id": "d:reg#41", "label": "제1조", "heading": "제6장 보칙", "first": "제1조(시행일) 이 규정은 2025년 …", "chars": 90},
    {"id": "d:reg#42", "label": "제2조", "heading": "제6장 보칙", "first": "제2조(경과조치) …", "chars": 60},
    {"id": "d:reg#71", "label": None, "heading": "여비 지급 구분표 (제3조 관련)", "first": "| 구분 | 해당 임직원 |", "chars": 500},
    {"id": "d:reg#74", "label": None, "heading": "항공마일리지 관리 및 활용기준", "first": "| 구 분 | 기 준 |", "chars": 900},
    {"id": "d:reg#75", "label": None, "heading": "항공마일리지 관리 및 활용기준", "first": "「여비규정」 제13조에 따라 …", "chars": 400},
    {"id": "d:reg#76", "label": None, "heading": "국외 여비 지급표 (제16조제1항 관련)", "first": "(단위: 미 달러화($))", "chars": 2400},
    {"id": "d:reg#77", "label": None, "heading": "국외 여비 지급표 (제16조제1항 관련)", "first": "5. 초청자 부담 …", "chars": 300},
], "d:del": [   # 위임전결규정: 부칙 제2조 단락 안에서 '(별표)'가 시작되고, 표 단락들이 label '제2조'를 이어받는다
    {"id": "d:del#8", "label": "제8조", "heading": "", "first": "제8조(효력) …", "chars": 60},
    {"id": "d:del#34", "label": "제1조", "heading": "", "first": "제1조(시행일) 이 규정은 2026년 4월 6일부터 …", "chars": 40},
    {"id": "d:del#35", "label": "제2조", "heading": "", "first": "제2조(경과조치) …", "chars": 3600},
    {"id": "d:del#36", "label": "제2조", "heading": "", "first": "<tr><td></td><td>- 초청방침 결정</td>", "chars": 3600},
    {"id": "d:del#45", "label": "제2조", "heading": "", "first": "<tr><td></td><td>5) 정보보안운영관리</td>", "chars": 1700},
    {"id": "d:del#46", "label": "제1조", "heading": "", "first": "제1조(시행일) 이 규정은 2026년 8월 3일부터 …", "chars": 40},
]}
_STRUCT_TEXT = {
    "d:reg#0": "> [!warning] 자동 변환 — 의역 금지. 표/별표 깨짐과 오타만 검수",
    "d:reg#1": "제정 1997. 9. 8.",
    "d:reg#2": "제1조(목적) 이 규정은 여비에 관한 사항을 규정한다.",
    "d:reg#17": "제16조(일비･숙박비･식비의 지급) ① 국내 여행자의 일비는 별표 2에 따라 지급한다.",
    "d:reg#39": "제38조(규정 해석 등) ① 해석상 차이는 공무원 여비규정을 따른다.\n\n부 칙 <1997. 9. 8.>",
    "d:reg#40": "제1조(시행일) 이 규정은 1997년 9월 8일부터 시행한다.\n\n**부    칙 <2025.  3. 24.>**",
    "d:reg#41": "제1조(시행일) 이 규정은 2025년 3월 24일부터 시행한다.",
    "d:reg#42": "제2조(경과조치) 종전의 규정에 따른다.\n[별표 1] <개정 2014. 7. 14., 2025. 3. 24.>",
    "d:reg#71": "| 구분 | 해당 임직원 |\n| --- | --- |\n| 제1호 | 원장 |\n[별표 4] <개정 2015. 7. 6.>",
    "d:reg#74": "| 구 분 | 기 준 |\n| 관리범위 | 업무여행 마일리지 |\n[별지 제1호서식]\n| 공무항공 마일리지 | |",
    "d:reg#75": "「여비규정」 제13조에 따라 항공운임 지급을 신청합니다.\n[별표 5] <개정 2015. 7. 6., 2021. 12. 13.>",
    "d:reg#76": "(단위: 미 달러화($))\n| 구분 | 일비 | 숙박비 |\n| 1호 | 60 | 실비 |",
    "d:reg#77": "5. 초청자 부담으로 해외출장시의 출장비 지급범위",
    "d:del#8": "제8조(효력) 이 규정에 의하여 전결된 문서는 원장이 결재한 문서와 같다.\n\n**부    칙 <2026.  4. 6.>**",
    "d:del#34": "제1조(시행일) 이 규정은 2026년 4월 6일부터 시행한다.",
    "d:del#35": ("제2조(경과조치) 이 규정 시행 전에 처리된 사항에 대하여는 이 규정에 의한 것으로 본다.\n"
                 "(별표) <개정 ’98.12.30, ’99.12.30, ’01.6.8, ’02.1.7, ’02.3.20, ’02.11.15, ’03.12.10, ’04.9.24, "
                 "’05.9.30, ’05.12.12, ’06.12.28, ’07.7.9, ’08.12.16, ’09.12.21, ’12.8.27, ’14.4.7, ’15.8.3, ’16.10.31, "
                 "’18.2.1, ’19.2.11, ’21.9.6, ’24.12.30, ’25.7.28, ’26.4.6>\n**위임전결사항**\n"
                 "<tr><td>1.물품구매</td><td>가.123만원 이하</td><td>○</td></tr>"),
    "d:del#36": "<tr><td></td><td>- 초청방침 결정</td><td></td><td>○</td></tr>",
    "d:del#45": "<tr><td></td><td>5) 정보보안운영관리</td><td>○</td></tr>\n부    칙<2026. 7. 27.>",
    "d:del#46": "제1조(시행일) 이 규정은 2026년 8월 3일부터 시행한다.",
}


def _struct_client(**kw):
    TEXT.update(_STRUCT_TEXT)
    return FakeClient(docs=_DOCS, toc=_TOC, **kw)


def test_marker_lines():
    assert kp.marker("부 칙 <1997. 9. 8.>") == ("buchik", "부칙 <1997. 9. 8.>")
    assert kp.marker("**부    칙 <2025.  7. 28.>**") == ("buchik", "부칙 <2025. 7. 28.>")
    assert kp.marker("부    칙<2026. 7. 27.>") == ("buchik", "부칙 <2026. 7. 27.>")
    assert kp.marker("**부      칙**") == ("buchik", "부칙")
    assert kp.marker("[별표 1] <개정 2014. 7. 14.>") == ("annex", "별표 1")
    assert kp.marker("[별표7]") == ("annex", "별표 7")
    assert kp.marker("(별표) <개정 " + "’98.12.30, " * 40 + ">") == ("annex", "별표"), "개정 이력이 긴 표지 줄"
    assert kp.marker("[별지 제1호서식]") == ("form", "별지 제1호")
    assert kp.marker("[별지 제3호 서식] <개정 2020. 1. 1.>") == ("form", "별지 제3호")
    for body in ("제3조(전결의 책임) 별표의 위임전결된 사항에 대하여는", "별표 1의 여비 지급 구분표에 따라 지급한다.",
                 "(별표 1 참조)", "> [!warning] 자동 변환 — 표/별표 깨짐", "부칙 제1조에 따라"):
        assert kp.marker(body) is None, body


def test_structure_labels_buchik_annex_form_by_marker_lines():
    _isolate()
    fc = _struct_client()

    def jo_of_unit(doc_id, uid, snippet=""):
        st = kp.structure(doc_id)
        u = next(x for x in st["units"] if x["id"] == uid)
        return kp.struct_jo(st, u, "x", snippet)

    def run():
        assert jo_of_unit("d:reg", "d:reg#17") is None, "본문 조문은 단락 label 그대로"
        assert jo_of_unit("d:reg", "d:reg#39", "제38조(규정 해석 등)") is None, "본문 끝 조문(뒤에 부칙 표지가 붙어 와도)"
        assert jo_of_unit("d:reg", "d:reg#40") == ("buchik", "부칙 <1997. 9. 8.>"), "부칙 제1조가 본문 제1조로 둔갑하지 않는다"
        assert jo_of_unit("d:reg", "d:reg#41") == ("buchik", "부칙 <2025. 3. 24.>")
        assert jo_of_unit("d:reg", "d:reg#42") == ("buchik", "부칙 <2025. 3. 24.>"), "같은 부칙의 제2조"
        assert jo_of_unit("d:reg", "d:reg#71", "| 제1호 | 원장 |") == ("annex", "별표 1"), "앞 단락 끝의 [별표 1] 표지"
        assert jo_of_unit("d:reg", "d:reg#74", "관리범위 | 업무여행 마일리지") == ("annex", "별표 4")
        assert jo_of_unit("d:reg", "d:reg#74", "| 공무항공 마일리지 |") == ("form", "별지 제1호"), "단락 중간 표지 — snippet 위치로"
        assert jo_of_unit("d:reg", "d:reg#77") == ("annex", "별표 5"), "표가 여러 단락으로 이어져도 같은 별표"
        assert jo_of_unit("d:del", "d:del#34") == ("buchik", "부칙 <2026. 4. 6.>")
        assert jo_of_unit("d:del", "d:del#35", "<tr><td>1.물품구매</td><td>가.123만원 이하") == ("annex", "별표"), \
            "전결 기준표 행이 '제2조'로 둔갑하지 않는다"
        assert jo_of_unit("d:del", "d:del#35", "제2조(경과조치) 이 규정 시행 전에") == ("buchik", "부칙 <2026. 4. 6.>")
        assert jo_of_unit("d:del", "d:del#36") == ("annex", "별표"), "label '제2조'를 이어받은 표 단락"
        assert jo_of_unit("d:del", "d:del#46") == ("buchik", "부칙 <2026. 7. 27.>")
    _with_client(fc, run)


def test_search_hit_labels_from_structure():
    _isolate()
    basis = [_u("d:del#36", "규정", "2300_위임전결규정", DEL, "제2조", "", snippet="…- 초청방침 결정…"),
             _u("d:reg#41", "규정", "4300_여비규정", REG, "제1조", "제6장 보칙", snippet="이 규정은 2025년 3월 24일부터"),
             _u("d:reg#17", "규정", "4300_여비규정", REG, "제16조", "제3장")]
    fc = _struct_client()
    fc.basis = basis
    r = _with_client(fc, lambda: kp.search("전결", 5))
    jos = {i: r["entries"][i][1]["조"] for i in r["order"]}
    assert jos == {"kure:d:del#36": "별표", "kure:d:reg#41": "부칙 <2025. 3. 24.>", "kure:d:reg#17": "제16조"}, jos
    s = rag_core._src(r["entries"]["kure:d:del#36"][0], r["entries"]["kure:d:del#36"][1], None)
    assert s["tag"] == "위임전결규정 별표" and r["entries"]["kure:d:del#36"][1]["별표"] == "Y"
    assert r["entries"]["kure:d:del#36"][0] == _STRUCT_TEXT["d:del#36"], "본문은 단락 전문 그대로"


def test_annex_form_and_buchik_reads_from_structure():
    _isolate()
    fc = _struct_client()
    r = _with_client(fc, lambda: kp.article("여비규정", "별표 5", 6500))
    assert r["text"].startswith("[별표 5] <개정 2015. 7. 6., 2021. 12. 13.>"), "표지 줄(개정 이력)부터 원문 그대로"
    assert "(단위: 미 달러화($))" in r["text"] and "초청자 부담" in r["text"] and "항공운임 지급을 신청" not in r["text"]
    assert r["meta"]["조"] == "별표 5" and r["meta"]["별표"] == "Y"
    assert not any("article" in c for c in fc.calls), "별표는 번호 조회(/v1/article)가 안 돼 구조에서 읽는다"
    r = _with_client(fc, lambda: kp.article("여비규정", "별지 제1호", 6500))
    assert r["text"].startswith("[별지 제1호서식]") and "공무항공 마일리지" in r["text"] and "관리범위" not in r["text"]
    r = _with_client(fc, lambda: kp.article("여비규정", "별표 50", 6500))
    assert "error" in r, "별표 5를 별표 50으로 읽으면 안 된다"
    r = _with_client(fc, lambda: kp.article("여비규정", "부칙", 6500))
    assert r["meta"]["조"] == "부칙 <2025. 3. 24.>" and "2025년 3월 24일" in r["text"] and "1997년" not in r["text"], \
        "날짜 없는 '부칙'은 마지막 부칙"
    r = _with_client(fc, lambda: kp.article("여비규정", "부칙 <1997.9.8.>", 6500))
    assert r["text"].startswith("부 칙 <1997. 9. 8.>") and "1997년 9월 8일" in r["text"]
    r = _with_client(fc, lambda: kp.article("위임전결규정", "별표 1", 6500))
    assert r["text"].startswith("(별표) <개정") and "123만원 이하" in r["text"] and "초청방침 결정" in r["text"], \
        "번호 없는 별표 하나뿐이면 '별표 1'로 물어도 그 별표"
    assert "2026년 8월 3일" not in r["text"], "별표 뒤 부칙은 섞지 않는다"


def test_toc_lines_titles_buchik_and_annex():
    _isolate()
    r = _with_client(_struct_client(), lambda: kp.toc("여비규정"))
    lines = r["text"].splitlines()
    assert lines[0].startswith("[여비규정 목차]")
    assert "- 제1조(목적)" in lines and "- 제16조(일비･숙박비･식비의 지급)" in lines, lines
    assert "- 부칙 <1997. 9. 8.>" in lines and "- 부칙 <2025. 3. 24.>" in lines, "부칙은 날짜로(본문 제1조와 구분)"
    assert lines.count("- 제1조(목적)") == 1 and not any("제1조(시행일)" in x for x in lines)
    assert "- 별표 1 여비 지급 구분표 (제3조 관련)" in lines and "- 별표 5" in "\n".join(lines) and "- 별지 제1호" in lines, lines
    assert not any("자동 변환" in x for x in lines), "머리 경고 상자는 목차가 아니다"


def test_article_reads_by_new_id_and_normalized_ref():
    _isolate()
    fc = FakeClient(docs=_DOCS, toc=_TOC, article={("d:reg", "제16조"): [
        {"id": "d:reg#17", "label": "제16조", "heading": "제3장", "text": "제16조(일비･숙박비･식비의 지급) ① 전문"}]})
    r = _with_client(fc, lambda: kp.article("여비 규정", "16조", 6500))
    assert r.get("name") == "여비규정" and r["text"].startswith("제16조(일비"), r
    assert {"article": ("d:reg", "제16조")} in fc.calls, "새 doc id(d:…)와 정규화한 ref로 부른다"
    assert r["meta"]["조"] == "제16조" and r["meta"]["kure_doc_id"] == "d:reg"


def test_article_missing_and_unknown_doc_messages():
    _isolate()
    fc = FakeClient(docs=_DOCS, toc=_TOC)
    r = _with_client(fc, lambda: kp.article("여비규정", "제99조", 6500))
    assert "찾지 못했습니다" in r["error"] and "list_articles" in r["error"]
    r = _with_client(fc, lambda: kp.article("없는규정이름", "제1조", 6500))
    assert r["error"].startswith("규정명 '없는규정이름'")
    r = _with_client(fc, lambda: kp.article("국외출장 운영 가이드_2", "제1조", 6500))
    assert "error" in r, "exclude.json 문서는 열람 대상에서도 빠진다"


def test_article_prefers_regulation_over_same_named_term():
    _isolate()
    fc = FakeClient(docs=_DOCS, toc=_TOC, article={("d:del", "제7조"): [
        {"id": "d:del#9", "label": "제7조", "heading": "", "text": "제7조(전결) …"}]})
    r = _with_client(fc, lambda: kp.article("위임전결규정", "제7조", 6500))
    assert r.get("name") == "위임전결규정" and r["meta"]["type"] == "regulation", r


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


def _with_retrieve(provider, client, col, env=None, rerank=False, state=None):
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
    rag_core.HYBRID, rag_core.RERANK = False, rerank
    rag_core._state.clear()
    rag_core._state.update(state or {})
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


def test_retrieve_kurev2_full_text_and_uplaw_layer():
    _isolate()
    basis, ref = _bodies()
    ctx, srcs = _with_retrieve("kurev2", FakeClient(basis, ref), FakeCol(), {"RAG_UPLAW_LAYER": "1"})
    blocks = ctx.split("\n\n---\n\n")
    heads = [b.split("\n", 1)[0] for b in blocks]
    assert heads[0].startswith("[위임전결규정 별표") and blocks[0].endswith("전문"), blocks[0]
    assert any(h.startswith("[여비규정 제16조") for h in heads), heads
    up = [h for h in heads if "상위 법령 — 사내 규정 아님" in h]
    assert len(up) == 1 and "출처: 국가 법령" in up[0], up
    assert heads.index(up[0]) >= 5, "상위법령은 사내 근거 뒤에만"
    main = [s for s in srcs if not s.get("uplaw")]
    assert all(s.get("provider") == "kurev2" for s in main)
    assert all("kure_warnings" in s and "kure_doc_type" in s for s in main)
    assert not any(s.get("provider_fallback") for s in srcs)
    assert "발췌" not in ctx, "LLM 컨텍스트에 발췌(snippet)가 들어가면 안 된다"


def test_retrieve_default_legacy_never_calls_data05():
    class Boom(FakeClient):
        def search(self, *a, **k):
            raise AssertionError("legacy 기본값에서 data05를 부르면 안 된다")
    ctx, srcs = _with_retrieve("legacy", Boom(), FakeCol(allow_query=True))
    assert srcs and srcs[0]["규정명"] == "여비규정" and "provider" not in srcs[0]


class FakeRerank:
    """질의와 무관하게 '시스템' 블록을 가장 높게 — 순서가 바뀌는지만 본다."""
    def __init__(self):
        self.calls = 0

    def predict(self, pairs):
        self.calls += 1
        return [5.0 if "복무관리" in d else 0.0 for _, d in pairs]


def test_local_rerank_is_opt_in_for_kurev2():
    basis, ref = _bodies()
    rr = FakeRerank()
    old = kp.RERANK
    try:
        kp.RERANK = False
        _, srcs = _with_retrieve("kurev2", FakeClient(basis, ref), FakeCol(), rerank=True, state={"rerank": rr})
        assert rr.calls == 0 and srcs[0]["규정명"] == "위임전결규정", "기본은 data05 순서 그대로(리랭커 미사용)"
        kp.RERANK = True
        _, srcs = _with_retrieve("kurev2", FakeClient(basis, ref), FakeCol(), rerank=True, state={"rerank": rr})
        assert rr.calls == 1 and any(s["규정명"] == "ERP 시스템 · 복무관리" for s in srcs[:5]), srcs
        _, srcs = _with_retrieve("kurev2", FakeClient(basis, ref), FakeCol(), rerank=False, state={"rerank": rr})
        assert rr.calls == 1, "RAG_RERANK이 꺼져 있으면 KURE_RERANK만으로는 켜지지 않는다"
    finally:
        kp.RERANK = old


def test_unnumbered_regulation_shown_as_internal_standard():
    _isolate()
    e = kp.to_entry(_u("d:g#1", "규정", "국외출장 운영 가이드", GUI, None, "□ 준비"), "출장 준비 안내")
    assert e[2]["type"] == "regulation" and e[2]["kure_doc_type"] == kp.INTERNAL, "근거로 쓰되 유형만 표시"
    assert kp.label_extra(e[2]) == " (내부기준 — 규정번호 없음)"
    e = kp.to_entry(_u("d:r#1", "규정", "4300_여비규정", REG, "제16조", "제3장"), "제16조(국내여비) 일비는")
    assert e[2]["kure_doc_type"] == "규정" and kp.label_extra(e[2]) == ""
    assert kp.shown_type("용어집", "여입") == "용어집"


def test_passage_window_verbatim_and_tables_untouched():
    _isolate()
    long_guide = "\n".join(f"{i:02d}. 출장 안내 문단 " + "가" * 60 for i in range(60))
    w = kp.passage_window(long_guide, long_guide.index("40. "), 1200)
    assert w.startswith("…(앞 생략)\n") and w.endswith("…(이하 생략 — 전문은 조문 열람)") and len(w) < 1300
    assert "40. 출장 안내" in w and kp._plain(w) in long_guide, "창은 원문 그대로의 연속 구간"
    assert kp.passage_window("짧은 조문", 0, 1200) == "짧은 조문"
    old = kp.PASSAGE_MAX
    try:
        kp.PASSAGE_MAX = 1200
        e = kp.to_entry(_u("d:g#1", "업무가이드", "국외출장 운영 가이드", GUI, None, "□ 준비", snippet="…40. 출장 안내 문단…"),
                        long_guide)
        assert "40. 출장 안내" in e[1] and len(e[1]) < 1300
        TEXT.update(_STRUCT_TEXT)
        table = "(단위: 미 달러화($))\n" + "\n".join(f"| {i}호 | {i * 10} | 실비 |" for i in range(200))
        TEXT["d:reg#76"] = table
        st = _with_client(FakeClient(docs=_DOCS, toc=_TOC), lambda: kp.structure("d:reg"))
        e = kp.to_entry(_u("d:reg#76", "규정", "4300_여비규정", REG, None, "국외 여비 지급표 (제16조제1항 관련)",
                           snippet="| 150호 | 1500 |"), table, st=st)
        assert e[2]["조"] == "별표 5" and e[1] == table, "별표 표는 자르지 않는다(머리글 없는 행 → 수치 오독 위험)"
    finally:
        kp.PASSAGE_MAX = old
        TEXT["d:reg#76"] = _STRUCT_TEXT["d:reg#76"]


def test_retrieve_kurev2_failure_falls_back_to_legacy():
    ctx, srcs = _with_retrieve("kurev2", FakeClient(exc=kure_client.KureError("HTTP 503 {}", status=503)),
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


# ── 클라이언트 안전장치·요청 모양 ──
def test_client_rejects_non_allowed_paths():
    """허용 목록 밖(옛 경로·지표·MCP·기록물의 다른 경로·메서드 불일치)은 요청 전에 막힌다.
    2026-12-14: 통합 지식(카드·대표 페이지·플레이북 GET)은 사용자 결정으로 허용 — 메서드가 다르면 여전히 막힌다."""
    c = kure_client.KureClient(key_file="/nonexistent", ca_file="/nonexistent")
    for m, p in (("GET", "/v1/records/search"), ("POST", "/v1/records/doc"), ("GET", "/v1/records/xxx"),
                 ("GET", "/v1/metrics"), ("GET", "/v1/version"), ("POST", "/v1/regs/search"),
                 ("GET", "/v1/health"), ("POST", "/v1/card"), ("POST", "/v1/page"), ("POST", "/v1/playbook"),
                 ("GET", "/v1/cards"), ("GET", "/v1/card/x"),
                 ("POST", "/mcp"), ("GET", "/mcp"), ("GET", "/v1/search"), ("GET", "/v1/../metrics")):
        try:
            c._request(m, p)
        except kure_client.KureError as e:
            assert "허용되지 않은 경로" in str(e)
        else:
            raise AssertionError(f"{m} {p} 호출이 막히지 않음")


def _mock(handler):
    c = kure_client.KureClient(base="https://kure.invalid")
    c._key = "TEST-KEY"
    c._client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(handler), trust_env=False)
    return c


def test_client_request_shapes():
    seen = []

    def h(req):
        seen.append((req.method, req.url.path, dict(req.url.params), req.content.decode() if req.content else "",
                     req.headers.get("x-api-key")))
        if req.url.path == "/v1/article":
            return httpx.Response(409, json={"error": "문서가 여럿입니다", "candidates": [{"id": "d:1"}]})
        if req.url.path == "/v1/unit":
            return httpx.Response(404, json={"error": "그런 단락이 없습니다"})
        return httpx.Response(200, json={"units": [], "docs": [], "ok": True})
    c = _mock(h)
    c.search("여비 정산 기한", limit=50, doc_kinds=["규정", "상위법령", "아무거나"])
    import json as _json
    body = _json.loads(seen[-1][3])
    assert seen[-1][:2] == ("POST", "/v1/search") and body == {
        "q": "여비 정산 기한", "kind": "docs", "limit": 20, "doc_kinds": ["규정", "상위법령"]}, body
    c.search("x")
    assert "doc_kinds" not in _json.loads(seen[-1][3]), "없으면 전체"
    assert c.article("여비규정", "제9조") == (409, {"error": "문서가 여럿입니다", "candidates": [{"id": "d:1"}]})
    assert seen[-1][2] == {"doc": "여비규정", "ref": "제9조"}
    assert c.unit("d:x#1")[0] == 404
    c.toc("d:abc")
    assert seen[-1][:3] == ("GET", "/v1/toc", {"doc": "d:abc"})
    c.docs(q="여비", kind="규정")
    assert seen[-1][2] == {"q": "여비", "kind": "규정"}
    c.health()
    assert seen[-1][1] == "/healthz" and seen[-1][4] is None, "살아 있나는 키 없이"
    assert all(s[4] == "TEST-KEY" for s in seen[:-1]), "조회는 키 헤더로"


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


def test_no_tls_disable_and_only_allowed_paths_in_source():
    src = (HERE / "kure_client.py").read_text(encoding="utf-8") + (HERE / "kure_provider.py").read_text(encoding="utf-8")
    src += (HERE / "kure_records.py").read_text(encoding="utf-8")
    for bad in ("verify=False", "CERT_NONE", "check_hostname = False", "check_hostname=False"):
        assert bad not in src, bad
    import re as _re
    nodoc = _re.sub(r'"""[\s\S]*?"""', "", src)                       # 독스트링 제외(설명 문장)
    code = [ln.split("  #", 1)[0] for ln in nodoc.splitlines() if not ln.lstrip().startswith("#")]
    paths = {m for ln in code for m in _re.findall(r"/v1/records/[A-Za-z_]*", ln)}
    assert paths <= {"/v1/records/search", "/v1/records/doc", "/v1/records/"}, paths   # 두 경로(+접두 판정)만
    assert not any("/v1/metrics" in ln or "/v1/regs" in ln for ln in code), "지표·옛 경로 호출 코드가 있으면 안 된다"
    assert not any(_re.search(r"/mcp", ln) for ln in code), "MCP 엔드포인트는 쓰지 않는다(같은 지식을 REST JSON으로)"
    kb = {m for ln in code for m in _re.findall(r"/v1/(?:card|page|playbook)[A-Za-z_/]*", ln)}
    assert kb <= {"/v1/card", "/v1/page", "/v1/playbook"}, kb   # 통합 지식은 정확히 이 셋(2026-12-14)
    assert not any("v1_chunk_ids" in ln for ln in code if "⛔" not in ln), "v1_chunk_ids 사용 금지"
    assert '"kind": "docs"' in src, "검색은 문서 단락만(카드·규칙 후보 미수신)"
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
    assert kp.ref_of("별표 2") == "별표 2" and kp.ref_of("[별표2]") == "별표 2"
    assert kp.ref_of("별지 제3호서식") == "별지 제3호"
    assert kp.ref_of("16조") == "제16조"
    assert kp.ref_of("17의5") == "17의5"
    assert kp.ref_of("제16조제5항") == "제16조제5항", "항까지는 서버가 조로 받는다"



def test_kb_paths_allowed_and_ids_checked_before_request():
    """통합 지식 GET 세 경로는 허용, 카드·페이지 id 형식이 틀리면 요청 없이 400(2026-12-14, docs/75 §17)."""
    for p in ("/v1/card", "/v1/page", "/v1/playbook"):
        assert kure_client.path_allowed("GET", p), p
    assert kure_client._lane("/v1/card") == "kb" and kure_client._lane("/v1/search") == "regs"
    calls = []
    c = _mock(lambda req: calls.append(req) or httpx.Response(200, json={}))
    assert c.card("c12; DROP")[0] == 400 and c.page("../x")[0] == 400 and c.playbook("  ")[0] == 400
    assert calls == [], "형식이 틀린 id는 서버에 보내지 않는다"
    c.card("c773"); c.page("p4"); c.playbook("국내출장 정산")
    assert [(r.method, r.url.path, dict(r.url.params)) for r in calls] == [
        ("GET", "/v1/card", {"id": "c773"}), ("GET", "/v1/page", {"id": "p4"}), ("GET", "/v1/playbook", {"task": "국내출장 정산"})]
    calls.clear()
    c.kb_search("법인카드 회식", limit=3)
    import json as _json
    assert calls[0].url.path == "/v1/search" and _json.loads(calls[0].content)["kind"] == "all"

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
