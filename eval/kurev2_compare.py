#!/usr/bin/env python3
"""kurev2_compare.py — 검색 제공자 legacy(104 로컬) vs kurev2(data05 KURE v2) 대표 문항 순차 비교.

운영 무접촉(2026-10-22 운영자 지시):
  · 이 프로세스가 rag_core·agent_core를 직접 올린다 — 운영 API(3101/9001)·채팅 DB(app.db)를 쓰지 않는다
    (APP_DB 미설정, 플래그 값은 운영 flag 표를 읽기 전용으로 한 번 읽어 env로 고정).
  · Chroma·파생 인덱스는 **복사본**(KUREV2_CHROMA·worktree tools/index)을 쓴다 — 운영 sqlite에 쓰지 않는다.
  · 질문은행은 읽기만 한다(save_bank 미호출). 산출물은 작업 폴더(KUREV2_OUT, 700)에만.
  · 답변 경로 = 운영 3101과 같은 에이전트(omp + 11438) — 실패 시 서비스처럼 단발로 강등하고 그 사실을 기록.
채점(기존 답변과 같다는 이유로 정답 처리하지 않음):
  · 정답 근거 = 질문은행의 골든 문장 + 출처 청크 원문(현행 볼트). `_backup` 구판 3종은 **정답 근거 제외**
    (출처가 _backup인 문항은 출제 제외 · 회수된 _backup 청크는 근거 적중으로 세지 않음).
  · 판정 = daily_grade와 같은 원문대조 판정기(JUDGE_SYS·근거문장 실존 검증·값형 수치대조·오답 적대 재검).
실행(worktree):
  KUREV2_OUT=~/horong-kurev2-r20261021-02/compare /KEIAdminSuperv/tools/.venv/bin/python eval/kurev2_compare.py [--smoke]
"""
import argparse
import collections
import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROD = Path(os.environ.get("KUREV2_PROD_ROOT", "/home/mhchoi/kei-dev-0703"))
WORK = Path(os.environ.get("KUREV2_WORK", str(Path.home() / "horong-kurev2-r20261021-02")))
OUT = Path(os.environ.get("KUREV2_OUT", str(WORK / "compare")))
CHROMA = os.environ.get("KUREV2_CHROMA", str(WORK / "chroma-copy"))
FLAGS = ("procedure_pack", "uplaw_layer", "graph_expand_regs", "graph_expand_actions")
FLAG_ENV = {"procedure_pack": "RAG_PROCEDURE_PACK", "uplaw_layer": "RAG_UPLAW_LAYER",
            "graph_expand_regs": "RAG_GRAPH_EXPAND_REGS", "graph_expand_actions": "RAG_GRAPH_EXPAND_ACTIONS"}
QUOTA = [("부칙", 2), ("회의비", 2), ("별표", 2), ("전결", 3), ("휴가", 3), ("출장", 3), ("용어", 2), ("시스템", 3)]
# 부칙 영역 근거: 시행일·경과조치 문장(104 색인은 부칙 조문을 '제1조' 등 본문과 같은 라벨로 달아 둠)
_BUCHIK_GOLD = re.compile(r"부터\s*시행한다|\(시행일\)|시행\s*전에\s*처리|\(경과\s*조치\)\s*(이|종전)|종전의\s*(규정|규칙|지침)")
# 자동첨부(검색 순위 밖에서 붙는 근거) 표지 — '검색적중'은 이것들을 뺀 순수 검색 결과로만 센다
AUTO_KEYS = ("graph_expand", "graph_expand_reg", "graph_expand_action", "graph_expand_gian", "scope_anchor",
             "procedure_pack", "defterm_route", "amount_route", "impact_route", "value_store", "uplaw")


def nfc(s):
    return unicodedata.normalize("NFC", s or "")


def prod_flags() -> dict:
    """운영 flag 표 읽기 전용 1회(키·불리언만) — 이후 프로세스는 app.db를 열지 않는다."""
    con = sqlite3.connect(f"file:{PROD / 'tools/app.db'}?mode=ro", uri=True, timeout=2)
    try:
        rows = dict(con.execute("select key, enabled from flag").fetchall())
    finally:
        con.close()
    return {k: bool(rows.get(k, 0)) for k in FLAGS}


def setup_env(flags: dict):
    """운영 kei-rag-api(deploy/ecosystem.prod.config.js)와 같은 검색·생성 설정 — 데이터 경로만 복사본."""
    env = {
        "VLLM_BASE": "http://127.0.0.1:11437/v1", "LLM_MODEL": "hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M",
        "CHROMA_DIR": CHROMA, "RAG_COLLECTION": "kei_regs", "EMBED_MODEL": "nlpai-lab/KURE-v1",
        "RAG_TOPK": "5", "HF_HUB_OFFLINE": "1", "OLLAMA_KEEP_ALIVE": "-1",
        "RAG_RERANK": "1", "RAG_RERANK_DEVICE": "cuda:1", "RAG_RERANK_POOL": "20", "RAG_HYBRID": "1",
        "VAULT_DIR": str(PROD / "KEI-행정가이드"),
        "RAG_INDEX_DIR": os.environ.get("KUREV2_INDEX_DIR", str(ROOT / "tools/index")),
        "RAG_VALUE_STORE_PATH": os.path.join(os.environ.get("KUREV2_INDEX_DIR", str(ROOT / "tools/index")),
                                             "value_store.json"),
        "RAG_AGENT": "1", "RAG_AGENT_LLM": "hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M",
        "RAG_AGENT_LLM_BASE": "http://127.0.0.1:11437/v1",
        "RAG_AGENT_BUN": "/home/mhchoi/.nvm/versions/node/v22.23.0/bin/bun",
        "RAG_SEARCH_PROVIDER": "legacy", "PYTHONUNBUFFERED": "1",
    }
    env.update({FLAG_ENV[k]: ("1" if v else "0") for k, v in flags.items()})
    os.environ.pop("APP_DB", None)
    os.environ.update(env)


# ── 정답 근거(골든 청크) ──
def chroma_meta() -> dict:
    con = sqlite3.connect(f"file:{CHROMA}/chroma.sqlite3?mode=ro", uri=True)
    seg = con.execute("select s.id from segments s join collections c on c.id=s.collection "
                      "where c.name='kei_regs' and s.scope='METADATA'").fetchone()[0]
    out = collections.defaultdict(dict)
    for eid, k, v in con.execute(
            "select e.embedding_id, m.key, m.string_value from embeddings e join embedding_metadata m "
            "on m.id=e.id where e.segment_id=? and m.key in ('path','조','규정명','chroma:document')", (seg,)):
        out[eid][k] = v
    con.close()
    return out


def categories(b, path, doc) -> list:
    """분야 = 질문 주제어 ∧ **정답 근거에도 같은 주제** — 질문은행 페르소나 문구('휴가 다녀와서…',
    '출장 가는데…')만으로 분야가 붙지 않게 한다(실측: 세금계산서·PMS 화면이 '출장'으로 잡힘)."""
    q = b["질문"]
    jo = (b.get("출처") or {}).get("조", "")
    body = (doc or "").split("\n", 1)[-1]
    src = f"{path} {jo} {body[:1500]}"
    out = []
    if re.search("출장|여비", q) and re.search("출장|여비", src):
        out.append("출장")
    if re.search("휴가|연차|병가|휴직", q) and re.search("휴가|연차|병가|휴직", src):
        out.append("휴가")
    if re.search("회의", q) and re.search(r"회의비|회의\s*(참석|수당|다과|식대|경비)", src):
        out.append("회의비")
    if re.search("전결|결재권|결재선", q) and ("위임전결" in path or "전결" in body[:1500]):
        out.append("전결")
    if jo.startswith("별표"):
        out.append("별표")
    if path.startswith("20_규정원문/") and _BUCHIK_GOLD.search(b.get("골든") or ""):
        out.append("부칙")
    if path.startswith("30_용어집"):
        out.append("용어")
    if path.startswith("40_시스템"):
        out.append("시스템")
    return out


# 대표 20문항(2026-10-22 고정) — 분야별 엄격 후보(정답 근거 경로·주제어 일치 + 페르소나 문구 제외 +
# 패러프레이즈 쌍 중복 제외 + _backup 근거 제외)에서 질문·정답 근거의 적합성만 보고 골랐다(답변을 보기 전).
PICKED = [
    ("출장", "dq-2026-09-19b-102"), ("출장", "dq-2026-09-03-062"), ("출장", "dq-2026-08-31-067"),
    ("휴가", "dq-2026-09-26-025"), ("휴가", "dq-2026-08-29b-157"), ("휴가", "dq-2026-08-30b-073"),
    ("회의비", "dq-2026-10-10-138"), ("회의비", "dq-2026-10-17-213"),
    ("전결", "dq-2026-08-18-003"), ("전결", "dq-2026-08-21-013"), ("전결", "dq-2026-09-15-005"),
    ("별표", "dq-2026-08-23b-042"), ("별표", "dq-2026-09-25-024"),
    ("부칙", "dq-2026-08-16-096"), ("부칙", "dq-2026-10-05-009"),
    ("용어", "dq-2026-09-07-068"), ("용어", "dq-2026-09-20b-203"),
    ("시스템", "dq-2026-09-26-069"), ("시스템", "dq-2026-08-15c-086"), ("시스템", "dq-2026-08-18-041"),
]


def picked_questions() -> list:
    cm = chroma_meta()
    first = {}
    for eid, m in cm.items():
        key = (nfc(m.get("path")), re.sub(r"\s+", "", m.get("조") or ""))
        n = int(eid.rsplit("#", 1)[1]) if "#" in eid and eid.rsplit("#", 1)[1].isdigit() else 0
        if key not in first or n < first[key][0]:
            first[key] = (n, eid)
    bank = {}
    for ln in open(PROD / "eval/question_bank.jsonl", encoding="utf-8"):
        if ln.strip():
            b = json.loads(ln)
            bank[b["id"]] = b
    out = []
    for cat, qid in PICKED:
        b = bank[qid]
        cid = (b.get("출처") or {}).get("청크id") or ""
        c = cm[cid]
        path = nfc(c.get("path"))
        assert "/_backup/" not in f"/{path}", f"{qid}: 구판 백업이 정답 근거"
        canon = first.get((path, re.sub(r"\s+", "", c.get("조") or "")), (0, ""))[1] == cid
        out.append({"cat": cat, "id": qid, "질문": b["질문"], "유형": b.get("유형"), "골든": b.get("골든", ""),
                    "출처": b.get("출처") or {}, "gold_path": path, "gold_doc": c.get("chroma:document", ""),
                    "gold_jo": c.get("조", ""), "gold_label_ok": bool(c.get("조")) and canon})
    return out


def pick_questions(seed: int) -> list:
    cm = chroma_meta()
    # (경로, 조) 첫 청크 = 본문 조문. 그보다 뒤의 같은 라벨(부칙 '제1조'·별표가 '제2조'로 붙은 것)은
    # 라벨이 위치를 대표하지 못하므로 조문 라벨 일치로 적중을 세지 않는다(구간·청크 일치만).
    first = {}
    for eid, m in cm.items():
        key = (nfc(m.get("path")), re.sub(r"\s+", "", m.get("조") or ""))
        n = int(eid.rsplit("#", 1)[1]) if "#" in eid and eid.rsplit("#", 1)[1].isdigit() else 0
        if key not in first or n < first[key][0]:
            first[key] = (n, eid)
    bank = [json.loads(ln) for ln in open(PROD / "eval/question_bank.jsonl", encoding="utf-8") if ln.strip()]
    pool = collections.defaultdict(list)
    for b in bank:
        if b.get("상태") == "retire" or b.get("유형") == "거부형" or b.get("형식") == "복합" or b.get("축"):
            continue
        if not b.get("골든"):
            continue
        c = cm.get((b.get("출처") or {}).get("청크id") or "")
        if not c:
            continue
        path = nfc(c.get("path"))
        if "/_backup/" in f"/{path}":     # ⛔ 구판 백업은 정답 근거로 인정하지 않는다
            continue
        for cat in categories(b, path, c.get("chroma:document", "")):
            pool[cat].append((b, path, c))
    rnd = random.Random(seed)
    chosen, used = [], set()
    for cat, n in QUOTA:
        cands = sorted(pool[cat], key=lambda t: t[0]["id"])
        rnd.shuffle(cands)
        took = 0
        for b, path, c in cands:
            base = re.sub(r"p$", "", b["id"])      # 패러프레이즈 쌍(…-012 / …-012p)은 한쪽만
            if base in used or took >= n:
                continue
            used.add(base); took += 1
            cid = (b.get("출처") or {}).get("청크id") or ""
            canon = first.get((path, re.sub(r"\s+", "", c.get("조") or "")), (0, ""))[1] == cid
            chosen.append({"cat": cat, "id": b["id"], "질문": b["질문"], "유형": b.get("유형"),
                           "골든": b.get("골든", ""), "출처": b.get("출처") or {}, "gold_path": path,
                           "gold_doc": c.get("chroma:document", ""), "gold_jo": c.get("조", ""),
                           "gold_label_ok": bool(c.get("조")) and canon})
    return chosen


# ── 근거 적중(경로·조문, _backup 제외) ──
def _stem(p):
    return os.path.splitext(os.path.basename(nfc(p)))[0]


_NORM_CACHE: dict = {}


def _norm_index(text: str):
    """공백 제거 문자열과 원문 위치 대응표(청크 앞 라벨 줄·줄바꿈 차이에 무관한 위치 대조용)."""
    key = id(text)
    if key not in _NORM_CACHE:
        idx = [i for i, ch in enumerate(text) if not ch.isspace()]
        _NORM_CACHE[key] = ("".join(text[i] for i in idx), idx)
    return _NORM_CACHE[key]


def _gold_range(q, vault_text):
    """골든 청크의 볼트 원문 구간. 104 청크는 첫 줄에 라벨(예: '제2조(경과조치)')을 덧붙이므로
    첫 줄을 뗀 본문을 공백 무시로 찾는다."""
    if not vault_text:
        return None
    doc = q["gold_doc"] or ""
    nt, idx = _norm_index(vault_text)
    for body in ((doc.split("\n", 1)[1] if "\n" in doc else doc), doc):   # 라벨 줄을 뗀 것 → 그대로
        full = re.sub(r"\s+", "", body)
        # 앞부분 → 중간 구간(볼트 편집으로 앞머리가 달라진 경우) 순으로 찾고, 찾은 오프셋만큼 되돌려 시작점 추정
        for off, probe in ((0, full), (0, full[:300]), (0, full[:120]), (150, full[150:270]), (400, full[400:520])):
            if len(probe) >= 20:
                i = nt.find(probe)
                if i >= 0:
                    a = max(0, i - off)
                    j = min(len(idx) - 1, a + len(full) - 1)
                    return idx[a], idx[j] + 1
    return None


def evidence_hit(q, srcs, vault_text) -> dict:
    import rag_core
    gstem = _stem(q["gold_path"])
    gjo = rag_core._jo_key(q["gold_jo"] or (q["출처"].get("조") or ""))
    rng = _gold_range(q, vault_text) if vault_text else None
    gsnip = (q["gold_doc"] or "")[:240].replace("\n", " ").strip()
    def hit_of(rows):
        art = pos = chunk = backup = False
        for s in rows:
            slug = nfc(s.get("slug") or _stem(s.get("path") or ""))
            if "_backup" in nfc(s.get("path") or "") or re.search(r"-\d{4}-\d{2}-\d{2}-\d{6}$", slug):
                backup = True            # 구판 백업 청크 — 적중으로 세지 않는다
                continue
            if slug != gstem:
                continue
            if q.get("gold_label_ok") and gjo and rag_core._jo_key(s.get("조") or "") == gjo:
                art = True
            if (s.get("snippet") or "") == gsnip:
                chunk = True
            if rng and s.get("char_start") is not None and s.get("char_end") is not None:
                if s["char_start"] < rng[1] and rng[0] < s["char_end"]:
                    pos = True
        return art, pos or chunk, backup
    art, pos, backup = hit_of(srcs or [])
    p_art, p_pos, _ = hit_of([s for s in srcs or [] if not any(s.get(k) for k in AUTO_KEYS)])
    return {"조문일치": art, "구간일치": pos, "적중": art or pos, "검색적중": p_art or p_pos, "백업회수": backup}


# ── 채점(daily_grade와 같은 원문대조) ──
def grade(q, answer):
    import daily_grade as dg
    from daily_common import llm_json, norm_q
    if not answer:
        return {"판정": "판정불가", "증거": "답변 없음"}
    golden, gsent = q["gold_doc"], q["골든"]
    gsrc = norm_q(golden + (q["출처"].get("규정명") or "") + (q["출처"].get("조") or ""))
    bad_vals = [v for v in dg.VAL_RE.findall(answer) if norm_q(v) not in gsrc] if q["유형"] == "값형" else []
    j = {}
    try:
        blk = f"정답 근거 문장(핵심 기준 — 이 문장과 비교해 판정하라):\n「{gsent}」\n\n" if gsent else ""
        j = llm_json([{"role": "system", "content": dg.JUDGE_SYS},
                      {"role": "user", "content": f"질문: {q['질문']}\n\n챗봇 답변:\n{answer[:1500]}\n\n"
                                                  f"{blk}참고 원문(맥락):\n{golden[:1500]}"}], max_tokens=260)
    except Exception as ex:  # noqa: BLE001
        return {"판정": "판정불가", "증거": f"판정기 오류 {type(ex).__name__}"}
    v = str(j.get("판정", "판정불가"))
    if v in ("정답", "부분", "오답"):
        quote = norm_q(str(j.get("근거문장", "")))
        if len(quote) >= 8:
            qg = {quote[i:i + 2] for i in range(len(quote) - 1)}
            if sum(1 for g in qg if g in gsrc) / max(1, len(qg)) < 0.6:
                v = "판정불가"
    if bad_vals and v == "정답":
        v, j["어긋난점"] = "오답", f"원문에 없는 값 주장: {', '.join(bad_vals[:4])}"
    if v == "부분":
        v = "정답"
    if v == "오답":
        try:
            r = llm_json([{"role": "system", "content": dg.REBUT_SYS},
                          {"role": "user", "content": f"질문: {q['질문']}\n답변:\n{answer[:1200]}\n정답 근거 문장: "
                                                      f"{gsent or '(없음)'}\n원문:\n{golden[:1400]}\n오답 사유: "
                                                      f"{j.get('어긋난점', '')}"}], max_tokens=160)
            if r.get("반박성공") is True:
                cls = str(r.get("분류", "기타")).strip()
                v = {"표기변형": "정답", "질문모호": "폐기"}.get(cls, "검토필요")
                j["재심"] = f"{cls}: {str(r.get('이유', ''))[:100]}"
        except Exception:  # noqa: BLE001
            pass
    return {"판정": v, "증거": str(j.get("어긋난점") or j.get("재심") or "")[:300]}


# ── 실행 ──
def tool_server(agent_core):
    routes = {"/v1/agent/search": lambda b: agent_core.tool_search(b.get("query") or ""),
              "/v1/agent/article": lambda b: agent_core.tool_article(b.get("regulation") or "", b.get("article") or ""),
              "/v1/agent/toc": lambda b: agent_core.tool_toc(b.get("regulation") or ""),
              "/v1/agent/absent": lambda b: agent_core.tool_absent(b.get("question") or "", b.get("context") or ""),
              # 기록물(docs/75 §15) — 운영 04_rag_api와 같은 인자
              "/v1/agent/records": lambda b: agent_core.tool_records(
                  b.get("query") or "", exact=bool(b.get("exact")), date_from=b.get("date_from"),
                  date_to=b.get("date_to"), gubun=b.get("gubun"), dept=b.get("dept")),
              "/v1/agent/record": lambda b: agent_core.tool_record(b.get("doc_id") or "")}
    calls = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            if self.headers.get("X-KEI-Agent-Token") != agent_core.TOKEN or self.path not in routes:
                self.send_response(403); self.end_headers(); return
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            calls.append(self.path.rsplit("/", 1)[-1])
            data = json.dumps(routes[self.path](body), ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, calls


def run_one(provider, q, port, rag_core, agent_core, kp, calls, vault_texts):
    rag_core.SEARCH_PROVIDER = provider
    t0 = time.time()
    s0 = dict(kp.STATS)
    ctx, srcs = rag_core.retrieve(q["질문"])
    t_ret = time.time() - t0
    ev_seed = evidence_hit(q, srcs, vault_texts.get(q["gold_path"]))
    calls.clear()
    t1 = time.time()
    r = agent_core.run_agent(q["질문"], [], port=port, seed=(ctx, srcs))
    path = "에이전트"
    if r is None:
        ans = rag_core.answer(q["질문"], ctx, [])
        note = rag_core.post_answer_notes(q["질문"], ans, ctx, srcs)
        r = {"answer": ans + (("\n\n" + note) if note else ""), "srcs": srcs, "trace": {"fallback": True}}
        path = "단발(강등)"
    # 에이전트 결과 srcs는 (규정명, 조)로 중복 제거돼 분할 청크가 접힌다 → 시드 근거와 합쳐 판정(시드도 에이전트가 읽은 근거)
    ev_all = evidence_hit(q, list(srcs) + list(r["srcs"]), vault_texts.get(q["gold_path"]))
    return {"provider": provider, "답변경로": path, "답변": r["answer"],
            "검색초": round(t_ret, 2), "답변초": round(time.time() - t1, 1),
            "도구": list(calls), "시드근거": ev_seed, "전체근거": ev_all,
            "강등": any(s.get("provider_fallback") for s in srcs),
            "data05_오류증가": kp.STATS["errors"] - s0.get("errors", 0),
            "x_sources": [{k: s.get(k) for k in ("규정명", "조", "type", "slug", "kure_doc_type", "kure_warnings",
                                                 "basis_eligible", "원문대조", "uplaw", "graph_expand",
                                                 "graph_expand_reg", "scope_anchor", "procedure_pack",
                                                 "defterm_route", "amount_route", "표깨짐", "절단")
                           if s.get(k) not in (None, "", False, [])} for s in r["srcs"][:14]]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1022)
    ap.add_argument("--smoke", action="store_true", help="검색만 2문항(LLM 미사용)")
    ap.add_argument("--auto", action="store_true", help="고정 20문항 대신 자동 분야 추출(참고용)")
    ap.add_argument("--retrieval-only", action="store_true", help="LLM 없이 검색 적중만 두 제공자 비교")
    ap.add_argument("--ids", default="", help="쉼표로 문항 id 지정(고정 20문항 중 일부 재시험)")
    ap.add_argument("--providers", default="legacy,kurev2", help="비교할 제공자(쉼표)")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    os.chmod(OUT, 0o700)
    flags = prod_flags()
    setup_env(flags)
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(HERE))
    os.chdir(ROOT / "tools")
    import agent_core  # noqa: E402  (env 적용 후 import)
    import kure_provider as kp  # noqa: E402
    import rag_core  # noqa: E402

    qs = picked_questions() if not args.auto else pick_questions(args.seed)
    if args.ids:
        want = [x.strip() for x in args.ids.split(",") if x.strip()]
        qs = [q for q in qs if q["id"] in want]
    provs = tuple(p.strip() for p in args.providers.split(",") if p.strip())
    vault = Path(os.environ["VAULT_DIR"])
    vault_texts = {q["gold_path"]: (vault / q["gold_path"]).read_text(encoding="utf-8")
                   for q in qs if (vault / q["gold_path"]).exists()}
    (OUT / "questions.json").write_text(json.dumps({"flags": flags, "seed": args.seed, "questions": [
        {k: q[k] for k in ("cat", "id", "질문", "유형", "골든", "출처", "gold_path", "gold_jo")} for q in qs]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"문항 {len(qs)} · 분야 {collections.Counter(q['cat'] for q in qs)} · 플래그 {flags}", flush=True)
    print(f"  골든 라벨 신뢰 {sum(q['gold_label_ok'] for q in qs)}/{len(qs)} · 골든 구간 확인 "
          f"{sum(1 for q in qs if _gold_range(q, vault_texts.get(q['gold_path']) or ''))}/{len(qs)}", flush=True)

    if args.retrieval_only:   # LLM 없이 두 제공자 검색 결과만 다시 판정(결정적) → retrieval.json
        rows = []
        for q in qs:
            for prov in ("legacy", "kurev2"):
                rag_core.SEARCH_PROVIDER = prov
                t0 = time.time()
                ctx, srcs = rag_core.retrieve(q["질문"])
                rows.append({"id": q["id"], "cat": q["cat"], "provider": prov, "초": round(time.time() - t0, 2),
                             **evidence_hit(q, srcs, vault_texts.get(q["gold_path"])),
                             "근거": [f"{s.get('규정명')} {s.get('조')}".strip() + (" ⟨자동⟩" if any(s.get(k) for k in AUTO_KEYS) else "")
                                      + (f" ⟨{','.join(c for c in s.get('kure_warnings') or [] if c != 'CURRENCY_UNCONFIRMED')}⟩"
                                         if any(c != 'CURRENCY_UNCONFIRMED' for c in s.get('kure_warnings') or []) else "")
                                      for s in srcs]})
        (OUT / "retrieval.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        for prov in ("legacy", "kurev2"):
            rs = [r for r in rows if r["provider"] == prov]
            print(prov, {k: sum(1 for r in rs if r[k]) for k in ("검색적중", "적중", "백업회수")},
                  "평균초", round(sum(r["초"] for r in rs) / len(rs), 2))
        print("골든 구간 확인", sum(1 for q in qs if _gold_range(q, vault_texts.get(q["gold_path"]) or "")), "/", len(qs))
        return 0

    if args.smoke:
        for q in qs[:2]:
            for prov in ("legacy", "kurev2"):
                rag_core.SEARCH_PROVIDER = prov
                ctx, srcs = rag_core.retrieve(q["질문"])
                heads = [b.split("\n", 1)[0][:110] for b in ctx.split("\n\n---\n\n")]
                print(f"[{prov}] {q['cat']} {q['id']} 적중={evidence_hit(q, srcs, vault_texts.get(q['gold_path']))}")
                for h in heads:
                    print("   ", h)
        print("data05:", {k: kp.STATS[k] for k in ("search", "search_ms", "errors", "fallbacks", "release_id")})
        return 0

    srv, calls = tool_server(agent_core)
    port = srv.server_address[1]
    res_f = OUT / "answers.json"
    done = {}
    if res_f.exists():
        done = {(a["id"], a["provider"]): a for a in json.loads(res_f.read_text(encoding="utf-8"))["answers"]}
    answers = list(done.values())
    for n, q in enumerate(qs):
        order = provs if n % 2 == 0 else tuple(reversed(provs))   # 시간대 효과 상쇄
        for prov in order:
            if (q["id"], prov) in done:
                continue
            a = {"id": q["id"], "cat": q["cat"], **run_one(prov, q, port, rag_core, agent_core, kp, calls, vault_texts)}
            answers.append(a)
            res_f.write_text(json.dumps({"answers": answers}, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"  [{n+1}/{len(qs)}] {q['cat']} {q['id']} {prov}: {a['답변경로']} 검색 {a['검색초']}s "
                  f"답변 {a['답변초']}s 도구 {len(a['도구'])} 검색적중 {a['시드근거']['검색적중']} 시드적중 {a['시드근거']['적중']} "
                  f"전체적중 {a['전체근거']['적중']} 백업회수 {a['전체근거']['백업회수']} 강등 {a['강등']}", flush=True)
    srv.shutdown()

    # 채점
    qmap = {q["id"]: q for q in qs}
    for a in answers:
        if "판정" not in a:
            a.update(grade(qmap[a["id"]], a["답변"]))
            res_f.write_text(json.dumps({"answers": answers}, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {}
    for prov in provs:
        rows = [a for a in answers if a["provider"] == prov]
        cnt = collections.Counter(a["판정"] for a in rows)
        den = len(rows) - cnt.get("판정불가", 0) - cnt.get("폐기", 0)
        summary[prov] = {"문항": len(rows), "판정": dict(cnt), "정답률": round(100 * cnt.get("정답", 0) / max(1, den), 1),
                         "시드적중": sum(a["시드근거"]["적중"] for a in rows),
                         "시드_검색적중": sum(a["시드근거"]["검색적중"] for a in rows),
                         "전체적중": sum(a["전체근거"]["적중"] for a in rows),
                         "백업회수": sum(a["전체근거"]["백업회수"] for a in rows),
                         "강등": sum(1 for a in rows if a["강등"]),
                         "단발강등": sum(1 for a in rows if a["답변경로"] != "에이전트"),
                         "검색초_평균": round(sum(a["검색초"] for a in rows) / max(1, len(rows)), 2),
                         "답변초_평균": round(sum(a["답변초"] for a in rows) / max(1, len(rows)), 1)}
    summary["data05"] = {k: kp.STATS[k] for k in ("search", "search_ms", "errors", "fallbacks", "release_id")}
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
