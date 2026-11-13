#!/usr/bin/env python3
"""records_check.py — 기록물 도구 답변 확인 3문항(docs/75 §15). 격리 하네스(kurev2_compare) 또는 루프백 API.

⛔ 출력·저장: 도구 호출 순서(이름·건수)와 결정적 점검 결과만. 답변·기록물 제목·본문·doc_id·질의는 출력하지 않고
   파일로도 남기지 않는다(기록물 내용 비저장 — docs/75 §15).
점검(결정적 — 답 품질의 최종 판단은 사람이 화면에서):
  Q1 사례형  : 기록물 검색 호출 · 답에 규정 인용([규정명 제N조]) · 기록물 근거가 답에 인용됨(제목 일치) · 실패 노트 없음
  Q2 규정형  : 답에 규정 인용 · 결론 줄(첫 문단)에 기록물 제목 없음(기록물로 기한을 단정하지 않음)
  Q3 없음형  : 결론 줄에 '찾지 못/확인되지 않/없' 계열 · 결론 줄에 기록물 제목 없음

실행(격리): KUREV2_INDEX_DIR=<인덱스 사본> KURE_RECORDS_ENABLED=1 .venv/bin/python eval/records_check.py harness
실행(루프백): .venv/bin/python eval/records_check.py api [http://127.0.0.1:9001]   — x_records=true로 요청
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

QS = [("사례형", "국외출장 복명서는 예전에 어떻게 냈어?"),
      ("규정형", "여비 정산 기한이 언제야?"),
      ("없음형", "연구원이 직원 우주정거장 체류비를 지급한 기록이 있어?")]
CITE = re.compile(r"\[[^\]\n]{2,40}(제\s*\d+\s*조|별표|부칙)[^\]\n]{0,20}\]")
NOTFOUND = re.compile(r"찾지\s*못|확인되지\s*않|확인할\s*수\s*없|없습니다|없어요|없었")


def _head(a: str) -> str:
    return (a or "").strip().split("\n\n", 1)[0]


def check(kind: str, ans: str, srcs: list, tools: list) -> dict:
    rec_titles = [s.get("규정명", "") for s in srcs if s.get("type") == "record" and len(s.get("규정명", "")) >= 6]
    cited_rec = any(t[:12] in ans for t in rec_titles)
    head = _head(ans)
    res = {"규정 인용": bool(CITE.search(ans)), "실패 노트 없음": "기록물 검색 실패" not in ans}
    if kind == "사례형":
        res["기록물 검색 호출"] = "search_records" in tools
        res["기록물 인용(제목 일치)"] = cited_rec
    elif kind == "규정형":
        res["결론 줄에 기록물 없음"] = not any(t[:12] in head for t in rec_titles)
    else:
        res["결론 줄 '찾지 못함' 계열"] = bool(NOTFOUND.search(head))
        res["결론 줄에 기록물 없음"] = not any(t[:12] in head for t in rec_titles)
        res.pop("규정 인용")   # 없음형은 규정 인용이 없어도 된다
    return res


def run_harness():
    import kurev2_compare as kc
    kc.setup_env(kc.prod_flags())
    os.environ["RAG_SEARCH_PROVIDER"] = "kurev2"
    sys.path.insert(0, str(kc.ROOT / "tools"))
    os.chdir(kc.ROOT / "tools")
    import agent_core
    import kure_records
    import rag_core
    rag_core.SEARCH_PROVIDER = "kurev2"
    assert kure_records.ENABLED, "KURE_RECORDS_ENABLED=1로 실행"
    srv, calls = kc.tool_server(agent_core)
    port = srv.server_address[1]
    out = []
    for kind, q in QS:
        qs = rag_core.condense_query(q, [])
        ctx, srcs = rag_core.retrieve(qs)
        calls.clear()
        r = agent_core.run_agent(q, [], port=port, seed=(ctx, srcs))
        if r is None:
            out.append((kind, ["(에이전트 강등)"], {"에이전트 답변": False}))
            continue
        tools = [t.get("tool") for t in r["trace"]["tool_calls"]]
        out.append((kind, tools, check(kind, r["answer"], r["srcs"], tools)))
    srv.shutdown()
    return out


def run_api(base: str):
    out = []
    for kind, q in QS:
        body = json.dumps({"model": "kei-agent", "x_records": True, "messages": [{"role": "user", "content": q}]}).encode()
        req = urllib.request.Request(f"{base}/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=900) as resp:
            d = json.load(resp)
        ans = d["choices"][0]["message"]["content"]
        tools = [t.get("tool") for t in ((d.get("x_agent") or {}).get("tool_calls") or [])]
        out.append((kind, tools, check(kind, ans, d.get("x_sources") or [], tools)))
    return out


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "harness"
    out = run_harness() if mode == "harness" else run_api(sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:9001")
    ok = True
    for kind, tools, res in out:
        cnt = {t: tools.count(t) for t in dict.fromkeys(tools)}
        print(f"== {kind}: 도구 순서 {' → '.join(tools) or '(없음)'}  건수 {cnt}")
        for k, v in res.items():
            print(f"   {'✓' if v else '✗'} {k}")
            ok &= bool(v)
    print("\nOK" if ok else "\nFAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
