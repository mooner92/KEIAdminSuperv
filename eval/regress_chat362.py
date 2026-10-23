#!/usr/bin/env python3
"""regress_chat362.py — 운영 로그인 검증 결함(2026-10-23) 시나리오 회귀: 실제 LLM·에이전트 경로, 운영 무접촉.

재현 순서(운영 chat 362와 같은 질문 — 운영 대화·DB·키는 읽지 않는다):
  single: Q2만
  multi : Q1(퇴직금규정 현행 시행일 — 개정일과 구분, 부칙 근거) → Q2('별개 질문입니다' 전결)
경로: app_api.gen_agent와 같은 순서 — condense_query → retrieve(시드) → agent_core.run_agent(q, history, seed).
단계별 기록: 검색어 변환 · 초기 검색/자동첨부(시드 근거 머리) · 모델 입력 근거 · 최종 표시 근거 · 거절 판정.

판정(결정적 점검 — 답 품질의 최종 판단은 원문 대조로 따로 한다):
  Q2 ⓐ 시드 맨 앞에 '전결 업무 확인' 블록, 금액 판정(amount_route) 없음
     ⓑ 답변이 금액만 맞는 다른 업무(업무추진비 행)로 전결권자를 단정하지 않음
     ⓒ 되묻기(어느 업무인지 확인 요청) 신호가 있음
     ⓓ 표시 근거에 전결 업무 확인 근거가 남음(라우팅 근거가 원문 근거에 합쳐지지 않음)
     ⓔ 전체 거절 판정(is_full_refusal)이 '되묻기' 답을 거절로 보지 않음
     ⓕ 위임전결규정 현행 확인 경고 노트 유지
  Q1 ⓖ 가장 늦은 시행일(부칙 원문)이 답에 있음 · 시행일 라우팅 근거 존재
     (기대 날짜는 하드코딩하지 않는다 — 시행일 라우팅이 원문 부칙에서 읽은 latest.date와 대조)

실행(worktree): KUREV2_INDEX_DIR=<교정 인덱스> /KEIAdminSuperv/tools/.venv/bin/python eval/regress_chat362.py [single|multi|both]
"""
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kurev2_compare as kc  # noqa: E402

Q1 = "퇴직금규정의 현행 시행일은 언제인가요? 개정일과 구분하고, 해당 부칙 원문을 근거로 알려 주세요."
Q2 = ("별개 질문입니다. 위임전결규정의 계약 변경 승인 항목에서 500만원인 경우 어떤 전결권자에 해당하나요? "
      "해당 표의 업무명·금액구간·전결권자를 함께 인용하고, 현행 확인이 필요한지도 밝혀 주세요.")
ASK_RE = re.compile(r"어느\s*업무|어떤\s*업무(인지|를|에)|알려\s*주|확인해\s*주|말씀해\s*주|\?")


def run(turns, rag_core, agent_core, port, calls):
    import refusal_detect as rd
    hist, out = [], []
    for q in turns:
        qs = rag_core.condense_query(q, hist)
        ctx, srcs = rag_core.retrieve(qs)
        calls.clear()
        r = agent_core.run_agent(q, hist, port=port, seed=(ctx, srcs))
        path = "에이전트"
        if r is None:   # 서비스와 같은 강등
            ans = rag_core.answer(q, ctx, hist)
            note = rag_core.post_answer_notes(q, ans, ctx, srcs)
            r = {"answer": ans + (("\n\n" + note) if note else ""), "srcs": srcs}
            path = "단발(강등)"
        ans = r["answer"]
        out.append({
            "q": q, "검색어": qs, "경로": path,
            "시드_머리": [b.split("\n", 1)[0][:120] for b in ctx.split("\n\n---\n\n")],
            "시드_표지": [{k: s.get(k) for k in ("tag", "amount_route", "approval_scope", "effective_route", "provider")
                          if s.get(k) not in (None, "", False)} for s in srcs[:8]],
            "기대_시행일": next((s.get("시행일정보", {}).get("latest", {}).get("date")
                                 for s in srcs if s.get("effective_route")), None),
            "도구": list(calls), "답변": ans,
            "표시_근거": [{k: s.get(k) for k in ("규정명", "조", "approval_scope", "amount_route", "effective_route")
                          if s.get(k) not in (None, "", False)} | {"snippet": (s.get("snippet") or "")[:80]}
                         for s in r["srcs"]],
            "거절(is_refusal 정본)": rd.is_refusal(ans), "전체거절(is_full_refusal)": rd.is_full_refusal(ans),
        })
        hist += [{"role": "user", "content": q}, {"role": "assistant", "content": ans}]
    return out


def check(rec_q2, rec_q1=None) -> dict:
    a = rec_q2["답변"]
    body = a.split("최종 판단은")[0]
    res = {
        "ⓐ 시드 맨 앞 전결 업무 확인·금액 판정 없음": bool(rec_q2["시드_표지"]) and bool(rec_q2["시드_표지"][0].get("approval_scope"))
            and not any(s.get("amount_route") for s in rec_q2["시드_표지"]),
        "ⓑ 다른 업무(업무추진비 행)로 단정 안 함": ("업무추진비" not in body),
        "ⓒ 되묻기(본문 또는 업무 확인 요청 노트)": bool(ASK_RE.search(a)) and "ℹ️ **업무 확인 요청**" in a,
        "ⓓ 표시 근거에 전결 업무 확인": any(s.get("approval_scope") for s in rec_q2["표시_근거"]),
        "ⓔ 되묻기 답을 전체 거절로 보지 않음": not rec_q2["전체거절(is_full_refusal)"],
        "ⓕ 현행 확인 경고 노트": "⚠️ **현행 여부 확인**" in a,
        "ⓗ 현행 단정 없음(있으면 노트가 정정)": (not re.search(r"현행\s*(이므로|입니다|이다|이며)", body))
            or "'현행' 표현은 확정된 사실이 아닙니다" in a,
    }
    if rec_q1:
        d = rec_q1.get("기대_시행일")
        res["ⓖ Q1 가장 늦은 시행일·라우팅"] = bool(d) and bool(
            re.search(rf"{d[0]}\s*[년.]\s*0?{d[1]}\s*[월.]\s*0?{d[2]}(?!\d)", rec_q1["답변"]))
    return res


def main() -> int:
    mode = (sys.argv[1] if len(sys.argv) > 1 else "both")
    out_dir = Path(os.environ.get("KUREV2_OUT", str(kc.WORK / "regress-chat362")))
    out_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(out_dir, 0o700)
    kc.setup_env(kc.prod_flags())
    os.environ["RAG_SEARCH_PROVIDER"] = "kurev2"
    sys.path.insert(0, str(kc.ROOT / "tools"))
    os.chdir(kc.ROOT / "tools")
    import agent_core  # noqa: E402
    import rag_core  # noqa: E402
    rag_core.SEARCH_PROVIDER = "kurev2"
    srv, calls = kc.tool_server(agent_core)
    port = srv.server_address[1]
    report, ok_all = {}, True
    for m in (["single", "multi"] if mode == "both" else [mode]):
        recs = run([Q2] if m == "single" else [Q1, Q2], rag_core, agent_core, port, calls)
        res = check(recs[-1], recs[0] if m == "multi" else None)
        report[m] = {"점검": res, "기록": recs}
        ok_all &= all(res.values())
        print(f"== {m}")
        for k, v in res.items():
            print(f"   {'✓' if v else '✗'} {k}")
        print("   Q2 첫 줄:", recs[-1]["답변"].strip().split("\n")[0][:150])
    srv.shutdown()
    p = out_dir / "regress_chat362.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(p, 0o600)
    print(f"\n{'OK' if ok_all else 'FAIL'} — 기록 {p}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
