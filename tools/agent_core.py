"""agent_core.py — 에이전트 답변 경로: oh-my-pi(omp) 하네스 + 로컬 Qwen + 읽기 전용 규정 도구.

왜(2026-10-06 운영자 요구): 단발 RAG(검색 1회→생성 1회)는 첫 검색이 빗나가거나 조문이 잘리면
복구할 수단이 없다. 에이전트는 ① 검색어를 문서 용어로 바꿔 재검색 ② 잘린 조문·인용된 별표를
전문으로 열람 ③ 목차로 위치를 찾은 뒤 답한다. 모델·근거·가드레일은 서비스와 **동일**하다.

구성:
  · 도구 백엔드(tool_search/tool_article/tool_toc) — 04_rag_api가 `/v1/agent/*`로 노출.
    검색은 rag_core.retrieve 그대로(리랭커·별표·정의어·적용범위 자동첨부 포함), 열람·목차는 Chroma 직조회
    (RAG_SEARCH_PROVIDER=kurev2면 열람·목차도 data05 KURE v2 — 실패 시 Chroma로 강등, docs/75. absent는 항상 로컬).
    ⛔ 읽기 전용. 표 손상·삭제 조문 오버레이를 retrieve와 똑같이 씌운다(신뢰 게이트 P0 유지).
  · run_agent() — tools/agent/kei_agent.ts(bun)를 띄워 답을 받고, 서비스와 같은 후처리
    (_postprocess·집계 단서·면책·수치/귀속/주제 게이트)를 **에이전트가 실제로 읽은 근거** 기준으로 적용.

⛔ 가드레일(절대 규칙 4): rag_core.SYSTEM 본문은 불변 — 앞에 도구 사용 절차를 **덧붙이기만** 한다.
⛔ 실패(타임아웃·빈 답·도구 0회)면 None → 호출자가 기존 단발 경로로 강등(답변 공백 없음).
⛔ 외부망 0: omp 카탈로그 갱신은 offline, 프록시 env를 죽은 주소로 고정(NO_PROXY=루프백) — 2중 차단.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import rag_core

HERE = Path(__file__).resolve().parent
AGENT_DIR = HERE / "agent"
OMP_HOME = AGENT_DIR / ".omp-home"          # gitignore — omp 설정/캐시 격리(사용자 ~/.omp와 분리)

ENABLED = os.environ.get("RAG_AGENT", "0") == "1"
MODEL_ID = os.environ.get("RAG_AGENT_MODEL_ID", "kei-agent")        # 요청 model 필드로 선택
LLM = os.environ.get("RAG_AGENT_LLM", "hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M")  # 서비스와 같은 이름(서버 기본 ctx 32K)
# 2026-12-16부터 서비스와 같은 Ollama(11437)·같은 모델 이름(docs/15 §10). 서버 기본 ctx가 32K라 별칭이 필요 없다.
# ⚠ 이름이나 num_ctx가 서비스와 다르면 러너가 하나뿐이라 서로 밀어낸다(예전 실측: 다음 서비스 답변 106초).
# 미설정이면 서비스와 같은 베이스.
LLM_BASE = os.environ.get("RAG_AGENT_LLM_BASE", "") or rag_core.VLLM_BASE
CTX = int(os.environ.get("RAG_AGENT_CTX", "32768"))
MAX_TOOLS = int(os.environ.get("RAG_AGENT_MAX_TOOLS", "3"))
TIMEOUT = int(os.environ.get("RAG_AGENT_TIMEOUT", "300"))
# 도구 검색 결과 1회 상한(문자) — 시드는 서비스와 같은 6,000자, 보충 검색은 짧게(실측: 6,000자씩
# 4회 쌓이자 Vulkan prefill이 병목이 돼 2턴 시나리오 1문항이 450초).
TOOL_CHARS = int(os.environ.get("RAG_AGENT_TOOL_CHARS", "3500"))
API_BASE = os.environ.get("RAG_AGENT_API", "http://127.0.0.1:{port}")
TOKEN = secrets.token_hex(16)   # 도구 엔드포인트 인증 — 이 프로세스가 띄운 에이전트만 안다
_SEM = threading.Semaphore(int(os.environ.get("RAG_AGENT_CONCURRENCY", "2")))


def wants(model: str | None) -> bool:
    return ENABLED and (model or "").strip() == MODEL_ID


def _bun() -> str | None:
    cand = [os.environ.get("RAG_AGENT_BUN"), shutil.which("bun"),
            os.path.expanduser("~/.bun/bin/bun")]
    nvm = Path.home() / ".nvm/versions/node"
    if nvm.is_dir():
        cand += [str(p / "bin/bun") for p in sorted(nvm.iterdir(), reverse=True)]
    return next((c for c in cand if c and os.path.isfile(c) and os.access(c, os.X_OK)), None)


PREAMBLE = (
    "너는 KEI 행정 도우미 **에이전트**다. 사용자 메시지의 [근거]에는 1차 검색 결과가 이미 들어 있고,"
    " 다음 도구로 근거를 보충할 수 있다:\n"
    "· search_regs(query) — 규정·가이드·시스템 매뉴얼 의미 검색. 질문의 일상어를 규정 문서 용어로 바꿔 쓴다.\n"
    "· read_article(regulation, article) — 조문·별표 전문 열람. [근거]가 다른 조나 '별표 N'을 인용만 하고"
    " 본문이 없을 때, 금액·한도·일수를 별표 원문에서 확인할 때 쓴다.\n"
    "· list_articles(regulation) — 규정 목차. 어느 조를 열지 모를 때 쓴다.\n"
    f"도구는 최대 {MAX_TOOLS}회. 작업은 두 단계다: 먼저 [점검](근거 유무 표시 + 빈 곳만 도구로 보충),"
    " 그다음 [최종 답변].\n"
    "아래 규칙에서 [근거]란 **1차 검색 결과와 이번 대화에서 도구가 돌려준 결과 전체**를 말한다."
    " 그 밖의 내용은 [근거]에 없는 것이다.\n\n"
)

CHECK_PROMPT = (
    "[1단계 — 점검] 아직 답변을 쓰지 마라. 질문이 요구하는 항목(값·기한·조건·절차 등)을 하나씩 적고,"
    " 각 항목이 [근거] 본문에 직접 있으면 '있음 [규정명 조]', 없으면 '없음'으로 표시하라."
    " '없음'이거나 [근거]가 별표·다른 조를 인용만 한 항목은 지금 도구로 찾아라"
    " ([추가 확인 후보]의 조문은 read_article로 바로 열 수 있다). 도구 결과를 받으면 표시를 갱신하라."
    " 모든 항목이 '있음'이 되었거나 더 찾을 곳이 없으면 '점검 완료'라고 써라."
)
FINAL_PROMPT = (
    "[2단계 — 최종 답변] 지금까지의 [근거](1차 검색 결과 + 도구 결과)만으로 시스템 규칙에 맞춰 최종 답변을 작성하라."
    " 점검 표·도구 이름·검색 과정·링크(URL)는 쓰지 마라. 끝까지 '없음'인 항목은 '규정에서 확인되지 않습니다'로 답한다."
)

# ③ 검증 턴(2026-10-07): 10-07 평일 회차 미정답 24건 — 거부형 13건이 '다른 대상의 조문을 끌어와 답함'
# (명상실→휴양시설·콘도, 택배→기록물 보존기간), 절차형은 '근거에 없는 조건 덧붙임'·'표의 행 오독',
# 복합형은 '근거에 있는데 확인되지 않는다고 함'. 셋 다 **초안을 원문과 대조**하면 잡히는 유형이다.
# ⛔ SYSTEM 규칙의 재확인일 뿐 새 허용·완화 없음(절대 규칙 4). RAG_AGENT_VERIFY=0이면 끈다.
VERIFY = os.environ.get("RAG_AGENT_VERIFY", "1") != "0"
VERIFY_PROMPT = (
    "[3단계 — 검증] 위 답변을 [근거] 원문과 한 문장씩 대조해 고친 **최종 답변만** 다시 써라"
    " (검증 과정·수정 내역·'초안'이라는 말은 쓰지 마라).\n"
    "① 대상 일치: 결론이 질문이 물은 바로 그 대상(시설·제도·서류·업무)을 규율하는 조문에서 나왔는가?"
    " 다른 대상의 조문(예: 질문은 '명상실'인데 근거는 휴양시설·콘도 조항)을 끌어왔다면 그 결론을 버리고"
    " '규정에서 확인되지 않습니다'로 답한다.\n"
    "② 값·조건: 금액·기한·비율·징계 수준·적용 조건이 [근거] 문장에 그대로 있는가? 근거에 없는 조건·구분"
    "(예: '유형에 따라')은 지운다. 표에서 읽은 값은 같은 행·열인지 다시 확인한다.\n"
    "③ 빠뜨린 근거: '확인되지 않습니다'라고 쓴 항목이 실제로 [근거]에 있으면 그 내용으로 답한다.\n"
    "④ 전결·시행일: 전결권자·금액 기준은 [근거]의 **같은 줄**에 있는 업무·금액구간·전결권자를 함께 맞춰 보고,"
    " 시행일은 부칙의 시행일 문장(가장 늦은 시행일의 부칙)으로 답하며 개정일과 구별한다."
    " 줄이나 부칙을 특정하지 못하면 추측하지 말고 확인이 필요하다고 답한다.\n"
    "답변이 이미 맞으면 같은 내용을 그대로 다시 쓴다. 형식(첫 줄 굵은 결론·출처·면책)은 시스템 규칙대로."
)


# ── 통합 지식(2026-12-14 사용자 결정 "새 MCP 활용", docs/75 §17) — KURE_KB_ENABLED=1일 때 ──
# data05 adminkb의 정리 카드·대표 페이지·플레이북·원문 단락을 쓴다. 도구 목록을 통합 지식 중심으로 바꾸고
# (search_kb·read_source·read_article·open_card·playbook), 1차 근거에 관련 카드·대표 페이지를 덧붙인다.
KB_TOOLS = ("search_kb", "read_source", "open_card", "playbook")
KB_MAX_TOOLS = int(os.environ.get("RAG_AGENT_KB_MAX_TOOLS", "4"))
PREAMBLE_KB = (
    "너는 KEI 행정 도우미 **에이전트**다. 사용자 메시지의 [근거]에는 1차 검색 결과(규정·가이드 원문)와 통합 지식의"
    " 정리 카드·일 처리 안내가 이미 들어 있고, 다음 도구로 근거를 보충할 수 있다:\n"
    "· read_article(regulation, article) — 조문·별표 전문 열람. [근거]가 다른 조나 '별표 N'을 인용만 하고"
    " 본문이 없을 때, 금액·한도·일수를 별표 원문에서 확인할 때 쓴다(금액표는 이것으로 연다).\n"
    "· search_kb(query) — 통합 지식 검색. 관련 정리 카드와 원문 단락 목록(id)을 돌려준다. 질문의 일상어를 업무 용어로 바꿔 쓴다.\n"
    "· read_source(id) — 원문 단락 전문 읽기(search_kb·카드에 나온 'd:…#숫자' id 그대로). 금액·기한·조건을 단정하기 전에 쓴다.\n"
    "· open_card(id) — 정리 카드(c숫자) 전체: 문장마다 근거와 읽을 단락 id, 근거끼리 어긋나는 곳, 직접 확인할 값.\n"
    "· playbook(task) — 하려는 일(예: 국외출장 정산, 회의 결과보고)에 볼 것: 지금 기준·계산식·직접 확인할 값.\n"
    f"도구는 최대 {KB_MAX_TOOLS}회. 작업은 두 단계다: 먼저 [점검](근거 유무 표시 + 빈 곳만 도구로 보충),"
    " 그다음 [최종 답변].\n"
    "아래 규칙에서 [근거]란 **1차 검색 결과와 이번 대화에서 도구가 돌려준 결과 전체**를 말한다."
    " 그 밖의 내용은 [근거]에 없는 것이다.\n\n"
)
KB_RULES = (
    "[통합 지식 사용 규칙] ① [근거]는 세 층이다 — **원문**(머리줄이 [규정명 제N조]·[가이드명]인 블록), "
    "**정리 카드·일 처리 안내**(머리줄에 '담당자 확인 전' — 모델이 여러 자료를 꿴 요약), **과거 처리 관행**(머리줄 [과거 처리 관행 r번호] — 기록물·안내 공문에서 본 과거 처리, 규정 아님)."
    " ② 금액·기한·비율·자격·의무는 **원문 문장으로만** 단정한다. 카드·안내에만 있는 값은 '정리 카드 기준(담당자 확인 전)'이라고"
    " 밝히거나 read_source·read_article로 원문을 읽어 확인한 뒤 쓴다."
    " ③ 카드·안내에 '근거끼리 어긋남'이 있고 질문과 관련되면 원문(규정) 기준으로 답하고, 실무 처리가 다르다는 점을 한 줄로 알린다."
    " ④ '직접 확인할 것' 가운데 질문과 관련된 항목은 답 끝에 'ERP·전자결재에서 직접 확인할 것'으로 짧게 안내한다."
    " ⑤ 출처 표기: 원문은 [규정명 제N조] 또는 [가이드명], 카드는 [정리 카드 c번호], 안내는 [일 처리 안내 p번호](머리줄이 '일 처리 안내 p…'인 블록만), 관행은 [과거 처리 관행 r번호]."
    " 관행을 쓸 때는 '과거에는 이렇게 처리했다(규정 아님)'로 쓰고, 안내 공문이면 그 연도를 함께 밝힌다(오래된 안내는 지금과 다를 수 있다)."
    " ⑥ '구판·숨김' 표시가 붙은 자료는 현행 근거로 쓰지 않는다."
)
KB_FINAL = " 정리 카드·일 처리 안내에만 있는 값은 원문으로 확인했을 때만 단정하고, 아니면 '정리 카드 기준(담당자 확인 전)'이라고 밝혀라."
KB_VERIFY = (
    "\n⑥ 통합 지식: 금액·기한·비율을 정리 카드·일 처리 안내만 보고 단정했다면 원문 [근거]로 바꾸거나"
    " '정리 카드 기준(담당자 확인 전)'으로 고쳐 쓴다. 카드에 '근거끼리 어긋남'이 있으면 규정 기준을 먼저 쓴다."
)


_KB_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kb-seed")


def kb_on() -> bool:
    """이번 답변에서 통합 지식을 쓰는가 — 서버 설정(KURE_KB_ENABLED)과 data05 제공자가 함께 켜져 있어야 한다."""
    try:
        import kure_kb
        return kure_kb.ENABLED and _kure_on()
    except Exception:  # noqa: BLE001
        return False


# ── 기록물 도구(2026-11-13, docs/75 §15) — KURE_RECORDS_ENABLED=1일 때만 도구 목록·규칙에 들어간다 ──
RECORD_TOOLS = ("search_records", "read_record")
RECORDS_TOOLS_TEXT = (
    "· search_records(query, exact?, date_from?, date_to?, gubun?, dept?) — **기록물** 검색."
    " 기록물은 KEI가 실제로 생산·접수한 문서 기록(약 46.7만 건)이다. 과거 처리 사례·선례·관련 공문·문서번호·담당 부서를"
    " 찾을 때만 쓴다(규정·기준을 찾을 때는 search_regs). 문서번호·과제번호는 exact=true, 날짜는 YYYYMMDD,"
    " gubun은 생산|접수. 한 답변에 2회까지.\n"
    "· read_record(doc_id) — 기록물 원문 열람(search_records 결과의 문서ID를 그대로). 한 답변에 2회까지.\n"
)
RECORDS_RULES = (
    "[기록물 사용 규칙] ① '해야 한다·할 수 있다'와 기한·금액·자격 같은 의무·기준은 **규정 [근거]로만** 단정한다."
    " 기록물은 '과거에 이렇게 처리한 사례가 있다'로만 쓴다. ② 규정과 기록물 내용이 다르면 규정을 따르고, 차이가 있다고 알린다."
    " ③ 기록물을 인용할 때는 제목·문서일자·부서를 함께 쓴다 — 형식: 「제목」(문서일자, 부서) 사례."
    " ④ '본문 없음(제목만)' 기록물은 제목만으로 내용을 짐작하지 않는다."
    " ⑤ '미검증 해설'은 AI가 만든 검증되지 않은 해설이다 — 쓰면 '미검증 해설'이라고 표시한다."
    " ⑥ 기록물을 찾지 못했거나 검색이 실패하면 그렇다고 짧게 말하고 규정 [근거]로만 답한다."
)
RECORDS_VERIFY = (
    "\n⑤ 기록물: 의무·기준·기한·금액을 기록물로 단정했다면 규정 [근거]로 바꾸거나 '과거 처리 사례'로 고쳐 쓴다."
    " 기록물 인용에는 제목·문서일자·부서가 함께 있어야 한다."
)
RECORDS_FAIL_NOTE = "ℹ️ **기록물 검색 실패**: 기록물을 불러오지 못해 이번 답변은 규정 근거만으로 작성했습니다."


def records_on(requested: bool | None = None) -> bool:
    """이번 답변에서 기록물 도구를 쓰는가 — 서버 설정(KURE_RECORDS_ENABLED)이 켜져 있어야 하고,
    호출자가 False를 주면 끈다(OpenAI 호환 /v1/chat/completions는 요청이 켤 때만 — 평가 파일에 기록물이 남지 않게)."""
    try:
        import kure_records
        on = kure_records.ENABLED
    except Exception:  # noqa: BLE001
        on = False
    return on and requested is not False


def system_prompt(records: bool = False, kb: bool = False) -> str:
    """에이전트 system = 도구 절차(추가) + 서비스 SYSTEM(불변). 강화만, 약화 없음.
    kb면 도구 안내를 통합 지식 중심(PREAMBLE_KB)으로 바꾸고 KB_RULES를 덧붙인다(docs/75 §17)."""
    base, cap = (PREAMBLE_KB, KB_MAX_TOOLS) if kb else (PREAMBLE, MAX_TOOLS)
    rules = (KB_RULES + "\n\n") if kb else ""
    if not records:
        return base + rules + rag_core.SYSTEM
    pre = base.replace(f"도구는 최대 {cap}회.", RECORDS_TOOLS_TEXT + f"규정 도구는 최대 {cap}회.")
    return pre + rules + RECORDS_RULES + "\n\n" + rag_core.SYSTEM


# ── 도구 백엔드 ──────────────────────────────────────────────────────────────
_meta: dict = {}
_meta_lock = threading.Lock()
SEP = "\n\n---\n\n"   # rag_core 근거 블록 구분자


def _norm(s: str) -> str:
    return re.sub(r"[\s「」『』\[\]()（）·･ㆍ_-]", "", s or "")


def _names() -> list:
    if "names" not in _meta:
        with _meta_lock:
            if "names" not in _meta:
                _, col, _ = rag_core.backend()
                metas = col.get(include=["metadatas"])["metadatas"]
                _meta["names"] = sorted({(m.get("규정명") or "").strip() for m in metas} - {""})
    return _meta["names"]


def resolve_name(q: str) -> tuple[str | None, list]:
    """규정명 관대 매칭: 정확 → 정규화 일치 → 포함 관계(길이차 최소) → 실패 시 유사 후보."""
    names = _names()
    q = (q or "").strip()
    if q in names:
        return q, []
    nq = _norm(q)
    exact = [n for n in names if _norm(n) == nq]
    if exact:
        return exact[0], []
    contain = [n for n in names if nq and (nq in _norm(n) or _norm(n) in nq)]
    if contain:
        return min(contain, key=lambda n: abs(len(_norm(n)) - len(nq))), []
    return None, difflib.get_close_matches(q, names, n=5, cutoff=0.3)


def _jo_norm(s: str) -> str:
    s = (s or "").strip().strip("[]")
    if re.fullmatch(r"\d+(?:의\d+)?", s.replace(" ", "")):
        s = f"제{s.replace(' ', '')}조"
    s = re.sub(r"^(\d+)조", r"제\1조", s.replace(" ", ""))
    return _norm(rag_core._jo_key(s) if s.startswith("제") else s)


def _chunks_of(name: str) -> list:
    _, col, _ = rag_core.backend()
    got = col.get(where={"규정명": name}, include=["documents", "metadatas"])
    # 구판 백업(90_관리/_backup)은 같은 규정명이라 섞인다 — 열람·목차 근거에서 제외(2026-10-22)
    keep = [(i, d, m) for i, d, m in zip(got["ids"], got["documents"], got["metadatas"])
            if not rag_core._is_backup_meta(m)]
    got = {"ids": [x[0] for x in keep], "documents": [x[1] for x in keep], "metadatas": [x[2] for x in keep]}

    def order(i):
        m = re.search(r"#(\d+)$", i)
        return int(m.group(1)) if m else 0
    return sorted(zip(got["ids"], got["documents"], got["metadatas"]), key=lambda t: order(t[0]))


def _finish(srcs: list, blocks: list) -> dict:
    """retrieve와 같은 신뢰 오버레이(삭제 조문 경고·표 손상 라벨) 후 근거 텍스트로."""
    if srcs:
        rag_core._overlay_article_status(srcs, blocks)
        if rag_core.APPROVAL_ROWS:   # 위임전결 별표 행 → 업무·금액구간·전결권자 줄(검색 결과와 같은 변환)
            rag_core._approval_rows_overlay(srcs, blocks)
        rag_core._overlay_table_integrity(srcs, blocks)
    rag_core._unstack_br_tables(blocks)   # 조문 전문(별표)도 검색 결과와 같게 편다(docs/75 §16-9)
    return {"text": "\n\n---\n\n".join(blocks), "sources": srcs}


def tool_search(query: str) -> dict:
    query = (query or "").strip()
    if not query:
        return {"text": "검색어가 비어 있습니다.", "sources": []}
    context, srcs = rag_core.retrieve(query)
    blocks = [b for b in (context or "").split(SEP) if b.strip()]
    kept, used = [], 0
    for b in blocks:   # 순위순 — 블록 단위로 예산 안에서(첫 블록이 넘치면 그 블록만 잘라 싣는다)
        if used + len(b) > TOOL_CHARS:
            if not kept:
                kept.append(b[:TOOL_CHARS].rstrip() + "\n…(일부 — 전문은 read_article)")
            break
        kept.append(b); used += len(b)
    srcs = srcs[: len(kept)] if len(srcs) == len(blocks) else \
        [s for s in srcs if any(str(s.get("tag") or "\0") in k.split("\n", 1)[0] for k in kept)]
    return {"text": SEP.join(kept) or "(검색 결과 없음)", "sources": srcs}


def _kure_on() -> bool:
    return rag_core.SEARCH_PROVIDER == "kurev2"


def _kure_failed(e: Exception, what: str):
    kind = getattr(e, "kind", "") or "error"
    try:
        import kure_provider
        kure_provider.note_failure(kind, str(e))
    except Exception:  # noqa: BLE001
        pass
    if kind == "auth":
        print(f"[agent] ⛔ kurev2 {what} 인증·권한 오류 — 키/권한 설정 확인 필요, 로컬로 강등: {str(e)[:160]}")
    else:
        print(f"[agent] ⚠ kurev2 {what} 실패({kind}) → 로컬로 강등: {str(e)[:160]}")


def _kure_article(regulation: str, article: str) -> dict | None:
    """kurev2: data05 조문 열람(GET /v1/article?doc=&ref=, 별표는 목차→/v1/unit). 실패면 None(legacy 강등)."""
    try:
        import kure_provider
        r = kure_provider.article(regulation, article, rag_core.CTX_MAX_CHARS)
    except Exception as e:  # noqa: BLE001 — data05 장애는 로컬 열람으로 강등(인증·권한 오류는 따로 기록)
        _kure_failed(e, "조문 열람")
        return None
    if r.get("error"):
        return {"text": r["error"], "sources": []}
    m = r["meta"]
    src = rag_core._src(r["text"], m, None)
    src.update(kure_provider.src_extra(m))
    label = f"[{src['tag']}{kure_provider.label_extra(m)} · 조문 전문]"
    return _finish([src], [f"{label}\n{r['text']}"])


def _kure_toc(regulation: str) -> dict | None:
    try:
        import kure_provider
        r = kure_provider.toc(regulation)
    except Exception as e:  # noqa: BLE001
        _kure_failed(e, "목차")
        return None
    return {"text": r.get("error") or r["text"], "sources": []}


def tool_article(regulation: str, article: str) -> dict:
    if _kure_on():
        r = _kure_article(regulation, article)
        if r is not None:
            return r
    name, near = resolve_name(regulation)
    if not name:
        return {"text": f"규정명 '{regulation}'을(를) 찾지 못했습니다."
                        + (f" 비슷한 이름: {', '.join(near)}" if near else ""), "sources": []}
    want = _jo_norm(article)
    hits = [(i, d, m) for i, d, m in _chunks_of(name)
            if _jo_norm(m.get("조") or "") == want]
    if not hits:
        return {"text": f"[{name}]에서 '{article}'을(를) 찾지 못했습니다. list_articles로 목차를 확인하세요.",
                "sources": []}
    m0 = hits[0][2]
    body = "\n".join(d for _, d, _ in hits)
    if len(body) > rag_core.CTX_MAX_CHARS:     # 초장문 별표 — 컨텍스트 상한 존중(절단 표시)
        body = body[: rag_core.CTX_MAX_CHARS] + "\n…(이하 생략 — 원문 확인 필요)"
    src = rag_core._src(body, m0, None)
    label = f"[{src['tag']} · 조문 전문]"
    return _finish([src], [f"{label}\n{body}"])


def tool_toc(regulation: str) -> dict:
    if _kure_on():
        r = _kure_toc(regulation)
        if r is not None:
            return r
    name, near = resolve_name(regulation)
    if not name:
        return {"text": f"규정명 '{regulation}'을(를) 찾지 못했습니다."
                        + (f" 비슷한 이름: {', '.join(near)}" if near else ""), "sources": []}
    seen, lines = set(), []
    for _, d, m in _chunks_of(name):
        jo = (m.get("조") or "").strip()
        if not jo or jo in seen:
            continue
        seen.add(jo)
        first = next((ln.strip() for ln in d.splitlines() if ln.strip()), "")
        lines.append(f"- {jo}: {first[:60]}")
    text = f"[{name} 목차] (조 {len(lines)}개)\n" + "\n".join(lines[:150])
    return {"text": text, "sources": []}


def tool_kb_search(query: str) -> dict:
    """통합 지식 검색(docs/75 §17) — 정리 카드 요약 + 원문 단락 목록. 실패해도 예외 없이 failed 표지."""
    import kure_kb
    return kure_kb.search(query)


def tool_kb_card(card_id: str) -> dict:
    import kure_kb
    return kure_kb.card(card_id)


def tool_kb_playbook(task: str) -> dict:
    import kure_kb
    return kure_kb.playbook(task)


def tool_kb_read(unit_id: str) -> dict:
    """원문 단락 전문 — 기존 근거와 같은 오버레이(삭제 조문·표 손상·전결 행·쌓인 표 펴기)를 씌운다."""
    import kure_kb
    got = kure_kb.read_unit(unit_id)
    if got is None:
        return {"text": f"단락 '{unit_id}'을(를) 읽지 못했습니다. id를 search_kb 결과에서 그대로 쓰세요.", "sources": []}
    block, src = got
    return _finish([src], [block])


def tool_records(query: str, exact: bool = False, date_from: str | None = None, date_to: str | None = None,
                 gubun: str | None = None, dept: str | None = None) -> dict:
    """기록물 검색 — 실패해도 {failed: True}로 돌려줄 뿐 예외를 내지 않는다(답변은 규정만으로 계속)."""
    import kure_records
    return kure_records.search(query, exact=exact, date_from=date_from, date_to=date_to, gubun=gubun, dept=dept)


def tool_record(doc_id: str) -> dict:
    import kure_records
    return kure_records.read(doc_id)


def tool_absent(question: str, context: str) -> dict:
    """질문 핵심 명사 중 근거 텍스트에 한 번도 안 나오는 말(형태소 분석, LLM 0회) — 검증 턴 힌트.

    코퍼스 전체에도 없으면 '(규정 전체에 없음)'을 붙인다 — 그건 거의 확실한 '대상 부재' 신호다
    (명상실·무인 택배함). 근거에만 없으면 일상어 패러프레이즈일 수 있어 힌트로만 쓴다.
    """
    ctx = (context or "").replace(" ", "")
    corpus = ""
    try:
        corpus = rag_core._corpus_text()
    except Exception:  # noqa: BLE001 — 코퍼스 사전 구축 실패 시 근거 대조만
        pass
    out = []
    for w in rag_core._topic_nouns(question)[:12]:
        if w in ctx:
            continue
        out.append(f"{w}(규정 전체에 없음)" if corpus and w not in corpus else w)
        if len(out) >= 3:
            break
    return {"terms": out}


# ── 에이전트 실행 ────────────────────────────────────────────────────────────
_REF_RE = re.compile(r"(별표\s*\d+(?:의\d+)?|제\d+조(?:의\d+)?)")
_HEAD_RE = re.compile(r"^\[([^\]]+)\]")
_FOREIGN_REF = re.compile(r"(」|법|령|규정|규칙|지침|요령|기준)\s*$")


def citation_hint(context: str, srcs: list, limit: int = 4) -> str:
    """1차 근거의 **규정 블록** 본문이 인용하지만 근거에 없는 같은 규정의 조·별표 → 열람 후보(결정적, LLM 0회).

    9B는 '별표 2에 따른다'를 읽고도 별표를 열지 않고 금액을 지어내거나 거부한다(실측). 후보를 명시해
    read_article 한 번이면 닿게 한다. ⛔ 후보는 힌트일 뿐 근거가 아니다 — 열람 결과만 [근거]가 된다.
    ⚠ 실측 결함(2026-10-06): 가이드 블록 속 '제9조'(실은 여비규정 조문)를 그 가이드의 조로 귀속해
      모델이 '[계산 가이드 제9조]'라는 가짜 출처를 썼다 → 규정(regulation) 블록만, 그리고 앞에
      「…」·법·령·규정·규칙명이 붙은 인용(타 법령)은 제외한다.
    """
    have = {(s.get("규정명"), _jo_norm(s.get("조") or "")) for s in srcs}
    regs = {s.get("규정명") for s in srcs if s.get("규정명") and (s.get("type") or "") == "regulation"}
    out = []
    for block in (context or "").split("\n\n---\n\n"):
        head = _HEAD_RE.match(block.strip())
        if not head:
            continue
        name = next((n for n in sorted(regs, key=len, reverse=True) if head.group(1).startswith(n)), None)
        if not name:
            continue
        body = block.split("\n", 1)[1] if "\n" in block else ""
        for m in _REF_RE.finditer(body):
            if _FOREIGN_REF.search(body[max(0, m.start() - 6): m.start()]):
                continue   # 「여비규정」 제9조·법 제3조 — 다른 법령의 조문
            ref = re.sub(r"\s+", " ", m.group(1))
            key = (name, _jo_norm(ref))
            if key in have or key in {(n, _jo_norm(r)) for n, r in out}:
                continue
            out.append((name, ref))
            if len(out) >= limit:
                break
    return "\n".join(f"- {n} {r}" for n, r in out)


_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BARE_URL = re.compile(r"https?://[^\s)\]]+")


def strip_unsourced_links(answer: str, context: str) -> str:
    """근거에 없는 URL 제거(값 불변) — 실측: omp가 주입한 작업 경로를 9B가 가짜 링크로 만들어 냈다."""
    ans = _MD_LINK.sub(lambda m: m.group(0) if m.group(2) in context else m.group(1), answer or "")
    return _BARE_URL.sub(lambda m: m.group(0) if m.group(0) in context else "", ans)


_ROUTE_KEYS = ("amount_route", "approval_scope", "effective_route", "impact_route", "value_store", "defterm_route")


def _dedup(srcs: list) -> list:
    out, idx = [], {}
    for s in srcs:
        # 결정적 라우팅 근거(금액 판정·전결 업무 확인 등)는 같은 (규정명, 조)의 원문 근거와 따로 둔다 —
        # 합치면 패널에 라우팅 요약만 남아 원문 행이 사라졌다(2026-10-23 운영 검증: 엉뚱한 금액 판정만 표시).
        route = next((r for r in _ROUTE_KEYS if s.get(r)), "")
        k = (s.get("규정명"), s.get("조"), route)
        if k in idx:
            # 같은 근거의 다른 사본(예: 금액 판정 블록 ↔ data05 별표)이 가진 유형·현행 확인 표지는 합친다 —
            # 앞 사본만 남기면 '현행 여부 확인' 노트가 빠졌다(2026-10-22 배포 후 점검 실측).
            kept, w = out[idx[k]], s.get("kure_warnings") or []
            if w:
                kept["kure_warnings"] = list(dict.fromkeys((kept.get("kure_warnings") or []) + list(w)))
                kept.setdefault("kure_doc_type", s.get("kure_doc_type"))
            continue
        idx[k] = len(out)
        out.append(s)
    return out


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    env.update({
        "PI_CODING_AGENT_DIR": str(OMP_HOME),
        "PI_NO_TITLE": "1", "PI_NO_EMBEDDINGS": "1",
        # 외부망 2중 차단: 혹시 omp가 외부 fetch를 시도해도 죽은 프록시로 빠진다(루프백만 예외).
        "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
        "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
    })
    return env


def _spawn(bun: str, payload: dict, on_progress=None) -> dict | None:
    """러너를 띄워 stdout NDJSON을 줄 단위로 읽는다 — 진행 이벤트는 on_progress로 즉시 전달,
    마지막 {type:"result"} 줄을 반환. 시간 초과·파싱 실패면 None."""
    with _SEM:   # GPU·Ollama 보호 — 동시 에이전트 수 상한
        # stderr는 파일로 — 파이프로 두면 omp 로그가 버퍼를 채워 stdout 읽기와 교착될 수 있다
        errf = tempfile.TemporaryFile(mode="w+t")
        p = subprocess.Popen([bun, str(AGENT_DIR / "kei_agent.ts")], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=errf, text=True,
                             cwd=str(AGENT_DIR), env=_env())
        killed = threading.Event()

        def _watchdog():
            killed.set()
            p.kill()
        timer = threading.Timer(TIMEOUT, _watchdog)
        timer.start()
        result = None
        try:
            p.stdin.write(json.dumps(payload))
            p.stdin.close()
            for ln in p.stdout:
                ln = ln.strip()
                if not ln.startswith("{"):
                    continue
                try:
                    ev = json.loads(ln)
                except ValueError:
                    continue
                if ev.get("type") == "progress":
                    if on_progress:
                        try:
                            on_progress(ev)
                        except Exception:  # noqa: BLE001 — 표시 실패가 답변을 막지 않게
                            pass
                elif ev.get("type") == "result" or "answer" in ev:
                    result = ev
            p.wait()
        finally:
            timer.cancel()
            errf.seek(0)
            err_tail = errf.read()[-300:]
            errf.close()
        if killed.is_set():
            print(f"[agent] ⚠ 시간 초과({TIMEOUT}s) — 단발 경로로 강등")
            return None
        if result is None:
            print(f"[agent] ⚠ 출력 파싱 실패 rc={p.returncode} err={err_tail}")
        return result


def progress_label(ev: dict) -> dict:
    """러너 진행 이벤트 → 채팅 화면용 한 줄(docs/74 §7). 화면은 label만 그대로 보여 준다.

    ⛔ 검색어·규정명은 에이전트가 만든 텍스트라 길이를 자른다(화면 깨짐 방지). 내부 경로·포트 등은
       이벤트에 애초에 없다(러너가 보내는 필드는 stage·tool·args·n·ms뿐).
    """
    st, a = ev.get("stage"), ev.get("args") or {}
    cut = lambda x, n=28: (str(x)[:n] + "…") if len(str(x)) > n else str(x)  # noqa: E731
    if st == "seed":
        label = f"관련 규정 {ev.get('n', 0)}건을 찾았어요"
        if ev.get("kb"):
            label = f"관련 규정 {ev.get('n', 0)}건 · 통합 지식 {ev['kb']}건을 찾았어요"
    elif st == "check":
        label = "근거가 충분한지 점검하는 중…"
    elif st == "tool" and ev.get("tool") == "search_regs":
        label = f"‘{cut(a.get('query', ''))}’(으)로 규정을 더 찾는 중…"
    elif st == "tool" and ev.get("tool") == "read_article":
        reg = re.sub(r"^\d+_", "", str(a.get("regulation", "")))   # 통합 지식 단락의 문서 id(7120_…)를 그대로 넘기기도 한다
        label = f"{cut(reg, 20)} {cut(a.get('article', ''), 12)} 원문을 읽는 중…"
    elif st == "tool" and ev.get("tool") == "list_articles":
        label = f"{cut(a.get('regulation', ''), 20)} 목차를 살펴보는 중…"
    elif st == "tool" and ev.get("tool") == "search_kb":
        label = f"‘{cut(a.get('query', ''))}’(으)로 통합 지식을 찾는 중…"
    elif st == "tool" and ev.get("tool") == "read_source":
        label = "원문 단락을 읽는 중…"
    elif st == "tool" and ev.get("tool") == "open_card":
        label = f"정리 카드 {cut(a.get('id', ''), 10)}를 여는 중…"
    elif st == "tool" and ev.get("tool") == "playbook":
        label = f"‘{cut(a.get('task', ''), 20)}’ 일 처리 안내를 보는 중…"
    elif st == "tool" and ev.get("tool") == "search_records":
        # 검색어는 싣지 않는다. 단계 'records' — 화면(progressText)이 아는 단계가 아니면 일반 문구로 보인다.
        return {"stage": "records", "label": "관련 기록물을 찾는 중…"}
    elif st == "tool" and ev.get("tool") == "read_record":
        label = "기록물 원문을 읽는 중…"
    elif st == "answer":
        label = "답변을 작성하는 중…"
    elif st == "verify":
        label = "답변을 근거와 대조해 검증하는 중…"
    else:
        label = "처리하는 중…"
    return {"stage": st or "", "label": label}


def run_agent(question: str, history=None, port: int = 9000, on_progress=None,
              seed: tuple | None = None, records: bool | None = None) -> dict | None:
    """에이전트로 답변. 성공 시 {answer, context, srcs, trace}, 실패 시 None(호출자가 강등).

    on_progress(ev): 진행 이벤트 콜백 — {stage: seed|check|tool|answer|verify, tool?, args?, n?, ms}.
    채팅 화면의 '검색 중…·열람 중…' 표시용(docs/74 §7). 평가 경로는 쓰지 않는다.
    seed: (context, sources) — 호출자가 이미 1차 검색을 했으면 넘긴다.
    records: 기록물 도구 사용 — None이면 서버 설정(KURE_RECORDS_ENABLED), False면 끈다."""
    bun = _bun()
    if not bun:
        print("[agent] ⚠ bun 미발견 — 단발 경로로 강등")
        return None
    hist = [{"role": h.get("role"), "content": h.get("content")}
            for h in (history or []) if h.get("role") in ("user", "assistant") and h.get("content")]
    # 1차 근거 = 서비스 단발 경로와 같은 검색(멀티턴은 condense_query로 독립 검색어) — 기준선 이상 보장
    # seed=(context, sources) — 채팅 경로가 이미 같은 검색을 했으면 재사용(중복 검색 방지)
    kb = kb_on()
    # 통합 지식 1차 근거(카드·대표 페이지)는 원문 검색과 동시에 받는다 — 멀티턴 검색어 재작성(LLM)은 한 번만
    q_search = rag_core.condense_query(question, hist) if (seed is None or kb) and hist else question
    kb_fut = None
    if kb:
        import kure_kb
        kb_fut = _KB_POOL.submit(kure_kb.seed, q_search)
    if seed is not None:
        context0, srcs0 = seed
    else:
        context0, srcs0 = rag_core.retrieve(q_search)
    rec_on = records_on(records)
    hint = citation_hint(context0, srcs0)   # 조문 후보 힌트는 원문 근거로만(카드 덧붙이기 전)
    n_kb = 0
    if kb_fut is not None:
        # 관련 정리 카드·대표 페이지를 원문 뒤에 붙인다(원문이 앞, 카드는 '담당자 확인 전' 표지). 실패는 빈 결과
        try:
            kb_blocks, kb_srcs = kb_fut.result(timeout=60)
        except Exception as e:  # noqa: BLE001
            print(f"[agent] ⚠ 통합 지식 1차 근거 실패(기존 근거로 계속): {type(e).__name__}")
            kb_blocks, kb_srcs = [], []
        # 통합 검색의 원문 단락 가운데 기존 검색에 이미 있는 조문은 뺀다(같은 조를 두 번 싣지 않음)
        have = {(re.sub(r"\s+", "", s.get("규정명") or ""), re.sub(r"\s+", "", s.get("조") or "")) for s in srcs0}
        keep = [i for i, s in enumerate(kb_srcs) if s.get("kind") != "article"
                or (re.sub(r"\s+", "", s.get("규정명") or ""), re.sub(r"\s+", "", s.get("조") or "")) not in have]
        kb_blocks, kb_srcs = [kb_blocks[i] for i in keep], [kb_srcs[i] for i in keep]
        if kb_blocks:
            context0 = SEP.join([b for b in [context0] if (b or "").strip()] + kb_blocks)
            srcs0 = list(srcs0) + kb_srcs
            n_kb = len(kb_blocks)
    payload = {
        "seed": {"context": context0, "sources": srcs0, "hint": hint, "kb": n_kb},
        "temperature": 0.1,
        "checkPrompt": CHECK_PROMPT, "finalPrompt": FINAL_PROMPT + (KB_FINAL if kb else ""),
        **({"verifyPrompt": VERIFY_PROMPT + (KB_VERIFY if kb else "")} if VERIFY else {}),
        "question": question, "history": hist, "system": system_prompt(rec_on, kb),
        "records": rec_on, "recordsFinal": RECORDS_RULES, "recordsVerify": RECORDS_VERIFY,
        "maxRecordSearch": 2, "maxRecordRead": 2, "kb": kb,
        "api": API_BASE.format(port=port), "token": TOKEN,
        "model": {"baseUrl": LLM_BASE, "id": LLM, "contextWindow": CTX, "maxTokens": 2048},
        "maxToolCalls": KB_MAX_TOOLS if kb else MAX_TOOLS, "agentDir": str(OMP_HOME),
    }
    out = _spawn(bun, payload, on_progress)
    if out is None:
        return None
    # 기록물 도구 호출은 이름·소요·성공 여부만 남긴다(질의·doc_id 비보존 — 평가 파일에도 남지 않게)
    tcs = [({"tool": t.get("tool"), "ms": t.get("ms"), "chars": t.get("chars"), "failed": bool(t.get("failed"))}
            if t.get("tool") in RECORD_TOOLS else t) for t in out.get("toolCalls", [])]
    trace = {"tool_calls": tcs, "ms": out.get("ms"), "llm": LLM, "records": rec_on, "kb": kb, "kb_seed": n_kb}
    if out.get("error"):
        print(f"[agent] ⚠ {out['error'][:300]}")
        return None
    evidence = [e for e in out.get("evidence", []) if (e.get("context") or "").strip()]
    raw = (out.get("answer") or "").strip()
    # ⛔ 근거 0건 답변은 받지 않는다 — 근거 없이 쓴 답은 정의상 [근거] 밖이다(절대 규칙 1).
    if not raw or not any(e.get("sources") for e in evidence):
        print(f"[agent] ⚠ 빈 답변 또는 근거 0건(도구 {len(trace['tool_calls'])}회) — 단발 경로로 강등")
        return None
    trace["seed_hint"] = payload["seed"]["hint"]
    trace["check"] = (out.get("checkNote") or "")[:1500]   # 점검 턴 기록(평가·디버깅용 — 답변엔 미포함)
    trace["nudged"] = bool(out.get("nudged"))   # 계획만 쓰고 도구를 안 불러 1회 재촉했는가
    trace["verified"] = bool(out.get("draft"))   # 검증 턴을 거쳤는가
    trace["revised"] = bool(out.get("draft")) and out.get("draft") != out.get("answer")
    trace["absent"] = out.get("absent") or []
    context = "\n\n---\n\n".join(e["context"] for e in evidence)
    srcs = _dedup([s for e in evidence for s in (e.get("sources") or [])])
    raw = strip_unsourced_links(raw, context)
    ans = rag_core._ensure_disclaimer(rag_core._ensure_enum_note(question, rag_core._postprocess(raw)))
    note = rag_core.post_answer_notes(question, ans, context, srcs)   # 수치·귀속·주제 게이트(근거=실제 읽은 것)
    if note:
        ans = ans.rstrip() + "\n\n" + note
    # 기록물 호출이 실패했으면 결정적으로 알린다(답변은 규정만으로 이미 완성 — 멈추지 않는다)
    if any(t.get("failed") for t in tcs if t.get("tool") in RECORD_TOOLS) and RECORDS_FAIL_NOTE not in ans:
        ans = ans.rstrip() + "\n\n" + RECORDS_FAIL_NOTE
    return {"answer": ans, "context": context, "srcs": srcs, "trace": trace}
