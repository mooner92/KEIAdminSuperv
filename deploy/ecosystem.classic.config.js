/**
 * PM2 — **3100 = 예전 화면(초록 디자인) 운영본** (2026-12-14, v1.15.0 회색 리디자인과 함께).
 *
 *   웹 3100 → RAG API 9001(운영) · 화면 = /home/mhchoi/horong-classic/web/out
 *
 * 운영자 결정(2026-12-14): "이거 디자인 3101에 병합하자 … 지금 3101은 3100에서 운영하도록" →
 * 새 디자인은 3101, 바로 전까지 3101에서 돌던 화면은 3100에서 **실제 데이터로** 계속 운영한다.
 * - 화면은 v1.15.0 직전 운영 빌드(kei-dev-0703/web/out, 2026-10-23 빌드)를 그대로 복사한 것 — 다시 빌드하지 않는다.
 *   그래서 문서·새로워진 점 내용도 그 시점에 멈춰 있다. API(9001)는 운영과 같아 계정·채팅·답변은 3101과 같다.
 * - 로그인 게이트 세션키는 운영과 같은 파일을 읽는다(경로만 — 키 값은 여기 두지 않는다).
 *   같은 호스트면 포트가 달라도 쿠키를 같이 쓰므로 3101에서 로그인하면 3100에서도 로그인 상태다.
 * - ⛔ 이제 3100은 **실데이터**다 — `web/verify-*.mjs`를 3100에 돌리지 않는다(기본 주소는 3199 미리보기).
 * - 테스트 웹(kei-guide-test)은 3102로 옮겨 평소 꺼 둔다(deploy/ecosystem.test.config.js). API 9000은 그대로.
 *
 *   pm2 start /home/mhchoi/kei-dev-0703/deploy/ecosystem.classic.config.js
 *
 * 되돌리기(3100을 테스트 웹으로): pm2 delete kei-guide-classic →
 *   test 설정의 kei-guide-test PORT를 3100으로 → pm2 start deploy/ecosystem.test.config.js --only kei-guide-test
 */
const SITE = "/home/mhchoi/horong-classic/web";

module.exports = {
  apps: [
    {
      name: "kei-guide-classic",
      script: `${SITE}/server.js`, // 운영 kei-guide와 같은 의존성0 정적 서버 + 로그인 게이트(docs/44)
      interpreter: "node",
      cwd: SITE,
      instances: 1,
      exec_mode: "fork",
      autorestart: true,
      max_restarts: 10,
      watch: false,
      env: {
        HOST: "0.0.0.0",
        PORT: "3100",
        RAG_PORT: "9001",
        APP_SECRET_FILE: "/home/mhchoi/kei-dev-0703/tools/.app_secret",
      },
    },
  ],
};
