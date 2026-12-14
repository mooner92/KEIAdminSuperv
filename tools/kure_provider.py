"""kure_provider.py — data05 규정 조회 결과를 호롱 근거 형식(doc, meta)으로 바꾼다.

검색 제공자 선택: `RAG_SEARCH_PROVIDER=legacy|kurev2`(기본 legacy). kurev2일 때 rag_core.retrieve의
**후보 단계(밀집·BM25·리랭커)만** 이 모듈의 결과로 바뀐다. 그 뒤의 삭제 조문 강등·별표/준용/정의어/
금액/절차/적용범위 자동첨부·표 손상 라벨·컨텍스트 상한·수치 게이트는 legacy와 같은 코드가 돈다.

2026-12-13 서버 교체: data05의 옛 KURE API(`/v1/regs/*`, 임베딩+리랭커, 그룹·경고·점수)가 내려가고
행정 지식 베이스(adminkb, 낱말 맞추기 BM25)로 바뀌었다. 바뀐 점과 여기서 하는 일:
  · 검색(`POST /v1/search`, kind="docs")은 그룹 없이 `units` 한 줄이고 가이드가 규정을 밀어낸다 →
    **근거(규정·상위법령)와 참고(업무가이드·대외업무·시스템설명·용어집)를 doc_kinds로 나눠 두 번** 부르고
    근거부터 번갈아 합친다(`KURE_SPLIT=0`이면 전체 1회). 전 유형을 쓴다(basis로 줄이지 않는다 — 2026-10-22 지시 유지).
  · `snippet`은 발췌다 → LLM이 읽을 전문은 `GET /v1/unit?id=`로 받는다(받지 못한 단락은 버린다 — 발췌를 전문처럼 쓰지 않음).
  · 확인필요·초안·번역·구판 숨김 구분과 경고가 **없다** → 숨김(구판·중복)은 104 `exclude.json`·`_backup`과 같은 범위로
    여기서 거른다(legacy 색인과 같은 규칙). 현행 확인 노트(`currency_note`)는 경고가 다시 오면 그대로 동작한다.
  · 점수·구간(char_start/end)·body_sha256이 없다 → 원문대조는 단락 전문이 104 볼트 같은 파일에 그대로 있는지로 하고,
    찾은 위치를 char_start/end로 채운다.
  · 문서 이름은 `4300_여비규정`처럼 번호가 붙어 온다 → 104 로컬 메타의 규정명(경로로 조회)을 쓰고, 없으면 번호 접두를 뗀다
    (출처 태그 `[규정명 제N조]`·전결표·효력 오버레이가 legacy와 같은 이름을 보게).
  · 별표는 번호로 조문 열람이 안 된다 → 목차(`/v1/toc`)에서 별표 단락을 찾아 `/v1/unit`으로 읽는다.

자료 범위:
  · 문서 유형은 버리지 않는다: srcs에 `kure_doc_type`을 싣고, 상위법령은 사내 규정과 섞지 않는다 — 상위법령 hit은
    사내 근거 좌석에서 빼고 legacy 상위 법령 레이어와 같은 라벨('상위 법령 — 사내 규정 아님')로 뒤에 붙인다.
매핑: 경로(path)·규정명·조문(label/heading)으로만 한다. ⛔ 옛 `horong.v1_chunk_ids`·옛 doc_id(`reg-…`)는 쓰지 않는다.
"""
from __future__ import annotations

import difflib
import json
from array import array
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import kure_client
import rag_core

POOL = int(os.environ.get("KURE_POOL", "10"))                 # 검색 1회(묶음당)에 받는 후보 수(1~20)
SPLIT = os.environ.get("KURE_SPLIT", "1") not in ("0", "", "false", "False")   # 근거·참고 두 번 부르기
UPLAW_MAX_RANK = int(os.environ.get("KURE_UPLAW_MAX_RANK", "8"))  # 이 순위 안의 상위법령만 레이어에 붙인다
UPLAW_FETCH = 3                                               # 상위법령 전문을 받는 최대 건수(rag_core UPLAW_TOPK 2 + 여유)
DOCS_TTL = float(os.environ.get("KURE_DOCS_TTL", "600"))     # 문서 목록 캐시(초)
VERIFY_PASSAGE = os.environ.get("KURE_VERIFY_PASSAGE", "1") not in ("0", "", "false", "False")
RERANK = os.environ.get("KURE_RERANK", "0") not in ("0", "", "false", "False")   # 후보를 로컬 리랭커로(rag_core)
# 긴 단락은 맞은 곳 둘레 원문 창으로(별표·별지 표는 자르지 않는다). 새 서버 단락은 가이드·시스템 문서가 2~3천 자라
# 근거 상한(RAG_CTX_MAX_CHARS 6500)에 2~3개밖에 못 들어간다(2026-12-13 실측 — 정답 단락이 후보 2~5위인데 상한에 밀림).
PASSAGE_MAX = int(os.environ.get("KURE_PASSAGE_MAX", "1200"))   # 0 = 자르지 않음
UNIT_WORKERS = 6                                              # 단락 전문 동시 요청 수
EXCLUDE_PATH = os.environ.get("KURE_EXCLUDE_PATH",
                              os.path.join(os.path.dirname(os.path.abspath(__file__)), "index", "exclude.json"))

# data05 문서 종류(doc_kind) → 호롱 type.
TYPE_MAP = {
    "규정": "regulation",
    "상위법령": "uplaw",
    "업무가이드": "guide",
    "대외업무": "guide",
    "시스템설명": "system",
    "용어집": "term",
}
BASIS_KINDS = ["규정", "상위법령"]
REF_KINDS = ["업무가이드", "대외업무", "시스템설명", "용어집"]
# 같은 이름이 여러 종류에 있으면(예: 위임전결규정 = 규정 + 용어집) 이 순서로 고른다.
TYPE_PRIORITY = ["규정", "상위법령", "업무가이드", "대외업무", "시스템설명", "용어집"]
# 블록 머리 표지 — 경고 코드 → 라벨. 새 서버는 경고를 주지 않는다(원문 불일치만 호롱이 붙인다).
# 옛 코드는 경고가 다시 오면 쓰도록 남겨 둔다.
WARN_LABEL = {
    "NEED_MANUAL_CHECK": "현행 여부 확인필요 문서",
    "DRAFT_MARKER": "초안·(안) 표지 문서",
    "TRANSLATION": "번역본 — 국문 원문 우선",
    "BACKUP_MARKER": "백업·구판 표지 문서",
    "HIDDEN_OLD_VERSION": "구판·중복 문서",
    "EDITOR_OUTDATED_NOTE": "편집 메모에 개정·구판 언급",
    "PASSAGE_HASH_MISMATCH": "data05 원문과 104 볼트 불일치",
}
# 답변에 '현행 여부 확인' 노트를 붙이는 경고(현행 근거로 단정하면 안 되는 표지)
CURRENCY_WARNS = ("NEED_MANUAL_CHECK", "DRAFT_MARKER", "TRANSLATION", "BACKUP_MARKER", "HIDDEN_OLD_VERSION")
CURRENCY_NOTE_TITLE = "⚠️ **현행 여부 확인**"   # refusal_detect.NOTE_TITLES에 등록(꼬리 노트 규약)

_lock = threading.Lock()
_cache: dict = {}
STATS = {"search": 0, "search_ms": 0, "errors": 0, "fallbacks": 0, "auth_errors": 0, "last_error": "",
         "last_error_kind": "", "last_error_at": 0.0, "last_ok_at": 0.0, "release_id": ""}


def note_failure(kind: str, msg: str):
    """검색 실패 기록(rag_core가 legacy로 강등할 때). 메시지는 상태·사유만(본문·키 없음)."""
    STATS["errors"] += 1
    STATS["fallbacks"] += 1
    if kind == "auth":
        STATS["auth_errors"] += 1
    STATS["last_error"] = (msg or "")[:200]
    STATS["last_error_kind"] = kind
    STATS["last_error_at"] = time.time()


def health_state() -> str:
    """/health용: 마지막 사건이 실패면 그 종류. 인증·권한·설정 오류는 성공이 올 때까지 'degraded'로 남긴다."""
    if STATS["last_error_at"] and STATS["last_error_at"] >= STATS["last_ok_at"]:
        return STATS["last_error_kind"] or "error"
    return "ok"


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def reset():
    """캐시 초기화(rag_core.reload — 재색인·볼트 갱신 후 로컬 메타·원문·문서 목록·제외 목록·문서 구조를 다시 읽게)."""
    with _lock:
        _cache.clear()


# ── 조 라벨 정규화(호롱 규약: '제N조'·'제N조의M'·'별표 N'·'별지 제N호'·'부칙'·머리말='') ──
_ART_LABEL = re.compile(r"^제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")
_ANNEX_LABEL = re.compile(r"^별\s*표\s*(\d+(?:\s*의\s*\d+)?)?")
_FORM_LABEL = re.compile(r"^별\s*지\s*(?:제\s*)?(\d+)\s*호(?:\s*의\s*(\d+))?")
_BUCHIK_LABEL = re.compile(r"^부\s*칙\s*(<[^>]*>)?")


def article_label(no) -> str:
    """'33' → '제33조', '17의5' → '제17조의5'. 해석 불가면 ''."""
    m = re.fullmatch(r"(\d+)(?:의(\d+))?", re.sub(r"\s+", "", str(no or "")))
    if not m:
        return ""
    return f"제{m.group(1)}조" + (f"의{m.group(2)}" if m.group(2) else "")


def jo_of(label: str, kind: str | None = None, article_no=None, annex_no=None, doc_name: str = "",
          regulation_like: bool = True) -> tuple[str, str]:
    """(kind, 조) — kind는 article|annex|form|buchik|preamble|section|heading.
    data05 hit에는 kind가 없어 라벨·번호로 추론하고, toc/조문 unit은 kind를 그대로 쓴다."""
    label = (label or "").strip()
    if not regulation_like:            # 가이드·시스템·용어: 헤딩 라벨 그대로(문서 제목 = 머리 청크 → '')
        return "heading", ("" if not label or label == (doc_name or "").strip() else label)
    if kind == "buchik" or (kind is None and _BUCHIK_LABEL.match(label)):
        m = _BUCHIK_LABEL.match(label)
        tail = (m.group(1) or "").strip() if m else ""
        return "buchik", ("부칙 " + tail).strip()
    annex_m = _ANNEX_LABEL.match(label)
    if kind == "annex" or (kind is None and (annex_no or annex_m)):
        no = annex_no or (annex_m.group(1) if annex_m else "")
        no = re.sub(r"\s+", "", str(no or ""))
        return "annex", (f"별표 {no}" if no else "별표")
    form_m = _FORM_LABEL.match(label)
    if kind == "form" or (kind is None and form_m):
        if form_m:
            return "form", f"별지 제{form_m.group(1)}호" + (f"의{form_m.group(2)}" if form_m.group(2) else "")
        return "form", label
    if kind == "preamble" or (kind is None and label == "머리말"):
        return "preamble", ""
    art_m = _ART_LABEL.match(label)
    if kind == "article" or (kind is None and (article_no or art_m)):
        jo = article_label(article_no) if article_no else ""
        if not jo and art_m:
            jo = f"제{art_m.group(1)}조" + (f"의{art_m.group(2)}" if art_m.group(2) else "")
        return "article", jo or label
    return (kind or "section"), label


# ── 104 로컬 메타(규정명·분류·검수상태·적용강도·reg_refs·refs) — 경로·조문으로 조회 ──
def _local_meta():
    if "local" not in _cache:
        with _lock:
            if "local" not in _cache:
                by_path, by_jo = {}, {}
                cols = []
                try:
                    cols.append(rag_core.backend()[1])
                except Exception as e:  # noqa: BLE001
                    print(f"[kurev2] ⚠ 로컬 메타(kei_regs) 조회 실패: {type(e).__name__}")
                try:
                    u = rag_core._uplaw_col()
                    if u is not None:
                        cols.append(u)
                except Exception:  # noqa: BLE001
                    pass
                for col in cols:
                    try:
                        metas = col.get(include=["metadatas"])["metadatas"]
                    except Exception:  # noqa: BLE001
                        continue
                    for m in metas:
                        p = nfc(m.get("path") or "")
                        if not p or rag_core._is_backup_path(p):   # 구판 백업 메타는 보강 근거로 쓰지 않음
                            continue
                        if p not in by_path:
                            by_path[p] = {k: m.get(k) for k in ("규정명", "분류", "검수상태", "규정번호", "개정일", "적용강도")
                                          if m.get(k) not in (None, "")}
                        jo = rag_core._jo_key(m.get("조") or "")
                        key = (p, jo)
                        if jo and key not in by_jo:      # 첫 청크(본문 조문 — 부칙 '제1조'보다 앞)
                            by_jo[key] = {k: m.get(k) for k in ("reg_refs", "refs", "별표")
                                          if m.get(k) not in (None, "")}
                _cache["local"] = (by_path, by_jo)
    return _cache["local"]


def _excluded() -> set:
    """104 색인 제외 목록(exclude.json, 파일 stem) — 구판·중복(`_2`) 등. legacy 색인(02)과 같은 범위."""
    if "exclude" not in _cache:
        try:
            with open(EXCLUDE_PATH, encoding="utf-8") as f:
                _cache["exclude"] = {nfc(x) for x in json.load(f).get("excluded", [])}
        except (OSError, ValueError):
            _cache["exclude"] = set()
    return _cache["exclude"]


def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(nfc(path)))[0]


def hidden(path: str) -> bool:
    """legacy 색인에서 빠지는 문서(구판 백업 `_backup`·exclude.json)면 True — 근거로 쓰지 않는다."""
    p = nfc(path)
    return (not p) or rag_core._is_backup_path(p) or _stem(p) in _excluded() or "_templates" in p.split("/")


_NUM_PREFIX = re.compile(r"^\d{3,5}_")


def doc_name(title: str, path: str) -> str:
    """호롱 규정명: 104 로컬 메타(경로) → 없으면 data05 제목에서 번호 접두를 뗀다('4300_여비규정' → '여비규정')."""
    by_path, _ = _local_meta()
    name = (by_path.get(nfc(path), {}) or {}).get("규정명")
    if name:
        return str(name).strip()
    t = nfc(title or "").strip() or _stem(path)
    return _NUM_PREFIX.sub("", t)


def _derived_class(path: str) -> str:
    parts = path.split("/")
    return parts[1] if len(parts) > 2 else ""


# ── 원문 대조(단락 전문이 104 볼트 같은 파일에 그대로 있는지) ──
def _vault_text(path: str):
    vault = os.environ.get("VAULT_DIR", "")
    if not vault:
        return None
    key = f"txt::{path}"
    if key not in _cache:
        fp = os.path.join(vault, path)
        try:
            with open(fp, encoding="utf-8") as f:
                _cache[key] = nfc(f.read())
        except OSError:
            _cache[key] = None
    return _cache[key]


def _squash(t: str):
    """공백을 뺀 문자열과 원래 위치(array — 큰 볼트 파일도 4바이트/글자)."""
    idx = array("I", (i for i, ch in enumerate(t) if not ch.isspace()))
    return "".join(t[i] for i in idx), idx


def locate(path: str, text: str) -> tuple[str, int | None, int | None]:
    """('일치'|'불일치'|'미확인', char_start, char_end). 그대로 있으면 일치, 공백만 다르면 일치(위치는 공백 무시로 찾음)."""
    if not VERIFY_PASSAGE or not text:
        return "미확인", None, None
    t = _vault_text(nfc(path))
    if t is None:
        return "미확인", None, None
    body = nfc(text).strip()
    i = t.find(body)
    if i >= 0:
        return "일치", i, i + len(body)
    key = f"sq::{path}"
    if key not in _cache:
        _cache[key] = _squash(t)
    st, idx = _cache[key]
    sb = re.sub(r"\s+", "", body)
    j = st.find(sb) if sb else -1
    if j >= 0:
        return "일치", idx[j], idx[j + len(sb) - 1] + 1
    return "불일치", None, None


# ── 단락 → 호롱 메타 ──
_ANNEX_TEXT = re.compile(r"^\s*[\[［【<〈]?\s*(별\s*표\s*\d+(?:\s*의\s*\d+)?|별\s*표)\s*[\]］】>〉]?")
_FORM_TEXT = re.compile(r"^\s*[\[［【<〈]?\s*(별\s*지\s*(?:제\s*)?\d+\s*호(?:\s*의\s*\d+)?)")


def unit_jo(label, heading, text, name: str, regulation_like: bool) -> tuple[str, str]:
    """data05 단락(label=조문 번호|null, heading=소속 제목) → (kind, 조). 부칙 단락은 같은 번호(제1조…)가 다시 나오므로
    heading이 부칙이면 '부칙 <날짜>'로 둔다(본문 제N조로 둔갑하지 않게)."""
    label, heading = (label or "").strip(), (heading or "").strip()
    first = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    if not regulation_like:
        return jo_of(heading or label, None, doc_name=name, regulation_like=False)
    hb = _BUCHIK_LABEL.match(re.sub(r"^#+\s*", "", heading))
    if hb:
        return jo_of(heading, "buchik")
    if label:
        return jo_of(label, None, doc_name=name)
    for cand in (re.sub(r"^#+\s*", "", heading), first):
        m = _ANNEX_TEXT.match(cand)
        if m:
            return jo_of(re.sub(r"\s+", " ", m.group(1)), "annex" if "표" in m.group(1) else None,
                         annex_no=(re.search(r"\d+(?:\s*의\s*\d+)?", m.group(1)) or [None])[0])
        m = _FORM_TEXT.match(cand)
        if m:
            return jo_of(re.sub(r"\s+", " ", m.group(1)), "form")
    if not heading or heading == name or _NUM_PREFIX.sub("", heading) == name:
        return "preamble", ""
    return "section", heading


INTERNAL = "내부기준(규정번호 없음)"   # 옛 서버의 자료 유형 — 새 서버는 '규정'에 합쳤다(제목에 번호 접두가 없는 28건, 2026-12-13)


def shown_type(dtype: str, title: str) -> str:
    """새 서버 doc_kind → 호롱이 보이는 자료 유형. 번호 없는 '규정'은 옛 이름 그대로 내부기준으로 표시만 한다
    (⛔ 무효 취급 아님 — 근거(regulation)로 쓰되 블록 머리에 '내부기준 — 규정번호 없음' 표지)."""
    t = nfc(title or "").strip()
    return INTERNAL if dtype == "규정" and t and not _NUM_PREFIX.match(t) else dtype


def unit_meta(name: str, path: str, dtype: str, unit: dict, text: str, doc_id: str = "",
              rank: int | None = None, lane: str = "", jo: tuple | None = None, title: str = "") -> dict:
    """data05 단락 + 전문 → 호롱 청크 메타(검색·조문 열람 공용). jo=(kind, 조)를 주면(문서 구조로 정한 부칙·별표·별지) 그것을 쓴다."""
    htype = TYPE_MAP.get(dtype, "guide")
    path = nfc(path)
    kind, jo = jo or unit_jo(unit.get("label"), unit.get("heading"), text, name, htype in ("regulation", "uplaw"))
    by_path, by_jo = _local_meta()
    base = by_path.get(path, {})
    extra = by_jo.get((path, rag_core._jo_key(jo)), {}) if jo else {}
    check, cs, ce = locate(path, text)
    warns = ["PASSAGE_HASH_MISMATCH"] if check == "불일치" else []
    return {
        "규정명": name, "조": jo, "path": path, "type": htype,
        "분류": base.get("분류") or _derived_class(path),
        "검수상태": base.get("검수상태", ""), "적용강도": base.get("적용강도", ""),
        "reg_refs": extra.get("reg_refs", ""), "refs": extra.get("refs", ""),
        "별표": "Y" if kind in ("annex", "form") else "", "부분": "",
        # data05 고유(출처 추적)
        "kure_kind": kind, "kure_doc_type": shown_type(dtype, title), "kure_warnings": warns,
        "basis_eligible": None,   # 새 서버에 없음(옛 basis 그룹)
        "kure_doc_id": doc_id or unit.get("doc_id") or "", "kure_chunk_id": unit.get("id") or "",
        "kure_rank": rank, "kure_score": None, "kure_lane": lane,
        "kure_label": unit.get("label") or unit.get("heading") or "",
        "char_start": cs, "char_end": ce, "원문대조": check,
    }


def to_entry(unit: dict, text: str, rank: int | None = None, lane: str = "", st=None):
    """검색 단락 + 전문 → ('kure:<unit id>', 전문, 메타). 모르는 종류·숨김 문서·빈 전문이면 None(fail-closed).
    st(문서 구조)가 있으면 부칙·별표·별지 구간을 snippet 위치로 정한다."""
    dtype = unit.get("doc_kind") or ""
    path = nfc(unit.get("path") or "")
    if dtype not in TYPE_MAP or hidden(path) or not (text or "").strip() or not unit.get("id"):
        return None
    name = doc_name(unit.get("doc") or "", path)
    jo = struct_jo(st, unit, name, unit.get("snippet") or "")
    if not (jo and jo[0] in ("annex", "form")):   # 표(별표·별지)는 자르지 않는다 — 머리글 없는 표 행은 수치 오독 위험
        text = passage_window(text, _snippet_pos(text, unit.get("snippet") or ""))
    meta = unit_meta(name, path, dtype, unit, _plain(text), rank=rank, lane=lane, jo=jo, title=unit.get("doc") or "")
    return f"kure:{unit['id']}", text, meta


def label_extra(meta: dict) -> str:
    """근거 블록 머리에 붙일 유형·경고 표지(legacy 메타에는 kure_* 키가 없어 항상 '')."""
    if not meta or "kure_doc_type" not in meta:
        return ""
    tags = []
    if meta.get("kure_doc_type") == "내부기준(규정번호 없음)":
        tags.append("내부기준 — 규정번호 없음")
    for code in meta.get("kure_warnings") or []:
        if code in WARN_LABEL and WARN_LABEL[code] not in tags:
            tags.append(WARN_LABEL[code])
    return (" (" + " · ".join(tags) + ")") if tags else ""


def src_extra(meta: dict) -> dict:
    """srcs 항목에 얹을 data05 필드(UI·평가·노트용). legacy 메타면 {}."""
    if not meta or "kure_doc_type" not in meta:
        return {}
    return {"provider": "kurev2", "path": meta.get("path", ""),
            "kure_doc_type": meta.get("kure_doc_type"), "kure_warnings": list(meta.get("kure_warnings") or []),
            "basis_eligible": meta.get("basis_eligible"), "kure_doc_id": meta.get("kure_doc_id"),
            "kure_chunk_id": meta.get("kure_chunk_id"), "kure_rank": meta.get("kure_rank"),
            "kure_score": meta.get("kure_score"), "부분": meta.get("부분", ""),
            "char_start": meta.get("char_start"), "char_end": meta.get("char_end"),
            "원문대조": meta.get("원문대조", "미확인")}


def uplaw_source(path: str) -> str:
    p = nfc(path)
    if p.startswith("25_상위법령/NRC/"):
        return "경제·인문사회연구회"
    if p.startswith("25_상위법령/법령/"):
        return "국가 법령"
    return "상위 규범"


# ── 문서 구조(부칙·별표·별지 구간) ──
# 새 서버는 마크다운 제목(##)과 조문 머리에서만 단락을 끊는다. 원문의 '부 칙 <날짜>'·'[별표 N] <개정…>'·'(별표)'·
# '[별지 제N호서식]' 줄은 제목이 아니라서 **앞 단락 끝(또는 중간)**에 붙어 오고, 그 뒤 단락은 label을 이어받는다
# (위임전결규정 별표 표 단락 11개가 모두 '제2조', 부칙 조문이 본문과 같은 '제1조'). 그래서 규정·상위법령은 문서 전체
# 단락을 차례로 읽어 표지 줄을 따라 구간(본문·부칙·별표·별지)을 매기고, 단락의 조 라벨을 그 구간으로 정한다.
# ⛔ 부칙 조문이 본문 제N조로, 별표 표 행이 제2조로 둔갑하지 않게(효력 오버레이·적용범위 앵커·출처 표기).
STRUCT_TTL = float(os.environ.get("KURE_STRUCT_TTL", "3600"))   # 문서 구조 캐시(초)
STRUCT_MAX_UNITS = 600                                          # 이보다 큰 문서는 구조를 매기지 않는다(단락 라벨로)
_MARK_TRIM = re.compile(r"^[\s#>*]+|[\s*]+$")
_M_BUCHIK = re.compile(r"^부\s*칙\s*(<[^>]*>)?$")
_M_ANNEX = re.compile(r"^(?:[\[(（<〈【]\s*별\s*표\s*(\d+(?:\s*의\s*\d+)?)?\s*[\])）>〉】]|별\s*표\s*(\d+(?:\s*의\s*\d+)?)$)")
_M_FORM = re.compile(r"^[\[(（<〈【]\s*별\s*지\s*(?:제\s*)?(\d+)\s*호(?:\s*서식)?(?:\s*의\s*(\d+))?[^\])）>〉】]*[\])）>〉】]")
BODY = ("body", "")


def marker(line: str):
    """표지 줄 → ('buchik', '부칙 <날짜>') | ('annex', '별표 N') | ('form', '별지 제N호') | None."""
    s = _MARK_TRIM.sub("", line or "")
    if not s:
        return None   # 길이는 보지 않는다 — '(별표) <개정 ’98.12.30, …>'처럼 개정 이력이 긴 표지 줄이 있다(표지는 줄 머리로만 판정)
    m = _M_BUCHIK.match(s)
    if m:
        date = re.sub(r"\s+", " ", (m.group(1) or "").strip())
        date = re.sub(r"<\s*", "<", re.sub(r"\s*>", ">", date))
        return ("buchik", ("부칙 " + date).strip())
    m = _M_ANNEX.match(s)
    if m:
        no = re.sub(r"\s+", "", m.group(1) or m.group(2) or "")
        return ("annex", f"별표 {no}" if no else "별표")
    m = _M_FORM.match(s)
    if m:
        return ("form", f"별지 제{m.group(1)}호" + (f"의{m.group(2)}" if m.group(2) else ""))
    return None


def _segments(text: str, start_state, start_gid: int, heading_mark=None, next_gid=None) -> list:
    """단락 전문 → [[시작 위치, 상태, 묶음 번호], …] (상태 = BODY | 표지). 표지 줄 하나가 묶음 하나다(날짜 없는 '부 칙'이
    여러 번 나와도 각각 다른 묶음). heading_mark는 제목 자체가 표지일 때(위치 0). next_gid() = 새 묶음 번호."""
    segs = [[0, heading_mark or start_state, next_gid() if heading_mark else start_gid]]
    off = 0
    for line in (text or "").splitlines(keepends=True):
        mk = marker(line)
        if mk:
            if segs[-1][0] == off:
                segs[-1][1:] = [mk, next_gid()]
            else:
                segs.append([off, mk, next_gid()])
        off += len(line)
    return segs


def structure(doc_id: str):
    """{'units': 목차 단락들, 'texts': {id: 전문}, 'segs': {id: [[위치, 상태]…]}} | None(목차 없음·너무 큼). 캐시."""
    key = f"struct::{doc_id}"
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < STRUCT_TTL:
        return hit[1]
    status, body = kure_client.client().toc(doc_id)
    units = _units(body) if status == 200 else []
    if not units or len(units) > STRUCT_MAX_UNITS:
        return None
    texts = fetch_texts([u.get("id") for u in units])
    state, gid, prev_head, segs = BODY, 0, None, {}
    counter = iter(range(1, 10 ** 6))
    for u in units:
        head = re.sub(r"^#+\s*", "", (u.get("heading") or "").strip())
        hm = marker(head) if head and head != prev_head else None   # 제목이 바뀐 단락에서만(제목은 다음 제목까지 이어진다)
        prev_head = head
        s = _segments(texts.get(u.get("id")) or "", state, gid, hm, lambda: next(counter))
        segs[u.get("id")] = s
        state, gid = s[-1][1], s[-1][2]
    st = {"units": units, "texts": texts, "segs": segs}
    with _lock:
        _cache[key] = (now, st)
    return st


def _seg_at(segs: list, pos, text: str = "") -> tuple:
    if pos is None:   # 위치를 모르면 내용이 가장 긴 구간(표지 줄 자체는 빼고 셈 · 같으면 앞 구간)
        def content(i):
            a = segs[i][0]
            b = segs[i + 1][0] if i + 1 < len(segs) else len(text)
            if i > 0:   # 표지로 시작한 구간 — 첫 줄(표지)은 내용이 아니다
                nl = text.find("\n", a, b)
                a = b if nl < 0 else nl + 1
            return (len(text[a:b].strip()), -i)
        return segs[max(range(len(segs)), key=content)][1]
    cur = segs[0][1]
    for off, stv, _ in segs:
        if off <= pos:
            cur = stv
    return cur


def _snippet_pos(text: str, snippet: str):
    core = re.sub(r"^[\s…]+|[\s…]+$", "", snippet or "")
    for probe in (core, core[:60], core[-60:]):
        if len(probe) >= 8:
            i = (text or "").find(probe)
            if i >= 0:
                return i
    return None


def structures(doc_ids) -> dict:
    """{doc_id: 구조|None} — 여러 문서를 병렬로(캐시된 것은 바로)."""
    ids = [d for d in dict.fromkeys(doc_ids) if d]
    if not ids:
        return {}
    with ThreadPoolExecutor(max_workers=min(3, len(ids))) as ex:
        return dict(zip(ids, ex.map(structure, ids)))


def _plain(text: str) -> str:
    """창 표지 줄을 뗀 원문 조각(원문 대조용)."""
    return re.sub(r"^…\(앞 생략\)\n|\n…\(이하 생략 — 전문은 조문 열람\)$", "", text)


def passage_window(text: str, pos, maxc: int = 0) -> str:
    """원문 그대로의 창 — 줄 단위로 맞은 곳(pos, 모르면 앞)을 앞쪽 1/3 지점에 두고 maxc자 안에서 자른다.
    잘린 쪽에는 '…(앞 생략)'·'…(이하 생략 — 전문은 조문 열람)' 줄을 붙인다(원문 문장은 고치지 않는다)."""
    maxc = PASSAGE_MAX if not maxc else maxc
    if maxc <= 0 or len(text) <= maxc:
        return text
    starts = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n" and i + 1 < len(text)]
    want = max(0, (pos or 0) - maxc // 3)
    a = max([x for x in starts if x <= want] or [0])
    ends = [x for x in starts if a < x <= a + maxc]
    b = ends[-1] if ends else min(len(text), a + maxc)
    if b - a < maxc // 2:   # 아주 긴 한 줄 — 글자 단위로
        b = min(len(text), a + maxc)
    out = text[a:b].strip("\n")
    if a > 0:
        out = "…(앞 생략)\n" + out
    if b < len(text):
        out += "\n…(이하 생략 — 전문은 조문 열람)"
    return out


def struct_jo(st, unit: dict, name: str, snippet: str = ""):
    """구조로 정한 (kind, 조) — 본문 구간이면 None(단락 label·heading으로 정한다)."""
    if not st or unit.get("id") not in st["segs"]:
        return None
    text = st["texts"].get(unit.get("id")) or ""
    state = _seg_at(st["segs"][unit["id"]], _snippet_pos(text, snippet) if snippet else None, text)
    return None if state == BODY else state


# ── 검색 ──
def _units(body: dict) -> list:
    return [u for u in (body or {}).get("units") or [] if isinstance(u, dict)]


def _interleave(a: list, b: list) -> list:
    out = []
    for i in range(max(len(a), len(b))):
        out += a[i:i + 1] + b[i:i + 1]
    return out


def fetch_texts(ids: list) -> dict:
    """단락 전문 {id: text} — 없는 단락(404)은 빠진다. 접속·인증 오류는 그대로 올린다(검색 전체가 legacy로 강등)."""
    c = kure_client.client()
    ids = list(dict.fromkeys(i for i in ids if i))

    def one(uid):
        status, body = c.unit(uid)
        return uid, (body.get("text") if status == 200 else None)

    if not ids:
        return {}
    with ThreadPoolExecutor(max_workers=min(UNIT_WORKERS, len(ids))) as ex:
        return {uid: t for uid, t in ex.map(one, ids) if t}


def search(query: str, k: int, pool: int = POOL) -> dict:
    """{'order': 사내 근거 id(순위순), 'uplaw': 상위법령 id(순위 게이트 통과), 'entries': {id: (doc, meta)}}.

    SPLIT(기본): 근거(규정·상위법령)와 참고(가이드·대외업무·시스템·용어)를 따로 검색해 근거부터 번갈아 합친다 —
    새 서버는 낱말 맞추기(BM25)라 전체를 한 번에 찾으면 가이드가 규정을 밀어낸다(여비 정산 기한: 전체 3위 밖 → 근거만 3위).
    상위법령은 근거 검색 순위가 UPLAW_MAX_RANK 안인 것만 레이어로 보낸다(사내 근거 좌석에는 넣지 않는다).
    """
    t0 = time.monotonic()
    c = kure_client.client()
    pool = max(1, min(int(pool), 20))
    if SPLIT:
        basis = _units(c.search(query, limit=pool, doc_kinds=BASIS_KINDS))
        ref = _units(c.search(query, limit=pool, doc_kinds=REF_KINDS))
        lanes = [("basis", basis), ("ref", ref)]
    else:
        basis = _units(c.search(query, limit=pool))
        ref = []
        lanes = [("all", basis)]
    rank_of = {}
    for lane, units in lanes:
        for r, u in enumerate(units, 1):
            rank_of.setdefault(u.get("id"), (r, lane))
    inhouse_b = [u for u in basis if u.get("doc_kind") != "상위법령"]
    uplaw_u = [u for u in basis if u.get("doc_kind") == "상위법령"
               and rank_of.get(u.get("id"), (99, ""))[0] <= UPLAW_MAX_RANK][:UPLAW_FETCH]
    inhouse_r = [u for u in ref if u.get("doc_kind") != "상위법령"]
    merged = _interleave(inhouse_b, inhouse_r) if SPLIT else inhouse_b
    merged = [u for u in merged if u.get("doc_kind") in TYPE_MAP and not hidden(u.get("path") or "")][:pool]
    uplaw_u = [u for u in uplaw_u if not hidden(u.get("path") or "")]
    structs = structures({u.get("doc_id") for u in merged + uplaw_u
                          if TYPE_MAP.get(u.get("doc_kind")) in ("regulation", "uplaw") and u.get("doc_id")})
    texts = {}
    for st in structs.values():
        if st:
            texts.update(st["texts"])
    texts.update(fetch_texts([u.get("id") for u in merged + uplaw_u if u.get("id") not in texts]))
    entries, order, uplaw = {}, [], []
    for dest, units in ((order, merged), (uplaw, uplaw_u)):
        for u in units:
            r, lane = rank_of.get(u.get("id"), (None, ""))
            e = to_entry(u, texts.get(u.get("id")) or "", rank=r, lane=lane, st=structs.get(u.get("doc_id")))
            if not e or e[0] in entries:
                continue
            entries[e[0]] = (e[1], e[2])
            dest.append(e[0])
    STATS["search"] += 1
    STATS["search_ms"] += int((time.monotonic() - t0) * 1000)
    STATS["last_ok_at"] = time.time()
    return {"order": order, "uplaw": uplaw, "entries": entries, "release_id": "", "request_id": ""}


# ── 문서 목록·목차·조문(에이전트 도구) ──
def docs_index() -> list:
    """[{doc_id, name, title, doc_type, path, articles}] — 숨김 문서·모르는 종류는 뺀다."""
    now = time.monotonic()
    hit = _cache.get("docs")
    if hit and now - hit[0] < DOCS_TTL:
        return hit[1]
    with _lock:
        hit = _cache.get("docs")
        if hit and now - hit[0] < DOCS_TTL:
            return hit[1]
        raw = kure_client.client().docs().get("docs") or []
    docs = []
    for d in raw:
        kind, path = d.get("kind") or "", nfc(d.get("path") or "")
        if kind not in TYPE_MAP or hidden(path):
            continue
        docs.append({"doc_id": d.get("id") or "", "name": doc_name(d.get("title") or "", path),
                     "title": d.get("title") or "", "doc_type": kind, "path": path,
                     "articles": d.get("articles") or 0})
    with _lock:
        _cache["docs"] = (now, docs)
    return docs


def _norm(s: str) -> str:
    return re.sub(r"[\s「」『』\[\]()（）·･ㆍ_-]", "", s or "")


def resolve_doc(q: str):
    """규정명 관대 매칭(agent_core.resolve_name과 같은 순서: 정확 → 정규화 → 포함 → 유사 후보).
    같은 이름이 여러 유형이면 TYPE_PRIORITY 순. 반환 (doc 요약 | None, 유사 후보 이름들)."""
    docs = docs_index()
    rank = lambda d: TYPE_PRIORITY.index(d["doc_type"]) if d.get("doc_type") in TYPE_PRIORITY else 99  # noqa: E731
    q = (q or "").strip()
    for pick in ([d for d in docs if d.get("name") == q],
                 [d for d in docs if _norm(d.get("name")) == _norm(q)]):
        if pick:
            return sorted(pick, key=rank)[0], []
    nq = _norm(q)
    contain = [d for d in docs if nq and (nq in _norm(d.get("name")) or _norm(d.get("name")) in nq)]
    if contain:
        return sorted(contain, key=lambda d: (abs(len(_norm(d["name"])) - len(nq)), rank(d)))[0], []
    names = sorted({d.get("name") for d in docs if d.get("name")})
    return None, difflib.get_close_matches(q, names, n=5, cutoff=0.3)


def ref_of(article: str) -> str:
    """에이전트 입력 '제 16 조'·'16조'·'제4조의2'·'별표 2' → data05 ref('제16조'·'제4조의2'·'별표 2')."""
    s = re.sub(r"\s+", "", (article or "").strip().strip("[]"))
    s = re.sub(r"^(\d+)조", r"제\1조", s)
    m = re.fullmatch(r"부칙(<[^>]*>)?", s)
    if m:   # '부칙 <2025. 3. 24.>' — 날짜 안 공백은 목차 표기('<2025. 3. 24.>')로 맞춘다
        d = re.sub(r"\.(?=\d)", ". ", m.group(1) or "")
        return f"부칙 {d}".strip()
    m = re.fullmatch(r"별표(\d+(?:의\d+)?)?", s)
    if m:
        return f"별표 {m.group(1)}" if m.group(1) else "별표"
    m = re.fullmatch(r"별지(?:제)?(\d+)호(?:서식)?(?:의(\d+))?", s)
    if m:
        return f"별지 제{m.group(1)}호" + (f"의{m.group(2)}" if m.group(2) else "")
    return s


def _annex_slices(doc: dict, ref: str) -> tuple[list, tuple | None]:
    """문서 구조에서 별표·별지·부칙 구간(ref='별표 N'|'별표'|'별지 제N호'|'부칙'|'부칙 <날짜>')의 원문 조각 [(단락, 조각)…]과
    그 구간. 번호 없는 별표 하나뿐인 문서(위임전결규정 '(별표)')는 '별표 N'으로 물어도 그 별표를 준다.
    날짜 없는 '부칙'은 문서 순서상 마지막(가장 늦게 붙은) 부칙 — 조각 첫 줄이 원문의 '부 칙 <날짜>' 줄이라 어느 부칙인지 보인다."""
    st = structure(doc["doc_id"])
    if not st:
        return [], None
    groups = []   # [(묶음 번호, 상태)] 문서 순서
    for u in st["units"]:
        for _, stv, g in st["segs"].get(u.get("id")) or []:
            if stv != BODY and (g, stv) not in groups:
                groups.append((g, stv))
    want = re.sub(r"\s+", "", ref)
    if want == "부칙":   # 날짜 없이 '부칙' — 문서 순서상 마지막 부칙(날짜 없는 '부 칙' 표지도 여럿일 수 있어 이름으로 고르지 않는다)
        last = [(g, m) for g, m in groups if m[0] == "buchik"][-1:]
        gids, pick = [g for g, _ in last], (last[0][1] if last else None)
    else:
        gids = [g for g, m in groups if re.sub(r"\s+", "", m[1]) == want][:1]   # 같은 표지가 또 나오면 첫 묶음
        pick = next((m for g, m in groups if g in gids), None)
    annexes = {m for _, m in groups if m[0] == "annex"}
    if not gids and want.startswith("별표") and annexes == {("annex", "별표")}:
        gids = [g for g, m in groups if m == ("annex", "별표")]
        pick = ("annex", "별표")
    if not gids:
        return [], None
    out = []
    for u in st["units"]:
        text = st["texts"].get(u.get("id")) or ""
        segs = st["segs"].get(u.get("id")) or []
        for i, (off, stv, g) in enumerate(segs):
            if g in gids and stv != BODY:
                end = segs[i + 1][0] if i + 1 < len(segs) else len(text)
                piece = text[off:end].strip("\n")
                if piece.strip():
                    out.append((u, piece))
    return out, pick


def article(regulation: str, article_ref: str, max_chars: int):
    """조문 전문 열람 → {'name', 'text', 'meta'} | {'error': 사용자용 안내}."""
    doc, near = resolve_doc(regulation)
    if not doc:
        return {"error": f"규정명 '{regulation}'을(를) 찾지 못했습니다."
                         + (f" 비슷한 이름: {', '.join(near)}" if near else "")}
    ref = ref_of(article_ref)
    miss = {"error": f"[{doc['name']}]에서 '{article_ref}'을(를) 찾지 못했습니다. list_articles로 목차를 확인하세요."}
    if ref.startswith(("별표", "별지", "부칙")):   # 별표·별지·부칙은 번호로 조문 열람이 안 된다 — 문서 구조에서 그 구간 원문을 모은다
        pieces, pick = _annex_slices(doc, ref)
        if not pieces:
            return miss
        text = "\n".join(p for _, p in pieces)
        u0, jo = pieces[0][0], pick
        body0 = pieces[0][1]
    else:
        status, body = kure_client.client().article(doc["doc_id"], ref)
        units = [u for u in (_units(body) if status == 200 else []) if (u.get("text") or "").strip()]
        if not units:
            return miss
        text = "\n".join(u["text"] for u in units)
        u0, jo, body0 = units[0], None, units[0]["text"]
    if len(text) > max_chars:   # 초장문 별표 — 컨텍스트 상한 존중(절단 표시)
        text = text[:max_chars] + "\n…(이하 생략 — 원문 확인 필요)"
    meta = unit_meta(doc["name"], doc["path"], doc["doc_type"], u0, body0, doc_id=doc["doc_id"], jo=jo,
                     title=doc.get("title") or "")
    return {"name": doc["name"], "text": text, "meta": meta}


_ART_TITLE = re.compile(r"^(제\s*\d+\s*조(?:\s*의\s*\d+)?\s*\([^)]{1,40}\))")


def toc(regulation: str, limit: int = 150):
    """목차 — 본문 조문(제목 포함)·부칙(날짜)·별표/별지(번호+표 이름)를 문서 순서대로."""
    doc, near = resolve_doc(regulation)
    if not doc:
        return {"error": f"규정명 '{regulation}'을(를) 찾지 못했습니다."
                         + (f" 비슷한 이름: {', '.join(near)}" if near else "")}
    reg_like = TYPE_MAP.get(doc["doc_type"]) in ("regulation", "uplaw")
    st = structure(doc["doc_id"]) if reg_like else None
    if st:
        units = st["units"]
    else:
        status, body = kure_client.client().toc(doc["doc_id"])
        units = _units(body) if status == 200 else []
    items = {}   # 키 → 줄(문서 순서 유지). 별표·별지는 번호로 한 줄 — 표 이름은 제목이 바뀐 단락에서 채운다

    def add(key, item, title=""):
        item = (item or "").strip()
        if not item:
            return
        if key not in items:
            items[key] = f"{item} {title}".strip()
        elif title and items[key] == item:
            items[key] = f"{item} {title}"

    prev_head = None
    for u in units:
        lab = (u.get("label") or "").strip()
        head = re.sub(r"^#+\s*", "", (u.get("heading") or "").strip())
        first = (u.get("first") or "").strip()
        new_head = head != prev_head
        prev_head = head
        for off, stv, _ in (st["segs"].get(u.get("id")) if st else None) or [[0, BODY, 0]]:
            if stv != BODY:
                title = head if (off == 0 and new_head and head and not re.match(r"^제\s*\d+\s*장", head)) else ""
                add(stv, stv[1], "" if stv[0] == "buchik" else title)
            elif lab:
                m = _ART_TITLE.match(first)
                add(("article", lab), m.group(1) if m else lab)
            elif reg_like:
                if head and head != doc["name"] and _NUM_PREFIX.sub("", head) != doc["name"]:
                    add(("head", head), head)
            else:
                add(("head", head or first[:60]), head or first[:60])
    lines = [f"- {x}" for x in items.values()]
    return {"name": doc["name"], "text": f"[{doc['name']} 목차] (항목 {len(lines)}개)\n" + "\n".join(lines[:limit])}


# ── 답변 노트 ──
def currency_note(answer: str, sources) -> str:
    """답변이 '현행 근거로 단정하면 안 되는' 표지 문서(확인필요·초안·번역·백업)를 인용했으면 결정적 노트.
    ⛔ 답변을 막거나 고치지 않는다(경고 부착) · legacy 출처엔 kure_warnings가 없어 항상 ''."""
    flagged = {}
    for s in sources or []:
        codes = [c for c in (s.get("kure_warnings") or []) if c in CURRENCY_WARNS]
        name = (s.get("규정명") or "").strip()
        if codes and name and name in (answer or ""):
            flagged.setdefault(name, [])
            for c in codes:
                if WARN_LABEL[c] not in flagged[name]:
                    flagged[name].append(WARN_LABEL[c])
    if not flagged:
        return ""
    items = "; ".join(f"「{n}」({', '.join(v)})" for n, v in flagged.items())
    note = (f"{CURRENCY_NOTE_TITLE}: {items} — 규정 검색 목록(data05)에서 현행 근거로 확정되지 않은 문서로 "
            "분류돼 있습니다. 원본 규정집으로 현행 여부를 확인하세요.")
    # 답변 본문이 그 문서를 '현행'이라고 단정했으면 바로잡는다(2026-10-23 재현: '개정되어 현행이므로')
    if _CURRENT_CLAIM_RE.search(answer or ""):
        note += " 답변 본문의 '현행' 표현은 확정된 사실이 아닙니다."
    return note


_CURRENT_CLAIM_RE = re.compile(r"현행\s*(이므로|입니다|이다|이며|으로\s*확인|규정입니다|규정이므로|기준입니다)")
