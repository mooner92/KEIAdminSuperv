#!/usr/bin/env python3
"""test_llm_model_flags.py — 답변 모델 이름에 따른 '사고 끄기' 스위치(docs/15 §10). 모델·Chroma 미로딩.

지키는 것:
  · Qwen4-35B-A3B는 기본이 사고 on이다. 2026-12-16 교체 때 NO_THINK 자동 판정이 'qwen3'만 봐서
    Qwen4가 사고를 켠 채 답할 뻔했다(A/B 첫 실행에서 발견) → qwen4도 자동 on.
  · 사고 끄기는 요청 파라미터(reasoning_effort:none + think:false)로 — '/no_think' 지시는 붙이지 않는다.
  · 공백결함 정규화(_tighten_spacing)는 Qwen3.5 전용 — Qwen4에는 켜지지 않는다.
  · RAG_NO_THINK=0이면 모델과 상관없이 끈다(강제 토글).

rag_core의 판정은 import 때 env로 한 번 정해지므로 모델마다 새 프로세스로 확인한다.
실행: .venv/bin/python tools/test_llm_model_flags.py
"""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROBE = (
    "import json, rag_core as r\n"
    "print(json.dumps({'no_think': r.NO_THINK, 'qwen35': r.QWEN35, 'think_param': r.THINK_PARAM,"
    " 'extra': r._gen_extra()}))"
)
QWEN35 = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"
QWEN4 = "hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M"


def flags(model: str, **env) -> dict:
    e = {k: v for k, v in os.environ.items() if k not in ("RAG_NO_THINK", "RAG_GEN_EXTRA")}
    e.update({"LLM_MODEL": model, **env})
    out = subprocess.run([sys.executable, "-c", PROBE], cwd=HERE, env=e, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-800:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_qwen4_thinks_off_by_param():
    f = flags(QWEN4)
    assert f["no_think"] is True, "Qwen4는 기본이 사고 on — 자동으로 꺼야 한다"
    assert f["think_param"] is True
    assert f["extra"].get("reasoning_effort") == "none" and f["extra"].get("think") is False
    assert f["qwen35"] is False, "공백결함 정규화는 Qwen3.5 전용"


def test_qwen35_unchanged():
    f = flags(QWEN35)
    assert f["no_think"] is True and f["qwen35"] is True and f["think_param"] is True
    assert f["extra"].get("reasoning_effort") == "none" and f["extra"].get("think") is False


def test_other_model_leaves_thinking_alone():
    f = flags("some-other-model:7b")
    assert f["no_think"] is False
    assert "reasoning_effort" not in f["extra"] and "think" not in f["extra"]


def test_force_toggle_off():
    f = flags(QWEN4, RAG_NO_THINK="0")
    assert f["no_think"] is False
    assert "reasoning_effort" not in f["extra"]


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"✅ {name}")
            except AssertionError as e:
                fails += 1
                print(f"❌ {name}: {e}")
    sys.exit(1 if fails else 0)
