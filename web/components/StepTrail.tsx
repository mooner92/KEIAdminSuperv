/**
 * 답변 준비 과정 — 접힌 한 줄(기본) ↔ 둥근 상자 속 단계 목록(2026-12-14, 사용자 요청 "이 플로우를 접어서 보여주게끔").
 *
 *   답변 중  : [회전] 지금 단계 문구 ›          — 누르면 지금까지 단계(끝난 것 ✓)
 *   답변 뒤  : 규정 13건·통합 지식 3건 찾음 · 원문 1건 읽음 · 검증함 ›  — 답변 위에 접힌 채 남는다
 *
 * 단계는 서버에 저장되지 않는다(메시지 필드 없음) → 이 화면에서 받은 답변에만 보인다. 문구는 progressText가 만든 것만.
 */
import { useId, useState } from "react";
import type { ProgressStep } from "../lib/api";
import { stepSummary } from "../lib/chatDisplay";
import t from "./StepTrail.module.css";

export default function StepTrail({ steps, live }: {
  steps: ProgressStep[];
  live: boolean; // 아직 답변 중
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!steps.length) return null;
  const now = steps[steps.length - 1].label;
  const head = live ? now : stepSummary(steps);
  const mark = <span className={t.spin} />; // 회전 표시(동작 줄이기면 멈춤)
  // 화면 문구가 같은 단계가 이어지면(이름을 가린 '규정 원문을 읽는 중…' ×4 등) 한 줄 + 건수로 접는다
  const rows: { label: string; n: number }[] = [];
  for (const st of steps) {
    const last = rows[rows.length - 1];
    if (last && last.label === st.label) last.n += 1;
    else rows.push({ label: st.label, n: 1 });
  }
  return (
    <div className={`${t.wrap} ${live ? t.live : ""}`} onClick={(e) => e.stopPropagation()}>
      <button type="button" className={t.head} aria-expanded={open} aria-controls={id} onClick={() => setOpen((v) => !v)}
        title={open ? "준비 과정 접기" : "준비 과정 펼치기"}>
        {live ? <span className={t.mark} aria-hidden>{mark}</span> : null}
        <span className={t.headText}>{head}</span>
        <span className={t.chev} aria-hidden>›</span>
      </button>
      {/* 화면 읽기 프로그램에는 지금 단계만 차분히 알린다(접혀 있어도) */}
      {live ? <span className={t.sr} aria-live="polite">{now}</span> : null}
      {open ? (
        <ol id={id} className={t.box} aria-label="답변 준비 과정">
          {rows.map((r, i) => {
            const cur = live && i === rows.length - 1;
            return (
              <li key={i} className={cur ? t.cur : t.done}>
                <span className={t.itemMark} aria-hidden>{cur ? mark : "✓"}</span>
                {r.label}
                {r.n > 1 ? <span className={t.count}>{r.n}건</span> : null}
              </li>
            );
          })}
        </ol>
      ) : null}
    </div>
  );
}
