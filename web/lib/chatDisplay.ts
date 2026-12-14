// 채팅 화면 표시 판정 — 순수 함수(렌더·네트워크 무관). 시험: scripts/test-chat-display.mts
import type { Message, ProgressStep } from "./api";

// ── 거절 판정 ──────────────────────────────────────────────────────────
// 서버 판정이 없는 메시지용 근사: 결론 줄(첫 실질 문단의 첫 줄)만 본다 — refusal_detect.is_full_refusal과 같은 범위.
export function isRefusalHead(text: string): boolean {
  if ((text || "").includes("ℹ️ **업무 확인 요청**")) return false; // 되묻기 답은 전체 거절 아님
  for (const para of (text || "").trim().split(/\n\s*\n/)) {
    const line = para.trim().split("\n")[0];
    if (line.startsWith("⚠️") || line.startsWith("ℹ️")) continue;
    if ((line.match(/[가-힣]/g) || []).length >= 4) return /확인되지\s*않|확인할\s*수\s*없/.test(line.slice(0, 200));
  }
  return false;
}

// 서버 거부 판정(결론부 기준)을 우선 — 본문 일부의 '확인되지 않습니다'(부분 항목 미확인)를 전체 거절로 보지 않는다.
export function isRefusedMessage(m: Pick<Message, "content" | "refused">): boolean {
  if (typeof m.refused === "boolean") return m.refused;
  return isRefusalHead(m.content || "");
}

// ── 에이전트 진행 단계 문구(docs/74 §7) ─────────────────────────────────
// 서버 라벨을 그대로 쓰지 않고 단계별 사용자용 문구로 다시 만든다. 검색 단계 라벨에는 에이전트가 만든
// 내부 검색어가 들어 있어(‘…’(으)로 규정을 더 찾는 중…) 화면에 내보내지 않는다. 규정명·조문은
// 한글·숫자·괄호류만으로 된 짧은 이름일 때만 보이고, 영문·경로·주소·기호가 섞이면 일반 문구로 바꾼다.
const SAFE_NAME = /^[가-힣0-9 ·ㆍ()「」『』…-]{2,40}$/;

function safeName(s: string): string | null {
  const t = (s || "").replace(/\s+/g, " ").trim();
  return SAFE_NAME.test(t) && (t.match(/[가-힣]/g) || []).length >= 2 ? t : null;
}

export function progressText(st: ProgressStep): string {
  const label = (st.label || "").trim();
  switch (st.stage) {
    case "start":
      return "질문을 살펴보는 중…";
    case "seed": {
      // 서버 라벨: "관련 규정 N건을 찾았어요" 또는 (통합 지식 연결 뒤) "관련 규정 N건 · 통합 지식 M건을 찾았어요".
      // 옛 라벨에 kb 필드만 따로 오면 같은 문구로 맞춘다. 통합 지식 0건은 말하지 않는다.
      const both = label.match(/^관련 규정 (\d{1,3})건 · 통합 지식 (\d{1,3})건을 찾았어요$/);
      if (both) return Number(both[2]) > 0 ? `관련 규정 ${both[1]}건 · 통합 지식 ${both[2]}건을 찾았어요` : `관련 규정 ${both[1]}건을 찾았어요`;
      const m = label.match(/^관련 규정 (\d{1,3})건을 찾았어요$/);
      const kb = typeof st.kb === "number" && st.kb > 0 && st.kb < 1000 ? Math.floor(st.kb) : 0;
      if (m) return kb ? `관련 규정 ${m[1]}건 · 통합 지식 ${kb}건을 찾았어요` : `관련 규정 ${m[1]}건을 찾았어요`;
      return "관련 규정을 찾았어요";
    }
    case "check":
      return "근거가 충분한지 점검하는 중…";
    case "tool": {
      if (label.endsWith("규정을 더 찾는 중…")) return "관련 규정을 더 찾는 중…";
      const read = label.match(/^(.*) 원문을 읽는 중…$/);
      if (read) {
        const n = safeName(read[1]);
        return n ? `${n} 원문을 읽는 중…` : "규정 원문을 읽는 중…";
      }
      const toc = label.match(/^(.*) 목차를 살펴보는 중…$/);
      if (toc) {
        const n = safeName(toc[1]);
        return n ? `${n} 목차를 살펴보는 중…` : "규정 목차를 살펴보는 중…";
      }
      return "규정을 살펴보는 중…";
    }
    case "answer":
      return "답변을 작성하는 중…";
    case "verify":
      return "답변을 근거와 대조해 검증하는 중…";
    case "fallback":
      return "기본 방식으로 답변하는 중…";
    default:
      return "처리하는 중…";
  }
}

// ── 끝난 답변 위 요약 한 줄 ─────────────────────────────────────────────
// progressText로 바꾼 단계 목록에서 셀 수 있는 것만 짧게: "규정 13건·통합 지식 3건 찾음 · 원문 1건 읽음 · 검증함".
// 단계가 없거나 셀 것이 없으면 "답변 준비 과정".
export function stepSummary(steps: ProgressStep[]): string {
  const parts: string[] = [];
  const seed = [...steps].reverse().find((s) => s.stage === "seed");
  if (seed) {
    const both = seed.label.match(/^관련 규정 (\d+)건 · 통합 지식 (\d+)건을 찾았어요$/);
    const one = seed.label.match(/^관련 규정 (\d+)건을 찾았어요$/);
    parts.push(both ? `규정 ${both[1]}건·통합 지식 ${both[2]}건 찾음` : one ? `규정 ${one[1]}건 찾음` : "관련 규정 찾음");
  }
  const tools = steps.filter((s) => s.stage === "tool");
  const more = tools.filter((s) => s.label === "관련 규정을 더 찾는 중…").length;
  const reads = tools.filter((s) => s.label.endsWith("원문을 읽는 중…")).length;
  const tocs = tools.filter((s) => s.label.endsWith("목차를 살펴보는 중…")).length;
  if (more) parts.push(`${more}번 더 찾음`);
  if (reads) parts.push(`원문 ${reads}건 읽음`);
  if (tocs) parts.push(`목차 ${tocs}곳 살펴봄`);
  if (steps.some((s) => s.stage === "verify")) parts.push("검증함");
  if (steps.some((s) => s.stage === "fallback")) parts.push("기본 방식으로 답함");
  return parts.length ? parts.join(" · ") : "답변 준비 과정";
}
