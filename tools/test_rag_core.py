#!/usr/bin/env python3
"""test_rag_core.py — rag_core 가드레일(면책 문구 보장) 단위 테스트.

LLM/임베딩 없이 순수 함수만 검증한다(빠름). 실행:  python tools/test_rag_core.py
가드레일(절대 규칙 #4): 모든 답변 끝에 '최종 판단은 …'. 모델이 누락해도 결정적으로 보장돼야 한다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rag_core as rc  # noqa: E402

D = rc.DISCLAIMER


def test_appends_when_missing():
    out = rc._ensure_disclaimer("연차는 1년에 15일입니다. [복무규정 제19조]")
    assert out.endswith(D), out
    assert out.count(D) == 1


def test_no_double_when_present():
    txt = f"답변 본문. {D}"
    assert rc._ensure_disclaimer(txt) == txt  # 이미 있으면 그대로(중복 금지)


def test_key_phrase_variant_not_doubled():
    # 모델이 표현을 살짝 바꿔도 핵심 어구가 있으면 중복 안 붙임
    txt = "본문. 최종 판단은 담당 부서에 문의하세요."
    assert rc._ensure_disclaimer(txt).count("최종 판단은") == 1


def test_empty():
    assert rc._ensure_disclaimer("") == D
    assert rc._ensure_disclaimer("   ") == D


def test_stream_appends_when_missing():
    # answer_stream의 보장 로직과 동일한 규칙을 시뮬레이트(LLM 없이)
    chunks = ["연차는 ", "15일입니다. ", "[복무규정 제19조]"]
    seen = "".join(chunks)
    tail = ("\n\n" + D) if rc._DISC_KEY not in seen else ""
    assert tail and (seen + tail).endswith(D)


def test_stream_no_tail_when_present():
    seen = f"본문 {D}"
    tail = ("\n\n" + D) if rc._DISC_KEY not in seen else ""
    assert tail == ""


def test_cap_blocks_within_budget():
    # 예산 이내 → 전부 유지, 절단 없음
    blocks = ["a" * 100, "b" * 100]
    out, trunc = rc._cap_blocks(blocks)
    assert out == blocks and trunc is False


def test_cap_blocks_truncates_and_drops():
    # 예산 초과: 두 번째 블록은 절단 표기와 함께 잘리고, 세 번째는 제외 → srcs 동기화 시뮬레이트
    blocks = ["x" * (rc.CTX_MAX_CHARS - 1000), "y" * 3000, "z" * 3000]
    out, trunc = rc._cap_blocks(blocks)
    assert len(out) == 2 and trunc is True
    assert "일부 생략" in out[1]
    # retrieve()의 동기화 규칙: srcs를 len(blocks)로 자르고 마지막에 절단 마커
    srcs = [{"tag": "A"}, {"tag": "B"}, {"tag": "C"}]
    srcs[:] = srcs[: len(out)]
    if trunc and srcs:
        srcs[-1]["절단"] = True
    assert [s["tag"] for s in srcs] == ["A", "B"] and srcs[-1].get("절단") is True


def test_cap_blocks_no_meaningless_tail():
    # 남은 예산이 500자 미만이면 다음 블록을 아예 담지 않음(잘린 꼬리 방지)
    blocks = ["x" * (rc.CTX_MAX_CHARS - 100), "y" * 2000]
    out, trunc = rc._cap_blocks(blocks)
    assert len(out) == 1 and trunc is False



def test_annex_after_parent_moves_table_before_low_ranked_passages():
    """kurev2: 자동첨부 별표는 인용 조문 바로 뒤로 — 상한에 밀리는 건 순위 낮은 참고 단락(2026-12-14 실측 회귀)."""
    art = {"tag": "여비규정 제16조", "규정명": "여비규정", "조": "제16조"}
    g1 = {"tag": "여비 QnA", "규정명": "여비 QnA", "조": ""}
    g2 = {"tag": "국외출장 가이드", "규정명": "국외출장 가이드", "조": ""}
    b2 = {"tag": "여비규정 별표 2", "규정명": "여비규정", "조": "별표 2", "graph_expand": True}
    b5 = {"tag": "여비규정 별표 5", "규정명": "여비규정", "조": "별표 5", "graph_expand": True}
    srcs = [g1, art, g2, b2, b5]
    blocks = ["G1", "ART", "G2", "B2", "B5"]
    rc._annex_after_parent(srcs, blocks, {id(b2): ("여비규정", "제16조"), id(b5): ("여비규정", "제16조")})
    assert [s["tag"] for s in srcs] == ["여비 QnA", "여비규정 제16조", "여비규정 별표 2", "여비규정 별표 5", "국외출장 가이드"]
    assert blocks == ["G1", "ART", "B2", "B5", "G2"], "블록과 출처는 짝을 유지해야 한다"


def test_annex_after_parent_noop_without_pairs_or_parent():
    a = {"tag": "A", "규정명": "A", "조": "제1조"}
    x = {"tag": "X 별표 1", "규정명": "X", "조": "별표 1"}
    srcs, blocks = [a, x], ["A", "X"]
    rc._annex_after_parent(srcs, blocks, {id(x): ("X", "제3조")})   # 인용 조문이 목록에 없다 → 원래 자리(뒤)
    assert blocks == ["A", "X"]
    srcs2, blocks2 = [a, x], ["A"]   # 길이가 다르면 손대지 않는다
    rc._annex_after_parent(srcs2, blocks2, {id(x): ("A", "제1조")})
    assert [s["tag"] for s in srcs2] == ["A", "X 별표 1"] and blocks2 == ["A"]
    srcs3, blocks3 = [a, x], ["A", "X"]
    rc._annex_after_parent(srcs3, blocks3, {})
    assert blocks3 == ["A", "X"]



def test_annex_promote_pick_one_best_per_article_and_skip_when_direct():
    art = {"tag": "여비규정 제16조", "규정명": "여비규정", "조": "제16조"}
    b2 = {"tag": "여비규정 별표 2", "규정명": "여비규정", "조": "별표 2", "graph_expand": True}
    b5 = {"tag": "여비규정 별표 5", "규정명": "여비규정", "조": "별표 5", "graph_expand": True}
    par = {id(b2): ("여비규정", "제16조"), id(b5): ("여비규정", "제16조")}
    got = rc._annex_promote_pick([art, b2, b5], par, {id(b2): 0.26, id(b5): 0.56})
    assert got == {id(b5): ("여비규정", "제16조")}, "같은 조문의 별표는 점수 1위 하나만"
    # 그 규정 별표가 이미 직접 회수돼 있으면(국내 질문의 별표 2) 자동첨부 별표 5는 옮기지 않는다
    direct2 = {"tag": "여비규정 별표 2", "규정명": "여비규정", "조": "별표 2"}
    got = rc._annex_promote_pick([art, direct2, b5], {id(b5): ("여비규정", "제16조")}, {id(b5): 0.47})
    assert got == {}
    # 점수가 없으면(리랭커 꺼짐) 고르지 않는다
    assert rc._annex_promote_pick([art, b5], {id(b5): ("여비규정", "제16조")}, {}) == {}


# ── <br> 쌓인 표 셀 풀기(2026-12-14, docs/75 §16-9) ──
# 여비규정 별표 5처럼 한 칸에 등급 4개를 <br>로 쌓은 표를 9B 모델이 다른 줄 값으로 읽었다
# (연구위원=제4호·뉴욕=가 칸이어야 하는데 제1호 줄의 다른 등급 값으로 답함 — 아래 표 값은 가짜). 줄마다 한 값만 남게 편다.
BR_ROW = ("| 3. 별표 1의 제3호와 제4호에 해당하는 사람 | 가<br>나<br>다<br>라 | 11<br>11<br>11<br>11 | "
          "실비(상한액: 201)<br>실비(상한액: 202)<br>실비(상한액: 203)<br>실비(상한액: 204) | 301<br>302<br>303<br>304 |")


def test_unstack_br_rows_expands_aligned_cells():
    out = rc._unstack_br_rows("| 구분 | 지역등급 | 일비 | 숙박비 | 식비 |\n| --- | --- | --- | --- | --- |\n" + BR_ROW)
    lines = out.splitlines()
    assert lines[0] == "| 구분 | 지역등급 | 일비 | 숙박비 | 식비 |" and lines[1].startswith("| ---")
    rows = lines[2:]
    assert len(rows) == 4, rows
    assert rows[0] == "| 3. 별표 1의 제3호와 제4호에 해당하는 사람 | 가 | 11 | 실비(상한액: 201) | 301 |", rows[0]
    assert rows[3] == "| 3. 별표 1의 제3호와 제4호에 해당하는 사람 | 라 | 11 | 실비(상한액: 204) | 304 |", rows[3]
    assert "<br>" not in out


def test_unstack_br_rows_leaves_mismatched_or_plain_rows():
    odd = "| 항목 | 가<br>나 | 1<br>2<br>3 |"           # 칸마다 개수가 달라 짝을 모른다 — 그대로
    one = "| 비고 | 줄바꿈<br>설명 | 10 |"                 # 쌓인 칸이 하나뿐 — 그대로(설명문 줄바꿈)
    prose = "본문 문장<br>다음 줄"                          # 표가 아님 — 그대로
    for t in (odd, one, prose):
        assert rc._unstack_br_rows(t) == t, t


def test_unstack_br_tables_rewrites_blocks_in_place():
    blocks = ["[여비규정 별표 5]\n" + BR_ROW, "[복무규정 제19조]\n연차는 15일"]
    rc._unstack_br_tables(blocks)
    assert blocks[0].startswith("[여비규정 별표 5]\n| 3.") and blocks[0].count("\n") == 4
    assert blocks[1] == "[복무규정 제19조]\n연차는 15일"

if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\n✅ {len(fns)}개 테스트 통과 — 면책 문구 가드레일 보장")
