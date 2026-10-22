"""reg_aids.py — 근거 블록 결정적 보조(LLM 0회): 전결표 행 정리 · 부칙 시행일 추출.

왜(2026-10-22 운영 전 점검, docs/75 §11):
  ① 전결표 오독 — 위임전결규정 별표(○-매트릭스, HTML 표)를 9B가 열 위치로 읽다가 행을 틀렸다
     (실측: 아래 금액구간의 '실·팀장'을 '실장·부서장 모두'로, 맨 위 구간의 '원장'을 '실장·부서장'으로).
     → 근거 블록의 표 행을 `업무 경로(금액구간 포함) → 전결권자` 줄로 바꿔 **같은 줄에서** 항목·금액구간·
       권한자를 함께 보게 한다. 행↔규칙 대응은 approval.json(01n, /approval 화면과 같은 정본)과
       현행 볼트 원문의 행 순서를 **문자열 일치로 정렬**해서만 만든다(추측 없음). 정렬이 유일하지 않거나
       approval.json이 원문과 어긋나면 바꾸지 않고 '확인 필요' 안내만 붙인다.
  ② 시행일 혼동 — '퇴직금규정은 언제부터 적용?'에 옛 부칙의 시행일을 답했다(실측 2건).
     → 규정 원문의 부칙들에서 시행일 문장을 그대로 뽑아 **가장 늦은 시행일의 부칙**을 근거로 제시하고,
       프론트매터 개정일과 구분해 적는다. 날짜를 못 찾으면 '확인 필요'라고 쓴다.
⛔ 정답 날짜·금액을 코드에 넣지 않는다 — 전부 원문·approval.json에서 그때그때 읽는다.
⛔ 원문층 불변(읽기 전용). 블록 변환은 LLM 입력용이며 출처 라벨은 그대로다.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
APPROVAL_REG = "위임전결규정"
_lock = threading.Lock()
_cache: dict = {}


def reset():
    with _lock:
        _cache.clear()


def _vault() -> str:
    return os.environ.get("VAULT_DIR", str(HERE.parent / "KEI-행정가이드"))


def _is_backup(rel) -> bool:
    return "_backup" in Path(str(rel or "")).parts


def _split_fm(text: str):
    if text.startswith("---"):
        try:
            _, fm, body = text.split("---", 2)
        except ValueError:
            return {}, text
        meta = {}
        for line in fm.strip().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip('"')
        return meta, body
    return {}, text


def reg_index() -> dict:
    """규정명 → {path, 개정일} (type: regulation, 백업 제외). 볼트 1회 스캔·캐시."""
    if "regs" not in _cache:
        out = {}
        vault = Path(_vault())
        if vault.is_dir():
            for md in sorted(vault.rglob("*.md")):
                rel = md.relative_to(vault)
                if "_templates" in rel.parts or _is_backup(rel) or "25_상위법령" in rel.parts:
                    continue
                try:
                    with open(md, encoding="utf-8") as f:
                        head = f.read(2000)
                except OSError:
                    continue
                meta, _ = _split_fm(head if head.count("---") >= 2 else head + "\n---")
                if meta.get("type") != "regulation":
                    continue
                name = (meta.get("규정명") or md.stem).strip()
                out.setdefault(name, {"path": str(rel), "개정일": meta.get("개정일", "")})
        with _lock:
            _cache.setdefault("regs", out)
    return _cache["regs"]


def _read(rel: str) -> str:
    key = f"txt::{rel}"
    if key not in _cache:
        try:
            with open(Path(_vault()) / rel, encoding="utf-8") as f:
                _cache[key] = f.read()
        except OSError:
            _cache[key] = ""
    return _cache[key]


# ── ① 전결표 행 정리 ─────────────────────────────────────────────────────────
def _n01():
    """01n_approval(표 → 파이프 변환·헤더 판정)을 그대로 재사용 — 같은 규칙이어야 원문행이 일치한다."""
    if "n01" not in _cache:
        spec = importlib.util.spec_from_file_location("approval_01n", HERE / "01n_approval.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _cache["n01"] = mod
    return _cache["n01"]


def _norm_row(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def _matrix():
    """현행 위임전결규정 원문의 표 행 순서(F)와 각 ○행의 approval 규칙. 원문↔approval 불일치면 None."""
    if "matrix" in _cache:
        return _cache["matrix"]
    res = None
    try:
        info = reg_index().get(APPROVAL_REG)
        idx_dir = os.environ.get("RAG_INDEX_DIR", str(HERE / "index"))
        rules = json.loads(Path(idx_dir, "approval.json").read_text(encoding="utf-8"))["rules"]
        if info and rules:
            n = _n01()
            lines = n._html_to_pipes(_read(info["path"])).splitlines()
            rows, in_sec = [], False   # rows: [(정규화 행, 규칙 or None)]
            ri = 0
            for ln in lines:
                if n._MAIN_HDR.match(ln):
                    in_sec = True
                    rows.append((_norm_row(ln), None))
                    continue
                if not ln.strip().startswith("|"):
                    in_sec = False
                    continue
                if not in_sec:
                    continue
                cs = n._cells(ln)
                is_rule = (len(cs) >= 3 and not set("".join(cs)) <= set("-| ")
                           and any(n._MARK.search(cs[k]) for k in range(2, min(len(cs), 7))))
                rule = None
                if is_rule:
                    if ri >= len(rules) or rules[ri].get("원문행") != _norm_row(ln):
                        raise ValueError(f"approval.json과 원문 행 불일치(#{ri})")
                    rule = rules[ri]
                    ri += 1
                rows.append((_norm_row(ln), rule))
            if ri != len(rules):
                raise ValueError(f"규칙 수 불일치 {ri}/{len(rules)}")
            res = rows
    except Exception as e:  # noqa: BLE001 — 정본 대응이 깨지면 변환하지 않는다(원문 그대로)
        print(f"[reg_aids] ⚠ 전결표 정렬 비활성: {e}")
        res = None
    with _lock:
        _cache.setdefault("matrix", res)
    return _cache["matrix"]


_TR_LINE = re.compile(r"<tr[^>]*>", re.I)
_TABLE_TAG = re.compile(r"^\s*</?table[^>]*>\s*$", re.I)
_MARK = re.compile(r"[○●◯]")
ROWS_INTRO = ("(전결표 행 정리 — 위임전결규정 별표의 각 행을 '업무 경로(금액구간 포함) → 전결권자'로 옮긴 것. "
              "원문 표의 ○ 위치를 approval 정본과 행 단위로 대조해 결정적으로 변환. 같은 줄의 업무·금액구간·전결권자를 함께 볼 것)")
ROWS_CAUTION = ("(⚠ 전결표 행 정리 불가 — 이 표는 같은 행의 업무·금액구간·전결권자를 원문 표에서 함께 확인해야 하며, "
                "행을 특정하지 못하면 확인이 필요하다고 답할 것)")


def _rule_line(rule: dict) -> str:
    s = f"· {rule.get('구분', '')} > {rule.get('업무', '')}".replace(" >  > ", " > ")
    if rule.get("대상"):
        s += f" — 대상: {rule['대상']}"
    s += f" → 전결권자: {rule.get('전결권자', '')}"
    if rule.get("협의"):
        s += f" (협의: {rule['협의']})"
    return s


def render_approval_rows(body: str):
    """근거 블록 본문의 위임전결 ○-매트릭스 행 → 업무·금액구간·전결권자 줄. (새 본문, 변환 행 수, 주의 붙임 여부)."""
    if not body or "<tr" not in body.lower() or not _MARK.search(body):
        return body, 0, False
    F = _matrix()
    lines = body.split("\n")
    # 완결된 <tr> 줄의 연속 구간(run) 찾기
    runs, cur = [], []
    for i, ln in enumerate(lines):
        if _TR_LINE.search(ln) and "</tr>" in ln.lower():
            cur.append(i)
        else:
            if cur:
                runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    if not F:
        return body + "\n" + ROWS_CAUTION, 0, True
    n = _n01()
    keys = [r for r, _ in F]
    repl, total, failed = {}, 0, False
    for run in runs:
        seq = []
        for i in run:
            seq.extend(_norm_row(x) for x in n._html_to_pipes(lines[i]).splitlines() if x.strip().startswith("|"))
        if not any(_MARK.search(x) for x in seq):
            continue
        hits = [p for p in range(len(keys) - len(seq) + 1) if keys[p:p + len(seq)] == seq] if seq else []
        if len(hits) != 1:
            failed = True
            continue
        rules = [F[hits[0] + k][1] for k in range(len(seq)) if F[hits[0] + k][1]]
        repl[run[0]] = [ROWS_INTRO] + [_rule_line(r) for r in rules]
        for i in run[1:]:
            repl[i] = []
        total += len(rules)
    if not repl:
        return (body + "\n" + ROWS_CAUTION, 0, True) if failed or runs else (body, 0, False)
    out = []
    for i, ln in enumerate(lines):
        if i in repl:
            out.extend(repl[i])
        elif _TABLE_TAG.match(ln):
            continue
        else:
            out.append(ln)
    if failed:
        out.append(ROWS_CAUTION)
    return "\n".join(out), total, failed


def render_block(block: str):
    """'[머리]\\n본문' 블록에서 본문만 변환(머리·출처 라벨 불변)."""
    head, sep, body = block.partition("\n")
    if APPROVAL_REG not in head:
        return block, 0
    new, n, _ = render_approval_rows(body)
    return head + sep + new, n


# ── ② 부칙 시행일 ─────────────────────────────────────────────────────────────
_BUCHIK_HEAD = re.compile(r"^부\s*칙\s*(<[^>]*>|〈[^〉]*〉)?$")
_SECTION_END = re.compile(r"^\s*(\[별\s*표|\(별\s*표\)|\[별\s*지|<table|#)")
_EFF_DATE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일?\s*(?:부터|로부터)\s*시행")
_EFF_PROMUL = re.compile(r"(공포|발령|결재|제정|승인)[한된]?\s*날\s*(?:로)?부터\s*시행")
_HEAD_DATE = re.compile(r"(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})")
EFF_Q_RE = re.compile(r"시행일|언제부터|시행\s*(시점|시기|날짜|일자)|적용\s*(시점|시기|날짜|일자)|언제\s*(시행|적용)"
                      r"|효력\s*(발생|시작)|부터\s*(적용|시행)\s*(되|하|돼|됐)|발효")


def _fmt(d) -> str:
    return f"{d[0]}. {d[1]}. {d[2]}."


def effective_info(rel_path: str, name: str = "", 개정일: str = "") -> dict:
    """규정 원문의 부칙별 시행일 → {status, latest{date,header,sentence}, others[date…], n_buchik, 개정일}."""
    text = _read(rel_path)
    meta, body = _split_fm(text)
    개정일 = 개정일 or meta.get("개정일", "")
    lines = body.splitlines()
    secs, cur = [], None
    for ln in lines:
        s = re.sub(r"\*+", "", ln).strip()
        if _BUCHIK_HEAD.match(s):
            cur = {"header": re.sub(r"\s+", " ", s), "lines": []}
            secs.append(cur)
            continue
        if cur is not None:
            if _SECTION_END.match(ln):
                cur = None
                continue
            cur["lines"].append(ln.strip())
    found = []
    for sec in secs:
        for ln in sec["lines"]:
            m = _EFF_DATE.search(ln)
            if m:
                found.append({"date": tuple(int(x) for x in m.groups()), "header": sec["header"],
                              "sentence": ln[:240], "basis": "부칙 시행일 문장"})
                break
            if _EFF_PROMUL.search(ln):
                hm = _HEAD_DATE.search(sec["header"])
                if hm:
                    found.append({"date": tuple(int(x) for x in hm.groups()), "header": sec["header"],
                                  "sentence": ln[:240], "basis": "공포일 기준(부칙 머리 날짜)"})
                break
    info = {"name": name, "path": rel_path, "n_buchik": len(secs), "개정일": 개정일}
    if not found:
        info["status"] = "no_buchik" if not secs else "no_date"
        return info
    latest = max(found, key=lambda x: x["date"])
    same = [f for f in found if f["date"] == latest["date"]]
    info.update(status="ok", latest={**latest, "date": list(latest["date"])},
                others=sorted({tuple(f["date"]) for f in found if f["date"] != latest["date"]}),
                ties=len(same))
    return info


def effective_block(info: dict) -> str:
    """시행일 근거 블록 본문(결정적). 날짜를 못 찾으면 '확인 필요'만 쓴다."""
    name = info.get("name", "")
    lines = [f"[{name} 시행일 정보 — 부칙에서 결정적 추출(원문 문장 그대로)]"]
    if info.get("status") != "ok":
        why = "부칙이 없음" if info.get("status") == "no_buchik" else "부칙에서 날짜 있는 시행일 문장을 찾지 못함"
        lines.append(f"· {why} — 시행일은 원문 확인이 필요하다(추측 금지).")
    else:
        lt = info["latest"]
        lines.append(f"· 가장 늦은 시행일의 부칙: {lt['header']} — 「{lt['sentence']}」 ({lt['basis']})")
        lines.append(f"· 이 규정의 부칙 {info['n_buchik']}개 중 위 부칙의 시행일({_fmt(lt['date'])})이 가장 늦다. "
                     "그 밖의 부칙 시행일은 과거 개정분의 시행일이며 현재 시행일이 아니다.")
        if info.get("ties", 1) > 1:
            lines.append("· 같은 날짜의 부칙이 둘 이상 — 조항별 시행일은 원문 확인 필요.")
    if info.get("개정일"):
        lines.append(f"· 규정 메타의 개정일: {info['개정일']} — 개정일과 시행일은 다를 수 있다(시행일은 부칙이 정본).")
    return "\n".join(lines)


_ANS_DATE = re.compile(r"(\d{4})\s*(?:년|\.|-|/)\s*(\d{1,2})\s*(?:월|\.|-|/)\s*(\d{1,2})")
EFFECTIVE_NOTE_TITLE = "⚠️ **시행일 확인**"


def effective_note(answer: str, sources) -> str:
    """답변이 '가장 늦은 시행일'이 아닌 옛 부칙 시행일(또는 개정일)만 제시하면 결정적 노트(답변 수정 없음)."""
    for s in sources or []:
        info = s.get("시행일정보")
        if not info or info.get("status") != "ok":
            continue
        latest = tuple(info["latest"]["date"])
        olds = {tuple(d) for d in info.get("others") or []}
        m = _HEAD_DATE.search(info.get("개정일") or "") or re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", info.get("개정일") or "")
        rev = tuple(int(x) for x in m.groups()) if m else None
        dates = {tuple(int(x) for x in g) for g in _ANS_DATE.findall(answer or "")}
        if not dates or latest in dates:
            continue
        wrong_old = sorted(d for d in dates if d in olds)
        wrong_rev = rev if (rev and rev in dates and rev != latest) else None
        if not wrong_old and not wrong_rev:
            continue
        parts = []
        if wrong_old:
            parts.append(f"답변의 {', '.join(_fmt(d) for d in wrong_old)}는 이전 부칙의 시행일")
        if wrong_rev:
            parts.append(f"{_fmt(wrong_rev)}는 개정일(시행일과 다를 수 있음)")
        return (f"{EFFECTIVE_NOTE_TITLE}: 「{info.get('name', '')}」 원문에서 가장 늦은 시행일의 부칙은 "
                f"{info['latest']['header']}(시행 {_fmt(latest)})입니다. {' · '.join(parts)}입니다. "
                "부칙 원문으로 확인하세요.")
    return ""


def target_regulation(query: str, srcs) -> str:
    """시행일 질문의 대상 규정: 질문에 적힌 규정명(공백 무시 최장 일치) → 없으면 근거 1순위 규정."""
    q = re.sub(r"\s+", "", query or "")
    names = sorted(reg_index(), key=len, reverse=True)
    for n in names:
        if len(n) >= 3 and re.sub(r"\s+", "", n) in q:
            return n
    for s in srcs or []:
        if (s.get("type") or "") == "regulation" and s.get("규정명") in reg_index():
            return s["규정명"]
    return ""
