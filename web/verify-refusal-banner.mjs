// 거절 배너·진행 단계 실렌더 검증(2026-10-23 chat362) — API는 전부 브라우저에서 가짜 응답(route)으로 대체.
// 로그인·DB·실제 대화 무접촉. 서버는 빌드 산출물만 서빙(게이트 그대로 — '/'·정적 자원만 공개).
// 대상 빌드에 lib/chatDisplay(0b2fa19 이후)가 들어 있어야 한다 — 예: 별도 위치 빌드를 루프백 임시 포트로 띄워 검증.
//   실행: VERIFY_BASE=http://127.0.0.1:3199 FLAGS_JSON=<공개 GET /app/flags 응답 JSON> node verify-refusal-banner.mjs
import fs from "node:fs";
import { chromium } from "playwright";

const BASE = process.env.VERIFY_BASE || "http://localhost:3199";
const SHOT = process.env.SHOT_DIR || "/tmp";
const FLAGS = process.env.FLAGS_JSON ? JSON.parse(fs.readFileSync(process.env.FLAGS_JSON, "utf-8")) : {};
const fails = [];
const ok = (c, m) => { console.log((c ? "✅ " : "❌ ") + m); if (!c) fails.push(m); };
const BANNER = "규정에서 확인되지 않아 답을 드리지 않았어요";
const HANDOFF = "문서 밖 내용이면 담당 부서에 문의해 보세요";
const MONEY = "금액·한도가 포함된 답변입니다";
const CURRENCY = "⚠️ **현행 여부 확인**: 「위임전결규정」(현행 여부 확인필요 문서) — 규정 검색 목록에서 현행 근거로 확정되지 않은 문서로 분류돼 있습니다.";
const CLARIFY = "ℹ️ **업무 확인 요청**: 질문하신 업무(「계약」·「변경」·「승인」)는 위임전결규정 별표에서 하나의 업무 행으로 특정되지 않습니다. 아래 중 어느 업무인지 알려 주시면 다시 확인해 드릴게요.";
const src = (조, snippet, extra = {}) => ({ 규정명: "위임전결규정", 조, 분류: "", tag: `위임전결규정 ${조}`, snippet, distance: 0.2, type: "regulation", ...extra });
const SRCS = [src("별표", "[전결 업무 확인 필요 — 위임전결규정 별표 대조]", { approval_scope: "unmatched" }),
              src("별표", "가.원인행위 > 물품 구입 → 부서장/센터장"), src("제3조", "전결권자의 범위")];
const now = 1761200000;
const msg = (id, role, content, extra = {}) => ({ id, role, content, sources: role === "assistant" ? SRCS : [], created_at: now, ...extra });
const PARTIAL = `**계약 변경 승인 업무의 500만원 기준 전결권자는 위임전결규정 별표에서 확인되지 않습니다.**\n이름이 비슷한 다른 업무 행에는 금액구간이 없습니다. [위임전결규정 별표]\n\n${CURRENCY}\n\n${CLARIFY}`;
const FULL = "**규정에서 확인되지 않습니다.**\n\n질문하신 내용은 검색된 규정 근거에 없습니다. 담당 부서에 문의해 주세요.";
const OLD_PARTIAL = "**물품 구입 500만원의 전결권자는 부서장/센터장입니다.** [위임전결규정 별표]\n\n다만 협의 대상 부서는 별표에서 확인되지 않습니다.";
const CHATS = {
  11: [msg(101, "user", "계약 변경 승인 500만원 전결권자?"), msg(102, "assistant", PARTIAL, { refused: false })],
  12: [msg(201, "user", "명상실 예약은?"), msg(202, "assistant", FULL, { refused: true })],
  13: [msg(301, "user", "물품 구입 500만원 전결권자?"), msg(302, "assistant", OLD_PARTIAL)], // refused 없음(옛 응답 형태)
};
const sse = (evs) => evs.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");
let streamBody = "";

const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
await p.route("**/api/**", (route) => {
  const u = new URL(route.request().url()); const path = u.pathname.replace(/^\/api\/app/, "");
  const json = (o, s = 200) => route.fulfill({ status: s, contentType: "application/json", body: JSON.stringify(o) });
  if (path === "/auth/me") return json({ id: 1, username: "render-test" });
  if (path === "/flags") return json(FLAGS);
  if (path === "/chats" && route.request().method() === "GET")
    return json(Object.keys(CHATS).map((id) => ({ id: +id, title: `t${id}`, created_at: now, updated_at: now })));
  const m = path.match(/^\/chats\/(\d+)$/);
  if (m && CHATS[m[1]]) return json({ session: { id: +m[1], title: `t${m[1]}`, created_at: now, updated_at: now }, messages: CHATS[m[1]] });
  if (/^\/chats\/\d+\/messages$/.test(path) && u.searchParams.get("stream") === "1") {
    if (streamBody === "HANG") return; // 응답 보류 — 중단 버튼 시험
    return route.fulfill({ status: 200, contentType: "text/event-stream", body: streamBody });
  }
  return json({ detail: "mock" }, 404);
});
// 근거 패널 — 답변의 '근거 N개 · 조문 보기' 버튼을 눌러 연 뒤, 제목(근거 조문|참고 검색 결과)이 있는 aside만 읽는다
const panelText = async () => {
  const btn = p.locator("button", { hasText: "조문 보기" }).last();
  if (await btn.count()) { await btn.click(); await p.waitForTimeout(600); }
  const a = p.locator("aside").filter({ hasText: /근거 조문|참고 검색 결과/ }).first();
  return (await a.count()) ? await a.innerText() : "";
};
async function open(id) {
  await p.goto(`${BASE}/?chat=${id}`, { waitUntil: "load" });
  await p.waitForTimeout(2500);
}

// ① 부분 미확인 + 업무 확인 요청(refused=false) — 배너·부서 문의 없음, 근거 목록·현행 경고·금액 안내 유지
await open(11);
let panel = await panelText();
let body = await p.locator("body").innerText();
ok(!panel.includes(BANNER), "① 부분 미확인 — 근거 패널 거절 배너 없음");
ok(!body.includes(HANDOFF), "① 부분 미확인 — 부서 문의 안내 없음");
ok(panel.includes("근거 조문") && (panel.match(/위임전결규정/g) || []).length >= 3, "① 근거 목록 3건·제목 '근거 조문' 유지");
ok(body.includes("현행 여부 확인"), "① 현행 확인 경고 노트 표시");
ok(body.includes("업무 확인 요청"), "① 업무 확인 요청 노트 표시");
ok(body.includes(MONEY), "① 금액 안내 문구 표시");
await p.screenshot({ path: `${SHOT}/rb-1-partial.png` });

// ② 전체 거절(refused=true) — 배너·부서 문의 유지
await open(12);
panel = await panelText(); body = await p.locator("body").innerText();
ok(panel.includes(BANNER), "② 전체 거절 — 근거 패널 거절 배너 유지");
ok(panel.includes("참고 검색 결과"), "② 전체 거절 — 패널 제목 '참고 검색 결과'");
ok(body.includes(HANDOFF), "② 전체 거절 — 부서 문의 안내 유지");
await p.screenshot({ path: `${SHOT}/rb-2-full.png` });

// ③ refused 없는 옛 응답 — 결론은 답, 본문 일부만 미확인 → 배너 없음(이전 화면은 배너가 떴음 — 의도된 차이)
await open(13);
panel = await panelText(); body = await p.locator("body").innerText();
ok(panel.includes("근거 조문"), "③ 옛 응답 — 패널 열림·제목 '근거 조문'");
ok(!panel.includes(BANNER), "③ 옛 응답(refused 없음)·결론은 답 — 거절 배너 없음(결론 기준 근사)");
ok(body.includes(HANDOFF), "③ 옛 응답 — 부서 문의 안내는 이전 규칙(본문 전체) 그대로 표시");

// ④ 진행 단계 — 검색어 비노출, 안전한 규정명만, 완료 전까지 목록 유지
await open(11);
streamBody = sse([
  { type: "progress", stage: "start", label: "질문을 살펴보는 중…" },
  { type: "progress", stage: "seed", label: "관련 규정 3건을 찾았어요" },
  { type: "progress", stage: "check", label: "근거가 충분한지 점검하는 중…" },
  { type: "progress", stage: "tool", label: "‘계약 변경 승인 전결 금액 내부검색어’(으)로 규정을 더 찾는 중…" },
  { type: "progress", stage: "tool", label: "위임전결규정 별표 1 원문을 읽는 중…" },
  { type: "progress", stage: "tool", label: "KEI-행정가이드/20_규정원문/2… 원문을 읽는 중…" },
]);
await p.fill('textarea[placeholder^="행정 업무"]', "진행 단계 시험");
await p.click('button[aria-label="보내기"]');
await p.waitForTimeout(2000);
const steps = await p.locator('ol[aria-label="답변 준비 과정"] li').allInnerTexts();
const joined = steps.join(" | ");
console.log("   단계:", joined);
ok(steps.length >= 5, "④ 진행 목록 표시");
ok(joined.includes("관련 규정을 더 찾는 중…") && !joined.includes("내부검색어") && !joined.includes("‘"), "④ 검색 단계 — 검색어 비노출");
ok(joined.includes("위임전결규정 별표 1 원문을 읽는 중…"), "④ 안전한 규정명·조문은 표시");
ok(!/KEI-|20_|\//.test(joined) && joined.includes("규정 원문을 읽는 중…"), "④ 경로형 이름 → 일반 문구");
await p.screenshot({ path: `${SHOT}/rb-4-progress.png` });

// ⑤ 완료 — 목록이 사라지고 답으로 교체
await open(11);
const DONE_MSG = msg(902, "assistant", "**답변 완료 시험입니다.** [위임전결규정 제3조]", { refused: false });
streamBody = sse([
  { type: "progress", stage: "start", label: "질문을 살펴보는 중…" },
  { type: "progress", stage: "answer", label: "답변을 작성하는 중…" },
  { type: "meta", sources: SRCS, user: msg(901, "user", "완료 시험") },
  { type: "delta", t: "**답변 완료 시험입니다.** [위임전결규정 제3조]" },
  { type: "done", assistant: DONE_MSG, session: null, suggestions: [] },
]);
await p.fill('textarea[placeholder^="행정 업무"]', "완료 시험");
await p.click('button[aria-label="보내기"]');
await p.waitForTimeout(2000);
ok(await p.locator('ol[aria-label="답변 준비 과정"]').count() === 0, "⑤ 완료 — 진행 목록 사라짐");
ok((await p.locator("body").innerText()).includes("답변 완료 시험입니다"), "⑤ 완료 — 답변 표시");

// ⑥ 강등(fallback) 후 완료 — 목록 사라짐
await open(11);
streamBody = sse([
  { type: "progress", stage: "start", label: "질문을 살펴보는 중…" },
  { type: "progress", stage: "fallback", label: "기본 방식으로 답변하는 중…" },
  { type: "meta", sources: SRCS, user: msg(911, "user", "강등 시험") },
  { type: "delta", t: "**강등 경로 답변입니다.**" },
  { type: "done", assistant: msg(912, "assistant", "**강등 경로 답변입니다.**", { refused: false }), session: null, suggestions: [] },
]);
await p.fill('textarea[placeholder^="행정 업무"]', "강등 시험");
await p.click('button[aria-label="보내기"]');
await p.waitForTimeout(2000);
ok(await p.locator('ol[aria-label="답변 준비 과정"]').count() === 0, "⑥ 강등 후 완료 — 진행 목록 사라짐");

// ⑦ 오류 — 목록 대신 오류 안내
await open(11);
streamBody = sse([
  { type: "progress", stage: "start", label: "질문을 살펴보는 중…" },
  { type: "error", err: "생성 모델에 연결하지 못했습니다" },
]);
await p.fill('textarea[placeholder^="행정 업무"]', "오류 시험");
await p.click('button[aria-label="보내기"]');
await p.waitForTimeout(2000);
ok(await p.locator('ol[aria-label="답변 준비 과정"]').count() === 0, "⑦ 오류 — 진행 목록 사라짐");
ok((await p.locator("body").innerText()).includes("⚠️ 생성 모델에 연결하지 못했습니다"), "⑦ 오류 — 오류 안내 표시");

// ⑧ 중단 버튼 — 목록 대신 중단 안내
await open(11);
streamBody = "HANG";
await p.fill('textarea[placeholder^="행정 업무"]', "중단 시험");
await p.click('button[aria-label="보내기"]');
await p.waitForTimeout(800);
const stopBtn = p.locator('button[aria-label="응답 수신 중단"]');
ok(await stopBtn.count() > 0, "⑧ 중단 버튼 표시");
if (await stopBtn.count()) await stopBtn.click();
await p.waitForTimeout(1000);
ok(await p.locator('ol[aria-label="답변 준비 과정"]').count() === 0, "⑧ 중단 — 진행 목록 없음");
ok((await p.locator("body").innerText()).includes("중단됨"), "⑧ 중단 — 중단 안내 표시");

await b.close();
console.log(fails.length ? `\n❌ ${fails.length}건 실패` : "\n✅ 전부 통과");
process.exit(fails.length ? 1 : 0);
