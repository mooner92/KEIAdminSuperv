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


# ── ③ 전결 업무 특정(2026-10-23) ──────────────────────────────────────────────
# 실측(운영 검증 chat 재현): '계약 변경 승인 … 500만원'에 금액 판정이 '업무추진비집행'(금액만 맞는 다른 업무)으로
# 단정했다. 별표에 '계약 변경 승인'이라는 업무 행은 없다 — 업무를 특정할 수 없으면 후보 행을 보이고 되물어야 한다.
# 판정: 질문의 업무어(별표 업무 경로에 실제로 나오는 명사만, 직급·일반어 제외)를 **모두** 담은 업무 그룹이
#   하나면 specific, 여럿이면 ambiguous, 없으면 unmatched. ⛔ 업무명·금액·권한자는 approval.json에서만 읽는다.
APPROVAL_Q_RE = re.compile(r"전결|결재권|결재선|위임전결")
# 권한자를 묻는 질문만(전결·결재가 페르소나 소음으로 섞인 '전결 문서 메뉴 경로' 류는 제외 — 은행 444문항 실측)
AUTH_Q_RE = re.compile(r"전결권자|결재권자|전결\s*권한|전결권|"
                       r"(누구|누가|어느\s*(직급|분|직위))[^?.\n]{0,14}(전결|결재)|(전결|결재)[^?.\n]{0,10}(누구|누가)")
_STOP_TERMS = {"업무", "업무명", "금액", "구간", "금액구간", "전결", "전결권", "전결권자", "권자", "결재", "결재권",
               "결재권자", "결재선", "해당", "경우", "항목", "인용", "확인", "현행", "필요", "질문", "별개", "규정",
               "위임", "위임전결", "위임전결규정", "별표", "기준", "내용", "관련", "사항", "얼마", "누구", "무엇",
               "이상", "이하", "초과", "미만", "만원", "원장님", "처리", "방법", "어디", "규모", "정도", "이번",
               "다음", "상황", "여부", "범위", "수준", "금액대", "문의", "설명", "경우", "종류", "단계", "때", "건"}
_ROLE_TERMS = {"원장", "부원장", "부서장", "센터장", "실장", "팀장", "실팀장", "과제", "책임자", "과제책임자",
               "직원", "일반직원", "정규직", "비정규직", "연구직", "본인", "기안자"}
_BAND_RE = re.compile(r"\d[\d,]*\s*만\s*원")


def _approval_rules():
    if "arules" not in _cache:
        try:
            idx_dir = os.environ.get("RAG_INDEX_DIR", str(HERE / "index"))
            rules = json.loads(Path(idx_dir, "approval.json").read_text(encoding="utf-8"))["rules"]
        except Exception:  # noqa: BLE001
            rules = []
        with _lock:
            _cache.setdefault("arules", rules)
    return _cache["arules"]


def _nz(s: str) -> str:
    return re.sub(r"[^가-힣A-Za-z0-9]", "", s or "")


def _task_of(rule: dict):
    """(그룹키=구분+업무 경로(금액구간 제외), 금액구간 또는 '')."""
    parts = [p.strip() for p in (rule.get("업무") or "").split(">")]
    band = parts[-1] if parts and _BAND_RE.search(parts[-1]) else ""
    path = " > ".join(parts[:-1] if band else parts)
    return f"{rule.get('구분', '')} > {path}".strip(" >"), band


def _kiwi_tok():
    if "kiwi" not in _cache:
        try:
            from kiwipiepy import Kiwi
            _cache["kiwi"] = Kiwi()
        except Exception:  # noqa: BLE001
            _cache["kiwi"] = None
    return _cache["kiwi"]


def question_terms(q: str) -> list:
    """질문에서 업무를 가리키는 명사(별표 업무 경로에 실제로 나오는 것만). 직급·일반어·금액 제외."""
    vocab = _cache.get("avocab")
    if vocab is None:
        vocab = " ".join(_nz(f"{r.get('구분', '')} {r.get('업무', '')}") for r in _approval_rules())
        _cache["avocab"] = vocab
    cands = []
    kw = _kiwi_tok()
    if kw:
        cur, end = "", -1
        for t in kw.tokenize(q or ""):
            if t.tag in ("NNG", "NNP"):
                cands.append(t.form)
                cur = cur + t.form if (cur and t.start == end) else t.form
                end = t.start + t.len
                if cur != t.form:
                    cands.append(cur)
            else:
                cur, end = "", -1
    else:   # 형태소 분석기 없으면 한글 어절에서 흔한 조사만 떼서 근사
        for w in re.findall(r"[가-힣]{2,}", q or ""):
            cands.append(re.sub(r"(으로|에서|에게|의|은|는|이|가|을|를|과|와|도|로|에)$", "", w))
    keep = []
    for t in dict.fromkeys(cands):
        n = _nz(t)
        if len(n) < 2 or n in _STOP_TERMS or n in _ROLE_TERMS or re.search(r"\d", n) or n not in vocab:
            continue
        keep.append(n)
    return [t for t in keep if not any(t != o and t in o for o in keep)]   # 복합어에 담긴 단어는 뺀다


def approval_scope(q: str) -> dict:
    """{status: none|specific|ambiguous|unmatched, terms, groups:[{task, bands:[(band,대상,권자,협의)]}]}"""
    terms = question_terms(q)
    if not terms:
        return {"status": "none", "terms": [], "groups": []}
    groups: dict = {}
    for r in _approval_rules():
        key, band = _task_of(r)
        groups.setdefault(key, []).append((band, r.get("대상", ""), r.get("전결권자", ""), r.get("협의", "")))
    cover = {k: sum(1 for t in terms if t in _nz(k)) for k in groups}
    exact = [k for k, c in cover.items() if c == len(terms)]
    if len(exact) > 1:
        # 형제 업무(예: '물품구입 및 매각 > 구입' / '> 매각')는 경로 대부분이 같다 — 마지막 단계(leaf)에
        # 질문 업무어가 있는 쪽만 남긴다(amount_judge 형제 배제와 같은 원칙). 그래도 여럿이면 모호.
        leafy = [k for k in exact if any(t in _nz(k.rsplit(">", 1)[-1]) for t in terms)]
        if leafy:
            exact = leafy
    if len(exact) == 1:
        status, pick = "specific", exact
    elif exact:
        status, pick = "ambiguous", sorted(exact, key=len)[:6]
    else:
        # 후보: 업무어를 많이 담을수록, 흔치 않은 업무어(여러 업무에 다 있는 말이 아닌 것)를 담을수록 앞
        df = {t: sum(1 for k in groups if t in _nz(k)) or 1 for t in terms}
        weight = {k: sum(1.0 / df[t] for t in terms if t in _nz(k)) for k in groups}
        best = max(cover.values()) if cover else 0
        status = "unmatched"
        pick = sorted([k for k, c in cover.items() if c and c >= max(1, best - 1)],
                      key=lambda k: (-cover[k], -weight[k], len(k)))[:6] if best else []
    return {"status": status, "terms": terms,
            "groups": [{"task": k, "bands": groups[k]} for k in pick]}


def task_covers(task_path: str, terms) -> bool:
    """금액 판정 업무가 질문의 업무어를 모두 담는가(아니면 금액만 맞는 다른 업무일 수 있다)."""
    n = _nz(task_path)
    return all(t in n for t in terms or [])


def _band_text(bands) -> str:
    out = []
    for band, 대상, 권자, 협의 in bands:
        who = f"{권자}" + (f"(협의: {협의})" if 협의 else "")
        out.append(f"{band or '금액구간 없음'}{(' · 대상 ' + 대상) if 대상 else ''} → {who}")
    return "; ".join(dict.fromkeys(out))


CLARIFY_NOTE_TITLE = "ℹ️ **업무 확인 요청**"   # refusal_detect.NOTE_TITLES 등록 — 되묻기(전체 거절 아님)


def clarify_note(sources) -> str:
    """전결 업무 확인 블록(모호·불일치·업무 없음)이 근거에 있으면 결정적 되묻기 노트 — 후보 행은 approval.json 그대로.
    실측: 블록·검증 지시가 있어도 9B가 되묻지 않고 '확인되지 않습니다'로 끝냈다(2026-10-23 재현 2/2)."""
    for s in sources or []:
        sc = s.get("approval_scope_info")
        if not sc or sc.get("status") not in ("unmatched", "ambiguous", "none"):
            continue
        if sc.get("status") == "none":
            return (f"{CLARIFY_NOTE_TITLE}: 질문에 업무가 없어 금액만으로는 위임전결규정 별표의 전결권자를 정할 수 없습니다. "
                    "어느 업무(예: 물품 구입·업무추진비 집행 등)인지 알려 주시면 그 업무의 금액구간과 전결권자를 안내해 드릴게요.")
        terms = "·".join(f"「{t}」" for t in sc.get("terms") or [])
        lines = [f"{CLARIFY_NOTE_TITLE}: 질문하신 업무({terms})는 위임전결규정 별표에서 하나의 업무 행으로 특정되지 않습니다. "
                 "아래 중 어느 업무인지 알려 주시면 그 행의 전결권자를 안내해 드릴게요(업무명 · 금액구간 → 전결권자)."]
        lines += [f"- {g['task']} · {_band_text(g['bands'])}" for g in sc.get("groups") or []]
        return "\n".join(lines)
    return ""


def approval_scope_block(scope: dict, amount=None) -> str:
    """업무를 특정 못 하면(모호·불일치) 후보 행 + 되묻기 지시. 특정됐는데 금액구간이 없으면 그 사실. 그 밖엔 ''."""
    st = scope.get("status")
    terms = "·".join(f"「{t}」" for t in scope.get("terms") or [])
    amt = f"{amount:,}원" if isinstance(amount, int) else ""
    if st == "none" and amt:
        banded = list(dict.fromkeys(_task_of(r)[0].rsplit(">", 1)[-1].strip()
                                    for r in _approval_rules() if _task_of(r)[1]))[:6]
        return "\n".join([f"[전결 업무 확인 필요 — 위임전결규정 별표 대조(결정적)]",
                          f"· 질문에 업무가 없어 금액({amt})만으로는 전결권자를 정할 수 없다(금액구간은 업무마다 다르다).",
                          "· 금액구간이 있는 업무 예: " + " · ".join(banded),
                          "· 답변 방법: 어느 업무인지 사용자에게 되묻는 확인 질문을 할 것. 금액만 맞는 행으로 전결권자를 단정하지 말 것."])
    if st in ("ambiguous", "unmatched") and scope.get("groups"):
        head = ("이 업무어에 맞는 업무 행이 여러 개다" if st == "ambiguous"
                else "별표에 이 업무어를 모두 담은 업무 행이 없다")
        lines = [f"[전결 업무 확인 필요 — 위임전결규정 별표 대조(결정적)]",
                 f"· 질문의 업무어 {terms}: {head} → 업무를 특정할 수 없다.",
                 "· 비슷한 업무 행(업무명 · 금액구간 → 전결권자):"]
        lines += [f"  - {g['task']} · {_band_text(g['bands'])}" for g in scope["groups"]]
        if amt and not any(b[0] for g in scope["groups"] for b in g["bands"]):
            lines.append(f"· 위 후보 행에는 금액구간이 없어 질문 금액({amt})으로 전결권자를 정할 수 없다.")
        lines.append("· 답변 방법: 어느 업무인지 사용자에게 되묻는 확인 질문을 하고 위 후보를 보여 줄 것. "
                     "업무가 다른 행을 금액만 맞춰 끌어와 전결권자를 단정하지 말 것"
                     " (답의 일부만 미확인이면 그 항목만 '확인이 필요하다'고 밝힐 것).")
        return "\n".join(lines)
    if st == "specific" and amt:
        g = scope["groups"][0]
        if any(b[0] for b in g["bands"]):
            return "\n".join([f"[전결 업무 대조 — 위임전결규정 별표(결정적)]",
                              f"· 질문의 업무 행과 금액구간(업무명 · 금액구간 → 전결권자): {g['task']} · {_band_text(g['bands'])}",
                              f"· 질문 금액({amt})이 들어가는 금액구간의 전결권자를 같은 줄에서 읽을 것."])
        if not any(b[0] for b in g["bands"]):
            return "\n".join([f"[전결 업무 대조 — 위임전결규정 별표(결정적)]",
                              f"· 질문의 업무 행: {g['task']} · {_band_text(g['bands'])}",
                              f"· 이 업무 행에는 금액구간 구분이 없다 — 질문 금액({amt})에 따른 별도 전결권자는 표에 없다."])
    return ""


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
