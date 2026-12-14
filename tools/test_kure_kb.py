#!/usr/bin/env python3
"""test_kure_kb.py — 통합 지식(data05 정리 카드·대표 페이지·플레이북·원문 단락) 연결 시험(docs/75 §17).

네트워크·모델 없이: 형식(순수 함수)·1차 근거 거르기(가짜 클라이언트·가짜 리랭커)·수치 대조 제외·에이전트 도구 목록.
⛔ 시험 자료는 전부 가상의 이름·값이다(실제 규정 수치·기한을 넣지 않는다). 실행: python tools/test_kure_kb.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import agent_core  # noqa: E402
import kure_kb  # noqa: E402
import rag_core  # noqa: E402

CARD = {
    "id": "c901", "title": "가상 업무: 시험 기준", "summary": "가상 업무는 시험 기준에 따라 처리한다.",
    "flags": ["어긋남", "건별 확인", "관행"], "status": "후보", "stale": [],
    "statements": [{"text": "시험 금액은 상한 777원 이내로 처리한다.", "sources": ["규정 「9999_시험규정」 제1조", "기록물 관행 · 근거 문장 3건"],
                    "read": ["d:abc123#1"]}],
    "conflicts": [{"text": "규정은 777원인데 관행은 888원으로 처리한다.", "read": ["d:abc123#2"]}],
    "per_case": ["실제 집행액", {"what": "승인 여부"}],
}
PAGE = {"id": "p90", "title": "가상 업무 정산", "summary": "가상 업무 정산 요약.",
        "now": [{"text": "정산은 끝난 뒤 처리한다.", "sources": []}], "formulas": [{"text": "합계 = 단가 × 횟수"}],
        "per_case": [{"what": "단가"}]}
UNIT = {"id": "d:abc123#1", "name": "시험규정", "doc": "9999_시험규정", "doc_kind": "규정", "cite": "제1조",
        "text": "제1조(목적) 이 규정은 시험을 위한 것이다.", "prev": "d:abc123#0", "next": "d:abc123#2", "marks": []}


def test_card_block_marks_unverified_and_carries_checks():
    text, src = kure_kb.card_block(CARD)
    head = text.split("\n", 1)[0]
    assert head.startswith("[정리 카드 c901 · 담당자 확인 전") and "가상 업무: 시험 기준" in head, head
    assert "⚠ 근거끼리 어긋남: 규정은 777원인데" in text and "직접 확인할 것(ERP·전자결재): 실제 집행액 · 승인 여부" in text
    assert src["kind"] == "card" and src["trust"] == "후보" and src["akb_id"] == "c901" and src["tag"] == "정리 카드 c901"
    assert src["checks"] == ["실제 집행액", "승인 여부"] and src["conflict"].startswith("규정은 777원")
    assert src["tag"] in head, "러너는 머리줄에 tag가 들어 있어야 근거 목록에 싣는다"
    assert "[읽을 단락" not in text and "[읽을 단락: d:abc123#1]" in kure_kb.card_block(CARD, detail=True)[0]


def test_page_and_unit_blocks():
    text, src = kure_kb.page_block(PAGE, "플레이북")
    assert text.startswith("[일 처리 안내 p90 · 플레이북 · 담당자 확인 전] 가상 업무 정산")
    assert "· 지금 기준: 정산은 끝난 뒤 처리한다." in text and "· 계산식: 합계 = 단가 × 횟수" in text
    assert src["kind"] == "page" and src["checks"] == ["단가"] and src["tag"] in text.split("\n", 1)[0]
    text, src = kure_kb.unit_block(UNIT)
    assert text.startswith("[시험규정 제1조]\n제1조(목적)"), text
    assert src == {**src, "kind": "article", "trust": "원문", "slug": "9999_시험규정", "type": "regulation", "tag": "시험규정 제1조"}
    stale = dict(UNIT, marks=["숨김", "구판"])
    t2, s2 = kure_kb.unit_block(stale)
    assert s2["stale"] and "구판·숨김" in t2.split("\n", 1)[0] and s2["tag"] in t2.split("\n", 1)[0]


RULE_REC = {"id": "r901", "source": "기록물 관행", "topic": "가상 처리", "condition": "가상 조건", "action": "가상 처리를 한다",
            "support": "3", "doc": None, "date": None, "ref": "form:~가상"}
RULE_NOTICE = {"id": "r902", "source": "안내 공문", "topic": "가상 안내", "condition": "가상 조건", "action": "가상 조치",
               "doc": "가상 안내 공문", "date": "20200102"}


def test_search_text_lists_units_and_practice_blocks():
    d = {"cards": [CARD], "units": [dict(UNIT, snippet="이 규정은 시험을 위한 것이다.")],
         "rules": [RULE_REC, {"id": "r903", "source": "규정집", "condition": "가상 규정 조건", "action": "가상 규정 처리", "ref": "d:abc123#3"}]}
    text, srcs = kure_kb.search_text(d)
    assert "· d:abc123#1 「시험규정」 제1조 — 이 규정은" in text
    assert "[과거 처리 관행 r901 · 규정 아님 · 담당자 확인 전] 가상 처리\n· (기록물 관행 · 서식 「가상」 · 문서 3건에서) 가상 조건 → 가상 처리를 한다" in text
    assert "(규정집) 가상 규정 조건 → 가상 규정 처리 [읽을 단락: d:abc123#3]" in text
    assert [s["kind"] for s in srcs] == ["card", "practice"], "단락 목록·규정집 규칙은 읽기 전이라 근거 목록에 싣지 않는다"


def test_practice_form_name_in_block_and_relevance_text():
    r = dict(RULE_REC, ref="form:~09_가상묶음_가상관리")
    text, src = kure_kb.practice_block(r)
    assert "서식 「가상묶음 가상관리」" in text and src["practice_form"] == "가상묶음 가상관리"
    assert kure_kb._rule_text(dict(RULE_REC, ref="form:가상 출장 정산")).startswith("가상 출장 정산: ")
    assert kure_kb._form_name({"ref": "d:abc#1"}) == ""


def test_practice_block_notice_has_doc_and_date():
    text, src = kure_kb.practice_block(RULE_NOTICE)
    assert text.split("\n")[1] == "· (안내 공문 「가상 안내 공문」 2020.01.02) 가상 조건 → 가상 조치"
    assert src["kind"] == "practice" and src["trust"] == "관행" and src["tag"] in text.split("\n", 1)[0]
    assert src["practice_doc"] == "가상 안내 공문" and src["practice_date"] == "2020.01.02"
    ctx = rag_core._verification_context(text)
    assert ctx == "", "관행 블록 수치는 수치 대조의 원문이 아니다"


class _FakeClient:
    def __init__(self, cards, pages, fail=False):
        self.cards, self.pages, self.fail = cards, pages, fail

    def kb_search(self, q, limit=3):
        if self.fail:
            import kure_client
            raise kure_client.KureError("접속 실패(ConnectError)", kind="connect")
        return {"cards": self.cards, "units": [], "rules": getattr(self, "rules", [])}

    def playbook(self, task):
        return 200, {"pages": self.pages, "checks": []}


def _with(client, scores, fn):
    old_c, old_r, old_en = kure_kb.kure_client.client, kure_kb._relevance, kure_kb.ENABLED
    kure_kb.kure_client.client = lambda: client
    kure_kb._relevance = lambda q, texts: scores[: len(texts)]
    kure_kb.ENABLED = True
    try:
        return fn()
    finally:
        kure_kb.kure_client.client, kure_kb._relevance, kure_kb.ENABLED = old_c, old_r, old_en


def test_seed_keeps_only_relevant_cards_and_page():
    c2 = dict(CARD, id="c902", title="엉뚱한 카드")
    c3 = dict(CARD, id="c903", title="세 번째 관련 카드")
    blocks, srcs = _with(_FakeClient([CARD, c2, c3], [PAGE]), [0.9, 0.01, 0.8, 0.5],
                         lambda: kure_kb.seed("가상 업무 기준이 뭐야?"))
    assert [s["akb_id"] for s in srcs] == ["c901", "c903", "p90"], srcs
    assert all(s["rerank"] >= kure_kb.SEED_MIN_SCORE for s in srcs)
    assert len(blocks) == 3 and blocks[0].startswith("[정리 카드 c901")


def test_search_tool_drops_unrelated_cards():
    c2 = dict(CARD, id="c902", title="엉뚱한 카드")

    class C(_FakeClient):
        def kb_search(self, q, limit=3):
            return {"cards": [CARD, c2], "units": [UNIT], "rules": []}

    out = _with(C([], []), [0.7, 0.01], lambda: kure_kb.search("가상 업무 기준"))
    assert [s["akb_id"] for s in out["sources"]] == ["c901"] and "c902" not in out["text"]
    assert "d:abc123#1" in out["text"], "원문 단락 목록은 관련도로 거르지 않는다"


def test_seed_practice_needs_higher_relevance():
    fc = _FakeClient([CARD], [])
    fc.rules = [RULE_REC, RULE_NOTICE]
    _, srcs = _with(fc, [0.9, 0.5, 0.7], lambda: kure_kb.seed("가상 처리 어떻게 했어?"))
    assert [s["akb_id"] for s in srcs] == ["c901", "r902"], "관행은 카드보다 높은 하한(PRACTICE_MIN_SCORE)"


def test_seed_one_search_gives_three_layers():
    """통합 검색 한 번 → 원문 단락 + 정리 카드 + 과거 처리 관행(2026-12-14 사용자: '한 번에')."""
    class C(_FakeClient):
        def kb_search(self, q, limit=3):
            return {"cards": [CARD], "units": [dict(UNIT, snippet="가상 단락"), dict(UNIT, id="d:abc123#9", snippet="엉뚱한 단락")],
                    "rules": [RULE_REC]}

        def unit(self, uid):
            return 200, dict(UNIT, id=uid)

    blocks, srcs = _with(C([], []), [0.9, 0.8, 0.7, 0.05], lambda: kure_kb.seed("가상 업무 기준이 뭐야?"))
    assert [s["kind"] for s in srcs] == ["article", "card", "practice"], srcs
    assert blocks[0].startswith("[시험규정 제1조]") and srcs[0]["trust"] == "원문" and srcs[0]["rerank"] == 0.7


def test_seed_failure_is_empty_not_error():
    out = _with(_FakeClient([], [], fail=True), [], lambda: kure_kb.seed("가상 질문"))
    assert out == ([], [])
    old = kure_kb.ENABLED
    kure_kb.ENABLED = False
    try:
        assert kure_kb.seed("가상 질문") == ([], [])
    finally:
        kure_kb.ENABLED = old


def test_verification_context_drops_unverified_kb_blocks():
    assert rag_core.KB_UNVERIFIED_MARK == kure_kb.KB_MARK
    card_text, _ = kure_kb.card_block(CARD)
    unit_text, _ = kure_kb.unit_block(UNIT)
    ctx = rag_core._verification_context(unit_text + kure_kb.SEP + card_text)
    assert "제1조(목적)" in ctx and "777원" not in ctx, "카드에만 있는 값은 수치 대조의 '원문'이 아니다"


def test_system_prompt_kb_rules_only_when_on():
    on, off = agent_core.system_prompt(False, True), agent_core.system_prompt(False, False)
    assert "[통합 지식 사용 규칙]" in on and "search_kb" in on and rag_core.SYSTEM in on
    assert "[통합 지식 사용 규칙]" not in off and "search_regs" in off
    both = agent_core.system_prompt(True, True)
    assert "search_records" in both and "[기록물 사용 규칙]" in both and "[통합 지식 사용 규칙]" in both


def test_progress_labels_for_kb_tools():
    lab = lambda ev: agent_core.progress_label(ev)["label"]  # noqa: E731
    assert lab({"stage": "seed", "n": 4, "kb": 2}) == "관련 규정 4건 · 통합 지식 2건을 찾았어요"
    assert lab({"stage": "tool", "tool": "read_source", "args": {"id": "d:abc123#1"}}) == "원문 단락을 읽는 중…"
    assert "정리 카드 c901" in lab({"stage": "tool", "tool": "open_card", "args": {"id": "c901"}})
    assert "통합 지식" in lab({"stage": "tool", "tool": "search_kb", "args": {"query": "가상"}})


def test_runner_tool_list_follows_kb_switch():
    bun = agent_core._bun()
    if not bun:
        print("  (bun 없음 — 건너뜀)")
        return
    d = tempfile.mkdtemp()
    for kb, want in ((False, ["search_regs", "read_article", "list_articles"]),
                     (True, ["search_kb", "read_source", "read_article", "open_card", "playbook"])):
        inp = {"dryTools": True, "kb": kb, "records": False, "agentDir": d,
               "model": {"baseUrl": "http://127.0.0.1:9", "id": "x"}}
        p = subprocess.run([bun, str(HERE / "agent" / "kei_agent.ts")], input=json.dumps(inp), text=True,
                           capture_output=True, cwd=str(HERE / "agent"), timeout=60, env=agent_core._env())
        line = next(ln for ln in p.stdout.splitlines() if ln.startswith("{"))
        assert json.loads(line)["names"] == want, (kb, line)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\n✅ {len(fns)}개 테스트 통과 — 통합 지식 연결(docs/75 §17)")
