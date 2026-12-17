/**
 * PM2 — 답변 LLM Ollama(kei-ollama-llm, 0.0.0.0:11437). docs/15 §10.
 *
 * 2026-12-16 교체: Qwen3.5-9B 세 벌(서비스 11436 kei-ollama-v031 · 에이전트 11438 kei-ollama-agent ·
 *   Tincase 11437 tincase-ollama) → **Qwen4-35B-A3B 한 벌**. 호롱 서비스·에이전트 답변과 **Tincase 병합**(2026-12-17~)이
 *   같은 러너를 쓴다. 포트가 11437인 이유: Tincase 컨테이너가 부르는 주소(host.docker.internal:11437)이고 방화벽이 이 포트만
 *   도커 대역(172.16.0.0/12)에 열어 두었다 — 0.0.0.0 바인딩이지만 사내망(192.168.x)에서는 닿지 않는다(Tincase DEPLOY §9.2).
 *
 * ⚠ 러너는 하나만 상주한다(MAX_LOADED_MODELS=1 — GPU에 두 벌 올릴 자리가 없다). 그래서
 *   **모든 호출이 같은 모델 이름 · 같은 num_ctx**여야 한다. num_ctx가 다른 요청이 오면 Ollama는 모델을
 *   내리고 다시 올린다(2026-12-16 실측 23~26초, docs/15 §10). 호롱 코드는 num_ctx를 보내지 않는다 →
 *   서버 기본값(OLLAMA_CONTEXT_LENGTH)을 쓴다. 에이전트용 32K 별칭(kei-qwen35-agent)은 더 이상 없다 —
 *   서버 기본값이 32K라 같은 이름으로 부른다. Tincase는 num_ctx를 보내므로 compose의 MERGE_MODEL_NUM_CTX를
 *   이 값과 같게 둔다(Tincase HM-62) — 이 값을 바꾸면 Tincase compose도 바꾼다.
 * ⚠ 모델 폴더는 Qwen4만 든 새 폴더다. 옛 이름(Qwen3.5)으로 부르면 404로 바로 실패한다 — 그 요청이
 *   Qwen4를 밀어내고 다른 모델을 올리는 것보다 낫다. 옛 모델은 /home/mhchoi/.ollama-test/models에 그대로 있다(롤백용).
 *
 * GPU(Quadro RTX 6000 ×2, 2026-12-16 실측): 가중치 약 20.2GB가 두 장에 나뉘고(층 42/42 GPU),
 *   n-gram 표(per_layer_token_embd, 13.1GB)는 llama.cpp가 CPU 메모리에 둔다(조회만 하는 표라 속도 영향 없음).
 *   KV는 32K × 2슬롯에 약 1.6GB. **임베딩·리랭커(API)를 먼저 올리고 이 모델을 마지막에 올린다** —
 *   올라갈 때 남은 자리에 맞춰 나뉘므로, 먼저 올라가면 나중에 뜨는 API가 GPU 자리를 못 얻는다.
 *   재부팅 때는 PM2가 한꺼번에 띄우므로 시작 래퍼(ollama-llm-start.sh)가 부팅 직후에만 120초 기다린다.
 * ⛔ 외부망 불필요(모델은 이미 OLLAMA_MODELS에 있다). Ollama 공식 저장소(R2)는 사내망에서 막혀 있다 —
 *   모델은 Hugging Face판(hf.co/lmstudio-community/Qwen4-35B-A3B-GGUF:Q4_K_M)을 받았다.
 *
 *   pm2 start /home/mhchoi/kei-dev-0703/deploy/ecosystem.llm-ollama.config.js
 *   확인: curl -s 127.0.0.1:11437/api/ps  (size_vram ≈ 20GB · expires_at 먼 미래 · context_length 32768)
 */
module.exports = {
  apps: [
    {
      name: "kei-ollama-llm",
      // 부팅 직후에만 120초 기다렸다가 `ollama serve`(ollama-llm-start.sh — GPU 순서, 위 주석)
      script: "/home/mhchoi/kei-dev-0703/deploy/ollama-llm-start.sh",
      interpreter: "/bin/bash",
      cwd: "/home/mhchoi",
      autorestart: true,
      max_restarts: 10,
      watch: false,
      env: {
        OLLAMA_HOST: "0.0.0.0:11437", // 호롱(루프백)·Tincase 컨테이너(host.docker.internal) — 방화벽은 도커 대역만
        OLLAMA_MODELS: "/home/mhchoi/.ollama-q4/models",
        OLLAMA_CONTEXT_LENGTH: "32768", // 서비스·에이전트 공통(에이전트가 32K 필요). 호출하는 쪽은 num_ctx를 보내지 않는다
        OLLAMA_KEEP_ALIVE: "-1",
        OLLAMA_MAX_LOADED_MODELS: "1",
        OLLAMA_NUM_PARALLEL: "2", // 동시 2요청(호롱 서비스·에이전트·Tincase). 슬롯 하나당 KV 약 0.8GB
        OLLAMA_NO_CLOUD: "1",
      },
    },
  ],
};
