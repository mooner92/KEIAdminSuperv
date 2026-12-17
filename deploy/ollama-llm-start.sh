#!/usr/bin/env bash
# kei-ollama-llm 시작 래퍼 (docs/15 §10.2 — ecosystem.llm-ollama.config.js가 부른다).
#
# 부팅 직후에는 PM2가 모든 앱을 한꺼번에 띄운다. Qwen4는 올라가는 순간 남은 GPU 자리에 맞춰 나뉘는데,
# 두 장이 다 비어 있으면 GPU0을 거의 다 채운다 → 뒤이어 임베딩(기본 cuda:0, API마다 약 2.4GB)이 자리를 못 얻는다.
# 그래서 **켜진 지 10분이 안 됐으면** 2분 기다렸다가 서버를 띄운다 — 그 사이 API들이 임베딩·리랭커를 먼저 올린다
# (Tincase 병합도 2026-12-17부터 이 서버를 같이 쓴다 — 따로 올리는 모델이 없다). Qwen4는 첫 요청(API의 상주 핑, 240초 주기 · 또는 첫 질문)에 올라간다.
# 평소 재시작(크래시·pm2 restart)은 기다리지 않는다.
up=$(cut -d. -f1 /proc/uptime)
if [ "${up:-0}" -lt 600 ]; then
  echo "[kei-ollama-llm] 부팅 직후(가동 ${up}초) — API가 GPU를 먼저 잡도록 120초 기다린다"
  sleep 120
fi
exec /home/mhchoi/ollama-0.40.22/bin/ollama serve
