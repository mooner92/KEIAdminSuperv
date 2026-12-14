// 채팅 화면 표시 판정 회귀(lib/chatDisplay) — 거절 배너 판정 · 진행 단계 문구.
//   실행: cd web && node --experimental-strip-types scripts/test-chat-display.mts
//   (선택) PROGRESS_LABELS_JSON=<파일> — 백엔드 agent_core.progress_label이 실제로 만든 [{stage,label}] 목록도 함께 검사
import fs from "node:fs";
import { isRefusalHead, isRefusedMessage, progressText, stepSummary } from "../lib/chatDisplay.ts";

const fails: string[] = [];
const ok = (c: boolean, m: string) => { console.log((c ? "✅ " : "❌ ") + m); if (!c) fails.push(m); };
const OLD_BANNER_RE = /확인되지\s*않|확인할\s*수\s*없/; // 0f3f1d4 이전 화면: 답변 전체에서 검색

// ── 거절 판정 ──
const CLARIFY = "ℹ️ **업무 확인 요청**: 질문하신 업무는 별표에서 하나의 업무 행으로 특정되지 않습니다. 아래 중 어느 업무인지 알려 주시면 다시 확인해 드릴게요.";
const CURRENCY = "⚠️ **현행 여부 확인**: 「위임전결규정」(현행 여부 확인필요 문서)";
const partial = [
  "**계약 변경 승인 업무에 대한 해당 금액 기준 전결권자는 위임전결규정 별표에서 확인되지 않습니다.**",
  "별표에는 이름이 비슷한 다른 업무 행만 있고, 그 행에는 금액구간이 없습니다.",
  "", CURRENCY, "", CLARIFY,
].join("\n");
const partialBody = "**물품 구입 전결권자는 부서장입니다.** [위임전결규정 별표]\n\n다만 협의 대상 부서는 별표에서 확인되지 않습니다.";
const full = "**규정에서 확인되지 않습니다.**\n\n질문하신 내용은 검색된 규정 근거에 없습니다. 담당 부서에 문의해 주세요.";
const noteThenFull = `${CURRENCY}\n\n**규정에서 확인할 수 없습니다.** 근거에 해당 내용이 없습니다.`;
const positive = "**국내출장 복명서는 출장 종료 후 정해진 기한 안에 제출합니다.** [여비규정 제33조]";

ok(isRefusedMessage({ content: partial, refused: false }) === false, "부분 미확인+업무 확인 요청, refused=false → 배너 없음");
ok(isRefusedMessage({ content: partial, refused: undefined }) === false, "부분 미확인+업무 확인 요청, refused 없음(근사) → 배너 없음");
ok(isRefusedMessage({ content: full, refused: true }) === true, "전체 거절, refused=true → 배너 유지");
ok(isRefusedMessage({ content: full, refused: undefined }) === true, "전체 거절, refused 없음(근사) → 배너 유지");
ok(isRefusedMessage({ content: noteThenFull, refused: undefined }) === true, "경고 노트 뒤 전체 거절(근사) → 배너 유지");
ok(isRefusedMessage({ content: positive, refused: undefined }) === false, "일반 답변(근사) → 배너 없음");
ok(isRefusedMessage({ content: full, refused: false }) === false, "서버 판정이 우선(refused=false면 문구와 무관하게 배너 없음)");
ok(isRefusedMessage({ content: positive, refused: true }) === true, "서버 판정이 우선(refused=true)");
// 옛 메시지(refused 없음) — 이전 화면과 달라지는 경우는 '결론 줄이 아닌 본문 일부의 미확인'뿐
ok(OLD_BANNER_RE.test(partialBody) && !isRefusalHead(partialBody), "차이: 결론은 답, 본문 일부 미확인 → 이전 화면 배너 / 새 근사 배너 없음");
for (const [t, name] of [[full, "전체 거절"], [noteThenFull, "노트 뒤 전체 거절"], [positive, "일반 답변"]] as const)
  ok(OLD_BANNER_RE.test(t) === isRefusalHead(t), `옛 메시지 동일 결과: ${name}`);

// ── 진행 단계 문구 ──
const P = (stage: string, label: string) => progressText({ stage, label });
ok(P("start", "질문을 살펴보는 중…") === "질문을 살펴보는 중…", "start");
ok(P("seed", "관련 규정 3건을 찾았어요") === "관련 규정 3건을 찾았어요", "seed 건수 유지");
ok(P("seed", "관련 규정 13건 · 통합 지식 3건을 찾았어요") === "관련 규정 13건 · 통합 지식 3건을 찾았어요", "seed — 통합 지식 건수 유지");
ok(P("seed", "관련 규정 5건 · 통합 지식 0건을 찾았어요") === "관련 규정 5건을 찾았어요", "seed — 통합 지식 0건은 말하지 않음");
ok(progressText({ stage: "seed", label: "관련 규정 4건을 찾았어요", kb: 2 }) === "관련 규정 4건 · 통합 지식 2건을 찾았어요", "seed — kb 필드만 따로 와도 반영");
ok(P("check", "근거가 충분한지 점검하는 중…") === "근거가 충분한지 점검하는 중…", "check");
const q = P("tool", "‘위탁연구 변경 승인 전결 금액’(으)로 규정을 더 찾는 중…");
ok(q === "관련 규정을 더 찾는 중…" && !q.includes("‘") && !q.includes("위탁연구"), "검색 단계 — 내부 검색어 비노출");
ok(P("tool", "여비규정 별표 2 원문을 읽는 중…") === "여비규정 별표 2 원문을 읽는 중…", "원문 열람 — 규정명·조문 유지");
ok(P("tool", "위임전결규정 제3조의2 원문을 읽는 중…") === "위임전결규정 제3조의2 원문을 읽는 중…", "원문 열람 — 조의N");
ok(P("tool", "여비규정 목차를 살펴보는 중…") === "여비규정 목차를 살펴보는 중…", "목차");
for (const bad of ["/home/mhchoi/KEI-행정가이드/20_규정원문/여비규정.md", "2300_위임전결규정", "data05 여비규정",
                   "192.168.1.105:8771 여비규정", "https://x 여비규정", "search_regs 여비규정", "sk-abc123 여비규정"]) {
  const t = P("tool", `${bad} 원문을 읽는 중…`);
  ok(t === "규정 원문을 읽는 중…", `원문 열람 — 위험 이름 일반화: ${bad.slice(0, 18)}`);
}
ok(P("tool", "HTTPStatusError 403 Forbidden /v1/records/search") === "규정을 살펴보는 중…", "알 수 없는 도구 라벨(오류 원문) → 일반 문구");
ok(P("answer", "x") === "답변을 작성하는 중…" && P("verify", "x") === "답변을 근거와 대조해 검증하는 중…", "answer·verify");
ok(P("fallback", "기본 방식으로 답변하는 중…") === "기본 방식으로 답변하는 중…", "fallback");
ok(P("weird", "생각: 사용자가 아마…") === "처리하는 중…", "모르는 단계 → 일반 문구(서버 문구 미사용)");

// 화면에 나갈 수 있는 문구 전체 — 영문·경로·주소·따옴표 검색어가 없어야 한다
const BANNED = /[A-Za-z]|\/|:\d|‘|’|data0\d/;
const samples = ["start", "seed", "check", "answer", "verify", "fallback", "x"].map((s) => P(s, "‘q’ /home a:1"))
  .concat([P("tool", "‘q’(으)로 규정을 더 찾는 중…"), P("tool", "a/b 원문을 읽는 중…"), P("tool", "a 목차를 살펴보는 중…")]);
ok(samples.every((t) => !BANNED.test(t)), "모든 단계 문구 — 영문·경로·포트·검색어 따옴표 없음");

// ── 끝난 답변 위 요약 한 줄 ──
const T = (stage: string, label: string, kb?: number) => ({ stage, label: progressText({ stage, label, kb }) });
const run = [T("start", ""), T("seed", "관련 규정 13건 · 통합 지식 3건을 찾았어요"), T("check", ""),
  T("tool", "‘q’(으)로 규정을 더 찾는 중…"), T("tool", "복무규정 제17조의4 원문을 읽는 중…"), T("tool", "여비규정 목차를 살펴보는 중…"),
  T("answer", ""), T("verify", "")];
ok(stepSummary(run) === "규정 13건·통합 지식 3건 찾음 · 1번 더 찾음 · 원문 1건 읽음 · 목차 1곳 살펴봄 · 검증함", "요약 — 셀 수 있는 것만 짧게");
ok(stepSummary([T("start", ""), T("seed", "관련 규정 3건을 찾았어요"), T("answer", "")]) === "규정 3건 찾음", "요약 — 통합 지식 없음");
ok(stepSummary([]) === "답변 준비 과정", "요약 — 단계 없음");
ok(!BANNED.test(stepSummary(run)), "요약 — 영문·경로·검색어 없음");

// (선택) 백엔드가 실제로 만든 라벨
const real = process.env.PROGRESS_LABELS_JSON;
if (real) {
  const rows = JSON.parse(fs.readFileSync(real, "utf-8")) as { stage: string; label: string; expect?: string }[];
  for (const r of rows) {
    const t = progressText(r);
    ok(!BANNED.test(t) && (!r.expect || t === r.expect), `백엔드 라벨 → ${t}`);
  }
}

console.log(fails.length ? `\n❌ ${fails.length}건 실패` : "\n✅ 전부 통과");
process.exit(fails.length ? 1 : 0);
