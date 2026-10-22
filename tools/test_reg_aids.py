#!/usr/bin/env python3
"""test_reg_aids.py — 결정적 근거 보조(전결표 행 정리·부칙 시행일) 유닛. 합성 볼트만 사용(실제 규정 원문 없음).

지키는 것(2026-10-22 운영 전 점검):
  · 전결표 행 → '업무 경로(금액구간) → 전결권자' 줄은 approval.json(01n이 같은 원문에서 만든 정본)과
    원문 행 순서를 문자열 일치로 정렬했을 때만 만든다 — 같은 행 묶음이 여러 곳에 있어 위치가 모호하거나
    approval.json이 원문과 어긋나면 변환하지 않고 '확인 필요' 안내를 붙인다(추측 금지).
  · 시행일은 파일 순서가 아니라 **가장 늦은 시행일의 부칙**을 고른다 · 개정일과 구분해 적는다 ·
    날짜를 못 찾으면 '확인 필요'만 쓴다 · 옛 부칙 날짜만 답하면 노트를 붙인다.
  · 구판 백업(_backup)은 규정 목록·정렬 원문에 쓰이지 않는다.
  · 정답 날짜·금액은 코드에 없다 — 합성 볼트의 값이 바뀌면 결과도 따라 바뀐다.

실행: .venv/bin/python tools/test_reg_aids.py
"""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def _tr(*cells, th=False):
    t = "th" if th else "td"
    return "<tr>" + "".join(f"<{t}>{c}</{t}>" for c in cells) + "</tr>"


HDR1 = ('<tr><th rowspan="2">구 분</th><th rowspan="2">직무내용</th><th colspan="4">전결권자</th>'
        '<th rowspan="2">원장</th></tr>')
HDR2 = "<tr><td>과제<br>책임자(담당)</td><td>실･팀장</td><td>부서장/센터장</td><td>부원장<br>(연/경)</td></tr>"
ROWS = [
    _tr("1.복무", "가.출장", "", "", "", "", ""),
    _tr("", "1) 국내 출장", "", "", "", "", ""),
    _tr("", "- 부서장/센터장", "", "", "", "○:연/경", ""),
    _tr("", "- 실･팀장", "", "", "○", "", ""),
    _tr("", "2) 시내출장", "", "", "", "", ""),
    _tr("", "- 부서장/센터장", "", "", "", "○:연/경", ""),
    _tr("", "- 실･팀장", "", "", "○", "", ""),
    _tr("2.예산집행", "가.원인행위", "", "", "", "", ""),
    _tr("", "1) 물품구입", "", "", "", "", ""),
    _tr("", "- 구입", "", "", "", "", ""),
    _tr("", "･ 111만원 이하", "", "○", "", "", ""),
    _tr("", "･ 111만원 초과 ~ 999만원 이하", "", "", "○", "", ""),
    _tr("", "･ 999만원 초과", "", "", "", "", "○"),
]
BODY = "\n".join([
    "제1조(목적) 이 규정은 합성 시험용이다.",
    "", "**부    칙**", "제1조(시행일) 이 규정은 2001년 2월 3일부터 시행한다.",
    "", "**부    칙 <2009. 9. 9.>**", "제1조(시행일) 이 규정은 2009년 9월 9일부터 시행한다.",
    "제2조(경과조치) 이 규정 시행 전에 처리된 사항에 대하여는 이 규정에 의한 것으로 본다.",
    "", "(별표) <개정 합성>", "", "**위임전결사항**", "", "<table>", HDR1, HDR2, *ROWS, "</table>",
    "", "부    칙<2005. 5. 5.>", "제1조(시행일) 이 규정은 2005년 5월 5일부터 시행한다.",   # 표 뒤에 붙은 더 이른 부칙
])


def _vault(tmp: Path, *, backup_body: str = "") -> Path:
    v = tmp / "vault"
    d = v / "20_규정원문" / "2000_감사·규정"
    d.mkdir(parents=True)
    (d / "2300_위임전결규정.md").write_text(
        "---\ntype: regulation\n규정명: 위임전결규정\n개정일: 2008-08-08\n검수상태: 미검수\n---\n" + BODY,
        encoding="utf-8")
    nod = v / "20_규정원문" / "9000_기타"
    nod.mkdir(parents=True)
    (nod / "9999_무부칙규정.md").write_text(
        "---\ntype: regulation\n규정명: 무부칙규정\n개정일: 2002-02-02\n---\n제1조(목적) 합성.\n\n부 칙\n이 규정은 별도로 정한다.\n",
        encoding="utf-8")
    if backup_body:
        b = v / "90_관리" / "_backup"
        b.mkdir(parents=True)
        (b / "2300_위임전결규정-백업.md").write_text(
            "---\ntype: regulation\n규정명: 위임전결규정\n---\n" + backup_body, encoding="utf-8")
    return v


def _setup(tmp: Path, *, tamper: bool = False, backup_body: str = ""):
    vault = _vault(tmp, backup_body=backup_body)
    idx = tmp / "index"
    idx.mkdir()
    spec = importlib.util.spec_from_file_location("n01_test", HERE / "01n_approval.py")
    n01 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(n01)
    data = n01.parse(str(vault))
    if tamper:
        data["rules"][0]["원문행"] += " 변조"
    (idx / "approval.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.environ["VAULT_DIR"] = str(vault)
    os.environ["RAG_INDEX_DIR"] = str(idx)
    import reg_aids
    reg_aids.reset()
    return reg_aids, data


def test_render_rows_amount_bands_and_roles():
    ra, data = _setup(Path(tempfile.mkdtemp()))
    assert len(data["rules"]) == 7, data["meta"]
    block = "[위임전결규정 별표]\n" + "\n".join(ROWS[7:])          # 표 중간(헤더 없음)부터 잘린 구간
    new, n = ra.render_block(block)
    assert n == 3, new
    assert "111만원 이하 → 전결권자: 실･팀장" in new
    assert "111만원 초과 ~ 999만원 이하 → 전결권자: 부서장/센터장" in new
    assert "999만원 초과 → 전결권자: 원장" in new
    assert "2.예산집행 > 가.원인행위 > 1) 물품구입 > 구입" in new, "업무 경로가 같은 줄에 있어야 한다"
    assert "<tr>" not in new and new.startswith("[위임전결규정 별표]"), "머리(출처 라벨)는 그대로"


def test_ambiguous_rows_not_guessed():
    ra, _ = _setup(Path(tempfile.mkdtemp()))
    block = "[위임전결규정 별표]\n" + "\n".join(ROWS[2:4])          # 국내·시내출장 양쪽에 똑같은 두 행
    new, n = ra.render_block(block)
    assert n == 0 and "<tr>" in new and ra.ROWS_CAUTION in new, "모호하면 변환하지 않고 확인 필요 안내"
    block2 = "[위임전결규정 별표]\n" + "\n".join(ROWS[4:7])         # '2) 시내출장' 머리 행이 있으면 유일
    new2, n2 = ra.render_block(block2)
    assert n2 == 2 and "2) 시내출장 — 대상: 부서장/센터장 → 전결권자: 부원장 (협의: 연/경)" in new2, new2


def test_tampered_approval_disables_render():
    ra, _ = _setup(Path(tempfile.mkdtemp()), tamper=True)
    new, n = ra.render_block("[위임전결규정 별표]\n" + "\n".join(ROWS[7:]))
    assert n == 0 and ra.ROWS_CAUTION in new, "approval.json이 원문과 어긋나면 변환 금지"


def test_other_regulation_blocks_untouched():
    ra, _ = _setup(Path(tempfile.mkdtemp()))
    b = "[여비규정 별표 2]\n" + "\n".join(ROWS[7:])
    assert ra.render_block(b) == (b, 0)


def test_effective_date_latest_not_last_and_revision_distinct():
    ra, _ = _setup(Path(tempfile.mkdtemp()))
    ri = ra.reg_index()["위임전결규정"]
    info = ra.effective_info(ri["path"], "위임전결규정", ri["개정일"])
    assert info["status"] == "ok" and info["latest"]["date"] == [2009, 9, 9], info
    assert info["n_buchik"] == 3 and (2005, 5, 5) in info["others"] and (2001, 2, 3) in info["others"]
    blk = ra.effective_block(info)
    assert "2009. 9. 9." in blk and "개정일: 2008-08-08" in blk and "시행일은 부칙이 정본" in blk


def test_effective_no_date_says_check_needed():
    ra, _ = _setup(Path(tempfile.mkdtemp()))
    ri = ra.reg_index()["무부칙규정"]
    info = ra.effective_info(ri["path"], "무부칙규정", ri["개정일"])
    assert info["status"] == "no_date"
    assert "확인이 필요" in ra.effective_block(info) and "추측 금지" in ra.effective_block(info)


def test_effective_note_old_date_and_revision():
    ra, _ = _setup(Path(tempfile.mkdtemp()))
    ri = ra.reg_index()["위임전결규정"]
    src = {"시행일정보": ra.effective_info(ri["path"], "위임전결규정", ri["개정일"])}
    note = ra.effective_note("**2005년 5월 5일부터 적용됩니다.**", [src])
    assert note.startswith(ra.EFFECTIVE_NOTE_TITLE) and "2005. 5. 5." in note and "2009. 9. 9." in note
    assert ra.effective_note("**2009년 9월 9일부터 시행됩니다.**", [src]) == ""
    assert "개정일" in ra.effective_note("**2008. 8. 8.부터 시행됩니다.**", [src])
    assert ra.effective_note("**날짜 없는 답변**", [src]) == ""


def test_target_regulation_and_backup_excluded():
    ra, _ = _setup(Path(tempfile.mkdtemp()), backup_body="(별표)\n<table>\n" + HDR1 + "\n" + HDR2 + "\n</table>")
    assert ra.target_regulation("위임 전결규정은 언제부터 시행되나요?", []) == "위임전결규정"
    assert ra.target_regulation("이건 언제부터?", [{"type": "regulation", "규정명": "무부칙규정"}]) == "무부칙규정"
    assert "_backup" not in ra.reg_index()["위임전결규정"]["path"]
    assert ra._matrix() is not None, "백업이 있어도 정렬 원문은 현행 파일"


def test_question_trigger():
    ra, _ = _setup(Path(tempfile.mkdtemp()))
    for q in ("퇴직금 규정은 언제부터 적용되나요?", "이 지침 시행일이 언제야?", "효력 발생 시점은?"):
        assert ra.EFF_Q_RE.search(q), q
    assert not ra.EFF_Q_RE.search("규정 시행 전에 처리된 것은 어떻게 보나요?"), "경과조치 질문은 시행일 라우팅 아님"


def test_note_title_registered():
    import reg_aids
    import refusal_detect
    assert reg_aids.EFFECTIVE_NOTE_TITLE in refusal_detect.NOTE_TITLES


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
