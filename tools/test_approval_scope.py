#!/usr/bin/env python3
"""test_approval_scope.py — 전결 업무 특정·금액 판정 오탐·거부 판정 구분 회귀(LLM 0회).

계기(2026-10-23 운영 로그인 검증 재현): '위임전결규정의 계약 변경 승인 항목에서 500만원인 경우 …
업무명·금액구간·전결권자를 함께 인용'에 금액 판정이 '업무명'→'업무', '500만원인'→'원인' 우연 일치로
**업무추진비집행(55만원 초과 → 부원장)**을 단정했고, 근거 패널에도 그 판정만 남았다. 별표에는
'계약 변경 승인'이라는 업무 행이 없다 → 업무를 특정 못 하면 후보를 보이고 되물어야 한다.
지키는 것:
  · 금액 판정은 업무 이름(leaf)이 질문에 있을 때만 — 금액만 맞는 다른 업무로 판정하지 않는다.
  · 권한자를 묻고 금액이 있는데 업무를 특정 못 하면 '전결 업무 확인' 블록(후보 행·되묻기 지시)을 근거 맨 앞에.
  · 형제 업무(구입/매각)·금액구간 없는 업무·업무 없는 질문을 구분한다.
  · 라우팅 근거(금액 판정·업무 확인)는 원문 근거와 따로 표시된다(에이전트 중복 제거가 합치지 않음).
  · 부분 항목 '확인되지 않습니다'는 거부가 아니다 — 결론부만 거부 판정(app_api 메시지 refused 필드).
  · 단일 질문과 다중턴(시행일 질문 → '별개 질문입니다' 전결 질문) 둘 다 같은 결과.
합성 approval.json(01n이 합성 볼트에서 만든 것) + 합성 금액 규칙만 쓴다(실제 규정 원문 없음).

실행: .venv/bin/python tools/test_approval_scope.py
"""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.pop("RAG_SEARCH_PROVIDER", None)

Q2 = ("별개 질문입니다. 위임전결규정의 계약 변경 승인 항목에서 500만원인 경우 어떤 전결권자에 해당하나요? "
      "해당 표의 업무명·금액구간·전결권자를 함께 인용하고, 현행 확인이 필요한지도 밝혀 주세요.")
Q2_REWRITTEN = "위임전결규정의 계약 변경 승인 항목에서 500만원인 경우 어떤 전결권자에 해당하나요?"   # 다중턴 재작성 실측형


def _tr(*cells):
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


HDR1 = ('<tr><th rowspan="2">구 분</th><th rowspan="2">직무내용</th><th colspan="4">전결권자</th>'
        '<th rowspan="2">원장</th></tr>')
HDR2 = "<tr><td>과제<br>책임자(담당)</td><td>실･팀장</td><td>부서장/센터장</td><td>부원장<br>(연/경)</td></tr>"
ROWS = [
    _tr("3.예산집행", "가.원인행위", "", "", "", "", ""),
    _tr("", "3) 물품구입 및 매각(도서포함)", "", "", "", "", ""),
    _tr("", "- 구입", "", "", "", "", ""),
    _tr("", "･ 222만원 이하", "", "○", "", "", ""),
    _tr("", "･ 222만원 초과", "", "", "○", "", ""),
    _tr("", "- 매각", "", "", "", "", ""),
    _tr("", "･ 222만원 이하", "", "○", "", "", ""),
    _tr("", "･ 222만원 초과", "", "", "○", "", ""),
    _tr("", "4) 업무추진비집행(현금 및 법인카드)", "", "", "", "", ""),
    _tr("", "- 55만원 이하", "", "○", "", "", ""),
    _tr("", "- 55만원 초과", "", "", "", "○:경", ""),
    _tr("1) 연구과제추진계획수립및변경", "다.위탁연구용역", "", "", "", "", ""),
    _tr("", "3) 위탁연구사업 변경 승인", "", "", "○", "", ""),
    _tr("18.수탁연구용역", "가.계약체결", "", "", "○", "", ""),
    _tr("19.위탁연구용역", "바.계약체결", "", "", "○", "", ""),
]


def _setup():
    tmp = Path(tempfile.mkdtemp())
    v = tmp / "vault" / "20_규정원문" / "2000_감사·규정"
    v.mkdir(parents=True)
    (v / "2300_위임전결규정.md").write_text(
        "---\ntype: regulation\n규정명: 위임전결규정\n---\n제1조(목적) 합성.\n\n(별표)\n<table>\n"
        + "\n".join([HDR1, HDR2, *ROWS]) + "\n</table>\n", encoding="utf-8")
    idx = tmp / "index"
    idx.mkdir()
    spec = importlib.util.spec_from_file_location("n01_scope", HERE / "01n_approval.py")
    n01 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(n01)
    data = n01.parse(str(tmp / "vault"))
    (idx / "approval.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # 합성 금액 규칙(01r2 산출 형태) — 금액구간 있는 업무만
    amount = {"rules": {
        "3.예산집행 > 가.원인행위 > 3) 물품구입 및 매각(도서포함) > 구입":
            {"업무경로": "가.원인행위 > 3) 물품구입 및 매각(도서포함) > 구입", "구간": [
                {"min": 0, "max": 2220000, "표기": "222만원 이하", "전결권자": "실･팀장", "근거": {"원문행": "r1"}},
                {"min": 2220001, "max": None, "표기": "222만원 초과", "전결권자": "부서장/센터장", "근거": {"원문행": "r2"}}]},
        "3.예산집행 > 가.원인행위 > 4) 업무추진비집행(현금 및 법인카드)":
            {"업무경로": "가.원인행위 > 4) 업무추진비집행(현금 및 법인카드)", "구간": [
                {"min": 0, "max": 550000, "표기": "55만원 이하", "전결권자": "실･팀장", "근거": {"원문행": "r3"}},
                {"min": 550001, "max": None, "표기": "55만원 초과", "전결권자": "부원장", "협의": "경",
                 "근거": {"원문행": "r4"}}]}}}
    (idx / "amount_rules.json").write_text(json.dumps(amount, ensure_ascii=False), encoding="utf-8")
    os.environ["VAULT_DIR"] = str(tmp / "vault")
    os.environ["RAG_INDEX_DIR"] = str(idx)
    import amount_judge
    import reg_aids
    amount_judge.IDX = idx
    amount_judge._cache.clear()
    reg_aids.reset()
    return amount_judge, reg_aids


def _task(aj, q):
    sc = aj.find_tasks_scored(q)
    return aj.resolve_tie(sc, q) if sc else None


def test_amount_route_ignores_incidental_tokens():
    aj, _ = _setup()
    assert _task(aj, Q2) is None, "업무명·'500만원인'의 우연 일치로 업무추진비를 판정하면 안 된다"
    assert _task(aj, Q2_REWRITTEN) is None
    assert _task(aj, "위탁연구사업 변경 승인 500만원 전결권자는?") is None, "다른 업무 행으로 금액 판정 금지"


def test_amount_route_keeps_real_tasks():
    aj, _ = _setup()
    assert _task(aj, "물품을 500만원어치 구입하면 전결권자는?").endswith("> 구입")
    assert "업무추진비" in _task(aj, "법인카드로 업무추진비 60만원 결제 전결권자는?")
    assert aj.parse_amount("결재선 확인, 만원 단위로") is None, "',' 단독 매칭으로 오류·오탐 금지"


def test_scope_unmatched_lists_candidates_and_asks():
    _, ra = _setup()
    sc = ra.approval_scope(Q2)
    assert sc["status"] == "unmatched" and sc["terms"] == ["계약", "변경", "승인"], sc
    blk = ra.approval_scope_block(sc, 5000000)
    assert blk.startswith("[전결 업무 확인 필요") and "되묻는 확인 질문" in blk
    assert "위탁연구사업 변경 승인 · 금액구간 없음 → 부서장/센터장" in blk
    assert "금액만 맞춰" in blk and "업무추진비" not in blk, "금액만 맞는 다른 업무 행을 후보로 내밀지 않는다"
    assert ra.approval_scope(Q2_REWRITTEN)["status"] == "unmatched", "다중턴 재작성 질문도 같은 판정"


def test_scope_specific_sibling_and_no_band():
    _, ra = _setup()
    assert ra.approval_scope("물품을 500만원어치 구입하면 전결권자는?")["status"] == "specific", "형제(매각) 때문에 모호 처리 금지"
    sc = ra.approval_scope("위탁연구사업 변경 승인은 500만원 규모인데 전결권자는?")
    assert sc["status"] == "specific"
    assert "금액구간 구분이 없다" in ra.approval_scope_block(sc, 5000000)


def test_scope_no_task_amount_only():
    _, ra = _setup()
    sc = ra.approval_scope("500만원이면 전결권자는 누구인가요?")
    assert sc["status"] == "none"
    blk = ra.approval_scope_block(sc, 5000000)
    assert "업무가 없어" in blk and "되묻는" in blk


def test_auth_trigger_narrow():
    _, ra = _setup()
    assert ra.AUTH_Q_RE.search(Q2) and ra.AUTH_Q_RE.search("74만원짜리 구입은 누구 전결로 처리하나요?")
    assert not ra.AUTH_Q_RE.search("전결·기안 문서를 올려야 하는데 메뉴 경로가 어디인가요?"), "페르소나 '전결'은 제외"


# ── retrieve 배선(가짜 색인) ──
class FakeCol:
    def get(self, **_k):
        return {"ids": [], "metadatas": [], "documents": []}

    def query(self, **_k):
        return {"ids": [["m1"]], "documents": [["위임전결 별표 일부"]],
                "metadatas": [[{"규정명": "위임전결규정", "조": "별표", "type": "regulation",
                                "path": "20_규정원문/2000_감사·규정/2300_위임전결규정.md"}]], "distances": [[0.1]]}


class FakeEmbed:
    def encode(self, xs, normalize_embeddings=True):
        import numpy as np
        return np.array([[0.0, 1.0]])


def _retrieve(q):
    import rag_core
    old = (rag_core.backend, rag_core.SEARCH_PROVIDER, rag_core.HYBRID, rag_core.RERANK, rag_core.INDEX_DIR)
    rag_core.backend = lambda: (FakeEmbed(), FakeCol(), None)
    rag_core.SEARCH_PROVIDER, rag_core.HYBRID, rag_core.RERANK = "legacy", False, False
    rag_core.INDEX_DIR = os.environ["RAG_INDEX_DIR"]
    rag_core._state.clear()
    saved = {k: os.environ.get(k) for k in ("RAG_UPLAW_LAYER", "RAG_PROCEDURE_PACK", "RAG_GRAPH_EXPAND_REGS",
                                            "RAG_GRAPH_EXPAND_ACTIONS")}
    for k in saved:
        os.environ[k] = "0"
    try:
        return rag_core.retrieve(q)
    finally:
        (rag_core.backend, rag_core.SEARCH_PROVIDER, rag_core.HYBRID, rag_core.RERANK, rag_core.INDEX_DIR) = old
        rag_core._state.clear()
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_retrieve_single_and_multiturn_query_clarify_first():
    _setup()
    for q in (Q2, Q2_REWRITTEN):
        ctx, srcs = _retrieve(q)
        assert srcs[0].get("approval_scope") == "unmatched", [s.get("tag") for s in srcs]
        assert ctx.startswith("[전결 업무 확인 필요"), ctx[:80]
        assert not any(s.get("amount_route") for s in srcs), "금액 판정이 붙으면 안 된다"


def test_retrieve_real_task_uses_amount_route_not_clarify():
    _setup()
    ctx, srcs = _retrieve("물품을 500만원어치 구입하면 전결권자는 누구인가요?")
    assert srcs[0].get("amount_route") and not any(s.get("approval_scope") for s in srcs)


def test_clarify_note_backstop():
    _setup()
    import rag_core
    import refusal_detect as rd
    ctx, srcs = _retrieve(Q2)
    note = rag_core._clarify_note(srcs)
    assert note.startswith("ℹ️ **업무 확인 요청**") and "알려 주시면" in note
    assert "위탁연구사업 변경 승인 · 금액구간 없음 → 부서장/센터장" in note and "업무추진비" not in note
    assert "확인되지 않" not in note, "되묻기 노트가 거절 문구로 보이면 안 된다"
    ans = "**계약 변경 승인(500만원)의 전결권자는 규정에서 확인되지 않습니다.**\n\n최종 판단은 원문과 담당 부서 확인 바랍니다."
    full = ans + "\n\n" + rag_core.post_answer_notes(Q2, ans, ctx, srcs)
    assert "ℹ️ **업무 확인 요청**" in full and not rd.is_full_refusal(full), "되묻기 답은 전체 거절이 아니다"
    assert rd.is_refusal(ans), "정본 is_refusal(채점용)은 바꾸지 않는다"
    _, srcs2 = _retrieve("물품을 500만원어치 구입하면 전결권자는 누구인가요?")
    assert rag_core._clarify_note(srcs2) == "", "업무가 특정된 질문엔 되묻기 노트 없음"


def test_agent_dedup_keeps_route_and_table_separate():
    import agent_core
    route = {"규정명": "위임전결규정", "조": "별표", "approval_scope": "unmatched", "snippet": "확인 필요"}
    table = {"규정명": "위임전결규정", "조": "별표", "kure_warnings": ["NEED_MANUAL_CHECK"], "snippet": "원문 행"}
    out = agent_core._dedup([route, table, dict(table)])
    assert len(out) == 2 and out[0]["approval_scope"] and out[1]["snippet"] == "원문 행", out


def test_partial_unconfirmed_is_not_refusal():
    import refusal_detect as rd
    partial = ("**위탁연구사업 변경 승인은 부서장/센터장 전결입니다.**\n\n"
               "· 500만원 금액구간은 규정에서 확인되지 않습니다.\n\n최종 판단은 원문과 담당 부서 확인 바랍니다.")
    full = "**규정에서 확인되지 않습니다.**\n\n담당 부서에 확인해 주세요."
    ask = ("**'계약 변경 승인'은 별표에서 업무를 특정할 수 없어 확인이 필요합니다.** 어느 업무인지 알려 주세요.\n\n"
           "- 위탁연구사업 변경 승인 → 부서장/센터장")
    assert not rd.is_full_refusal(partial) and rd.is_full_refusal(full) and not rd.is_full_refusal(ask)
    mixed = "**계약 변경 승인** 업무의 500만원 전결권자는 **규정에서 확인되지 않습니다**.\n\n근거 설명"
    assert rd.is_full_refusal(mixed), "결론 줄이 거절이면 전체 거절"
    note_only = "**부서장 전결입니다.**\n\n⚠️ **수치 확인 필요**: 확인되지 않았습니다."
    assert not rd.is_full_refusal(note_only), "꼬리 시스템 노트는 판정에서 뗀다"
    src = (HERE / "app_api.py").read_text(encoding="utf-8")
    assert '"refused": bool(m.role == "assistant" and _is_full_refusal(' in src, "메시지에 서버 전체 거절 판정을 싣는다"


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
