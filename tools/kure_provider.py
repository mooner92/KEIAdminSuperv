"""kure_provider.py — data05 KURE v2 검색 결과를 호롱 근거 형식(doc, meta)으로 바꾼다.

검색 제공자 선택: `RAG_SEARCH_PROVIDER=legacy|kurev2`(기본 legacy). kurev2일 때 rag_core.retrieve의
**후보 단계(밀집·BM25·리랭커)만** 이 모듈의 결과로 바뀐다. 그 뒤의 삭제 조문 강등·별표/준용/정의어/
금액/절차/적용범위 자동첨부·표 손상 라벨·컨텍스트 상한·수치 게이트는 legacy와 같은 코드가 돈다.

자료 범위(2026-10-22 운영자 지시):
  · basis(97개) 그룹만 쓰지 않는다 — `mode=flat`·`doc_types=null`·`include_hidden=false`로 기본 표시
    자료 전체(규정·내부기준·업무가이드·시스템설명·용어집·상위법령, 586개 문서)를 한 목록으로 받는다.
    숨김(구판·중복 12건)은 104 exclude.json과 같은 범위라 받지 않는다.
  · 문서 유형·경고는 버리지 않는다: 근거 블록 머리에 내부기준·현행 확인필요·초안·번역·백업 표지를
    붙이고, srcs에 `kure_doc_type`·`kure_warnings`·`basis_eligible`을 싣는다.
    ⛔ 확인필요 문서를 현행으로 확정하지 않는다(답변에 '현행 여부 확인' 노트를 결정적으로 붙인다).
    ⛔ 내부기준을 무효로 취급하지 않는다(규정과 같은 regulation 근거로 쓰되 유형만 표시).
  · 상위법령은 사내 규정과 섞지 않는다 — 같은 응답의 상위법령 hit은 사내 근거 좌석에서 빼고
    legacy 상위 법령 레이어와 같은 라벨('상위 법령 — 사내 규정 아님')로 뒤에 붙인다.

매핑: 출처 경로(source.path)·규정명(doc_name)·조문(라벨·조문번호·별표번호)로만 한다.
  ⛔ `horong.v1_chunk_ids`(PC 과거 색인 후보)는 읽지 않는다.
원문 대조: data05 구절은 코퍼스 파일의 [char_start, char_end) 구간이다. 104 볼트(VAULT_DIR)의 같은
  구간 SHA256을 `body_sha256`과 대조해 `원문대조`(일치/불일치/미확인)를 남긴다(불일치면 블록에 경고).
"""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import threading
import time
import unicodedata

import kure_client
import rag_core

POOL = int(os.environ.get("KURE_POOL", "15"))                 # flat 검색 1회에 받는 후보 수(1~20)
UPLAW_MAX_RANK = int(os.environ.get("KURE_UPLAW_MAX_RANK", "8"))  # 이 순위 안의 상위법령만 레이어에 붙인다
DOCS_TTL = float(os.environ.get("KURE_DOCS_TTL", "600"))     # 문서 목록 캐시(초)
VERIFY_PASSAGE = os.environ.get("KURE_VERIFY_PASSAGE", "1") not in ("0", "", "false", "False")

# data05 자료 유형 → 호롱 type. 내부기준은 104에서도 regulation으로 색인돼 있다(r01 대조: 28/28).
TYPE_MAP = {
    "규정": "regulation",
    "내부기준(규정번호 없음)": "regulation",
    "상위법령": "uplaw",
    "업무가이드": "guide",
    "업무가이드(대외업무)": "guide",
    "시스템설명": "system",
    "용어집": "term",
}
# 같은 이름이 여러 유형에 있으면(예: 위임전결규정 = 규정 + 용어집) 이 순서로 고른다(data05 resolve와 같은 원칙).
TYPE_PRIORITY = ["규정", "내부기준(규정번호 없음)", "상위법령", "업무가이드", "업무가이드(대외업무)",
                 "시스템설명", "용어집"]
# 블록 머리 표지 — 경고 코드 → 라벨. CURRENCY_UNCONFIRMED(전 결과 공통)·NOT_REGULATION(type으로 이미 구분)은 생략.
WARN_LABEL = {
    "NEED_MANUAL_CHECK": "현행 여부 확인필요 문서",
    "DRAFT_MARKER": "초안·(안) 표지 문서",
    "TRANSLATION": "번역본 — 국문 원문 우선",
    "BACKUP_MARKER": "백업·구판 표지 문서",
    "HIDDEN_OLD_VERSION": "구판·중복 문서",
    "EDITOR_OUTDATED_NOTE": "편집 메모에 개정·구판 언급",
    "PASSAGE_HASH_MISMATCH": "data05 원문 구간 불일치",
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
    """캐시 초기화(rag_core.reload — 재색인·볼트 갱신 후 로컬 메타·원문·문서 목록을 다시 읽게)."""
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


# ── 104 로컬 메타(분류·검수상태·적용강도·reg_refs·refs) — 경로·조문으로 조회 ──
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
                            by_path[p] = {k: m.get(k) for k in ("분류", "검수상태", "규정번호", "개정일", "적용강도")
                                          if m.get(k) not in (None, "")}
                        jo = rag_core._jo_key(m.get("조") or "")
                        key = (p, jo)
                        if jo and key not in by_jo:      # 첫 청크(본문 조문 — 부칙 '제1조'보다 앞)
                            by_jo[key] = {k: m.get(k) for k in ("reg_refs", "refs", "별표")
                                          if m.get(k) not in (None, "")}
                _cache["local"] = (by_path, by_jo)
    return _cache["local"]


def _derived_class(path: str) -> str:
    parts = path.split("/")
    return parts[1] if len(parts) > 2 else ""


# ── 원문 대조(104 볼트 같은 구간 SHA256) ──
def _vault_text(path: str):
    vault = os.environ.get("VAULT_DIR", "")
    if not vault:
        return None
    key = f"txt::{path}"
    if key not in _cache:
        fp = os.path.join(vault, path)
        try:
            with open(fp, encoding="utf-8") as f:
                _cache[key] = f.read()
        except OSError:
            _cache[key] = None
    return _cache[key]


def passage_check(src: dict) -> str:
    """'일치' | '불일치' | '미확인' — 볼트 파일의 [char_start, char_end) 구간 해시를 data05 body_sha256과 대조."""
    if not VERIFY_PASSAGE:
        return "미확인"
    t = _vault_text(nfc(src.get("path") or ""))
    cs, ce, sha = src.get("char_start"), src.get("char_end"), src.get("body_sha256")
    if t is None or cs is None or ce is None or not sha:
        return "미확인"
    return "일치" if hashlib.sha256(t[cs:ce].encode("utf-8")).hexdigest() == sha else "불일치"


# ── hit → (id, doc, meta) ──
def to_entry(hit: dict):
    """data05 검색 hit → ('kure:<chunk_id>', 본문, 호롱 청크 메타). 모르는 자료 유형이면 None(fail-closed)."""
    dtype = hit.get("doc_type") or ""
    htype = TYPE_MAP.get(dtype)
    if not htype:
        return None
    src = hit.get("source") or {}
    path = nfc(src.get("path") or "")
    name = (hit.get("doc_name") or "").strip()
    labels = hit.get("labels") or []
    kind, jo = jo_of(labels[0] if labels else "", None,
                     (hit.get("article_nos") or [None])[0], (hit.get("annex_nos") or [None])[0],
                     doc_name=name, regulation_like=htype in ("regulation", "uplaw"))
    by_path, by_jo = _local_meta()
    base = by_path.get(path, {})
    extra = by_jo.get((path, rag_core._jo_key(jo)), {}) if jo else {}
    warns = [w.get("code") for w in (hit.get("warnings") or []) if w.get("code")]
    check = passage_check(src)
    if check == "불일치" and "PASSAGE_HASH_MISMATCH" not in warns:
        warns.append("PASSAGE_HASH_MISMATCH")
    meta = {
        "규정명": name, "조": jo, "path": path, "type": htype,
        "분류": base.get("분류") or _derived_class(path),
        "검수상태": base.get("검수상태", ""), "적용강도": base.get("적용강도", ""),
        "reg_refs": extra.get("reg_refs", ""), "refs": extra.get("refs", ""),
        "별표": "Y" if kind in ("annex", "form") else "",
        "부분": hit.get("part") or "",
        # data05 고유(출처 추적·경고 보존)
        "kure_kind": kind, "kure_doc_type": dtype, "kure_warnings": warns,
        "basis_eligible": bool(hit.get("basis_eligible")),
        "kure_doc_id": hit.get("doc_id") or "", "kure_chunk_id": hit.get("chunk_id") or "",
        "kure_rank": hit.get("rank"), "kure_score": (hit.get("score") or {}).get("value"),
        "kure_label": labels[0] if labels else "",
        "char_start": src.get("char_start"), "char_end": src.get("char_end"), "원문대조": check,
    }
    return f"kure:{hit.get('chunk_id')}", hit.get("passage") or "", meta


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


# ── 검색 ──
def search(query: str, k: int, pool: int = POOL) -> dict:
    """flat 검색 1회 → {'order': 사내 근거 id(순위순), 'uplaw': 상위법령 id(순위 게이트 통과), 'entries': {id: (doc, meta)}}.

    exact 그룹(식별자 BM25, 최대 3건)의 1위가 사내 top-k 밖이면 k번째 좌석에 넣는다 — legacy의
    어휘 안전석(RAG_RERANK_KEEP_LEX=1)과 같은 원칙(식별자로 콕 집은 조문을 의미 검색이 밀어내지 않게).
    """
    t0 = time.monotonic()
    body = kure_client.client().regs_search(query, k=pool, mode="flat", doc_types=None, include_hidden=False)
    STATS["search"] += 1
    STATS["search_ms"] += int((time.monotonic() - t0) * 1000)
    STATS["last_ok_at"] = time.time()
    STATS["release_id"] = body.get("release_id", "")
    groups = {g.get("id"): g.get("hits") or [] for g in body.get("groups") or []}
    entries, order, uplaw = {}, [], []
    for h in groups.get("results", []):
        e = to_entry(h)
        if not e or e[0] in entries:
            continue
        entries[e[0]] = (e[1], e[2])
        if e[2]["type"] == "uplaw":
            if (h.get("rank") or 99) <= UPLAW_MAX_RANK:
                uplaw.append(e[0])
        else:
            order.append(e[0])
    ex = [to_entry(h) for h in groups.get("exact", [])]
    ex = [e for e in ex if e and e[2]["type"] != "uplaw"]
    if ex and k > 0:
        eid = ex[0][0]
        if eid not in order[:k]:
            entries.setdefault(eid, (ex[0][1], ex[0][2]))
            order = [i for i in order if i != eid]
            order.insert(min(k - 1, len(order)), eid)
            entries[eid][1]["kure_exact"] = True
    return {"order": order, "uplaw": uplaw, "entries": entries,
            "release_id": body.get("release_id", ""), "request_id": body.get("request_id", "")}


# ── 문서 목록·목차·조문(에이전트 도구) ──
def docs_index() -> list:
    now = time.monotonic()
    hit = _cache.get("docs")
    if hit and now - hit[0] < DOCS_TTL:
        return hit[1]
    with _lock:
        hit = _cache.get("docs")
        if hit and now - hit[0] < DOCS_TTL:
            return hit[1]
        docs = kure_client.client().regs_docs().get("docs") or []
        docs = [d for d in docs if d.get("doc_type") in TYPE_MAP]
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
    """에이전트 입력 '제 16 조'·'16'·'별표 2'·'제4조의2' → data05 ref('제16조'·'16'·'별표2'·'제4조의2')."""
    s = re.sub(r"\s+", "", (article or "").strip().strip("[]"))
    return re.sub(r"^(\d+)조", r"제\1조", s)


def unit_meta(doc: dict, unit: dict, warnings: list) -> dict:
    """toc/조문 unit + 문서 요약 → 호롱 청크 메타(검색 hit 매핑과 같은 규약)."""
    dtype = doc.get("doc_type") or ""
    htype = TYPE_MAP.get(dtype, "guide")
    path = nfc(doc.get("path") or "")
    name = (doc.get("name") or "").strip()
    kind, jo = jo_of(unit.get("label") or "", unit.get("kind"), unit.get("article_no"), unit.get("annex_no"),
                     doc_name=name, regulation_like=htype in ("regulation", "uplaw"))
    by_path, by_jo = _local_meta()
    base = by_path.get(path, {})
    extra = by_jo.get((path, rag_core._jo_key(jo)), {}) if jo else {}
    warns = [w.get("code") for w in (warnings or []) if isinstance(w, dict) and w.get("code")]
    check = "미확인"
    t = _vault_text(path) if VERIFY_PASSAGE else None
    cs, ce = unit.get("char_start"), unit.get("char_end")
    if t is not None and cs is not None and ce is not None and unit.get("text") is not None:
        check = "일치" if t[cs:ce] == unit["text"] else ("가림" if unit.get("redactions") else "불일치")
    if check == "불일치" and "PASSAGE_HASH_MISMATCH" not in warns:
        warns.append("PASSAGE_HASH_MISMATCH")
    return {"규정명": name, "조": jo, "path": path, "type": htype,
            "분류": base.get("분류") or _derived_class(path), "검수상태": base.get("검수상태", ""),
            "적용강도": base.get("적용강도", ""), "reg_refs": extra.get("reg_refs", ""),
            "refs": extra.get("refs", ""), "별표": "Y" if kind in ("annex", "form") else "", "부분": "",
            "kure_kind": kind, "kure_doc_type": dtype, "kure_warnings": warns,
            "basis_eligible": bool(doc.get("basis_eligible")), "kure_doc_id": doc.get("doc_id") or "",
            "kure_chunk_id": "", "kure_rank": None, "kure_score": None, "kure_label": unit.get("label") or "",
            "char_start": cs, "char_end": ce, "원문대조": check}


def article(regulation: str, article_ref: str, max_chars: int):
    """조문 전문 열람 → {'name', 'text', 'meta'} | {'error': 사용자용 안내}."""
    doc, near = resolve_doc(regulation)
    if not doc:
        return {"error": f"규정명 '{regulation}'을(를) 찾지 못했습니다."
                         + (f" 비슷한 이름: {', '.join(near)}" if near else "")}
    status, body = kure_client.client().regs_article(doc["doc_id"], ref_of(article_ref))
    units = body.get("units") or []
    if status != 200 or not body.get("found") or not units:
        return {"error": f"[{doc['name']}]에서 '{article_ref}'을(를) 찾지 못했습니다. list_articles로 목차를 확인하세요."}
    text = "\n".join((u.get("text") or "") for u in units)
    if len(text) > max_chars:   # 초장문 별표 — 컨텍스트 상한 존중(절단 표시)
        text = text[:max_chars] + "\n…(이하 생략 — 원문 확인 필요)"
    meta = unit_meta(body.get("doc") or doc, units[0], body.get("warnings") or [])
    return {"name": doc["name"], "text": text, "meta": meta}


def toc(regulation: str, limit: int = 150):
    doc, near = resolve_doc(regulation)
    if not doc:
        return {"error": f"규정명 '{regulation}'을(를) 찾지 못했습니다."
                         + (f" 비슷한 이름: {', '.join(near)}" if near else "")}
    body = kure_client.client().regs_toc(doc["doc_id"])
    lines, seen = [], set()
    for u in body.get("units") or []:
        lab = (u.get("label") or "").strip()
        if not lab or lab in seen:
            continue
        seen.add(lab)
        lines.append(f"- {lab}")
    tags = label_extra({"kure_doc_type": doc.get("doc_type"),
                        "kure_warnings": [w.get("code") for w in body.get("warnings") or [] if isinstance(w, dict)]})
    return {"name": doc["name"],
            "text": f"[{doc['name']} 목차{tags}] (항목 {len(lines)}개)\n" + "\n".join(lines[:limit])}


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
