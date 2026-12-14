/**
 * 근거 패널의 '종류별 묶음'(2026-12-14) — 통합 지식베이스(adminkb) 연결로 근거가 원문 조문만이 아니게 됐다.
 *
 *   ① 원문 근거      article  — 규정·가이드·상위법령 원문(종류 없으면 이것, 문서 페이지로 열림)
 *   ② 정리 카드      card     — 모델이 원문을 정리한 카드. 담당자 확인 전
 *   ③ 일 처리 안내   page     — 대표 페이지·플레이북(일의 순서)
 *   ④ 과거 처리 관행 practice — 기록물에서 본 관행·규칙 후보. 규정 아님
 *
 * 원문이 아닌 것은 열 문서 페이지가 없으므로 **그 자리에서 펼쳐** 전체 내용을 보여준다(눌러도 아무 일 없는 버튼 금지).
 * 종류가 하나도 없는 옛 근거는 이 모듈을 거치지 않고 예전 그대로 그린다(ChatApp).
 */
import type { ReactNode } from "react";
import type { Source } from "../lib/api";
import sx from "./SourceExtras.module.css";

export type SourceKind = NonNullable<Source["kind"]>;
export const kindOf = (s: Source): SourceKind => s.kind || "article";

type Group = { kind: SourceKind; label: string; badge?: string; badgeTone?: "warn" | "line"; hint?: string };
const GROUPS: Group[] = [
  { kind: "article", label: "원문 근거" },
  {
    kind: "card", label: "정리 카드", badge: "담당자 확인 전", badgeTone: "warn",
    hint: "원문을 정리한 카드예요. 담당자가 아직 확인하지 않았으니 금액·기한은 원문으로 확인하세요.",
  },
  { kind: "page", label: "일 처리 안내", hint: "일의 순서를 안내하는 대표 페이지·플레이북이에요." },
  {
    kind: "practice", label: "과거 처리 관행", badge: "규정 아님", badgeTone: "line",
    hint: "지난 기록물에서 본 처리 방식이에요. 규정이 아니라 참고용입니다.",
  },
];

/** 원문 말고 다른 종류가 하나라도 있나 — 없으면 예전 화면 그대로 */
export const hasExtraKinds = (sources: Source[]) => sources.some((s) => kindOf(s) !== "article");

/** 종류별 묶음(정해진 순서, 빈 묶음 제외). i = 원래 목록에서의 순번(키·핵심 근거 판정용) */
export function groupSources(sources: Source[]) {
  return GROUPS.map((g) => ({
    ...g,
    items: sources.map((s, i) => ({ s, i })).filter(({ s }) => kindOf(s) === g.kind),
  })).filter((g) => g.items.length > 0);
}

/** 종류별 개수(집계 문구용) */
export function kindCounts(sources: Source[]): Record<SourceKind, number> {
  const c: Record<SourceKind, number> = { article: 0, card: 0, page: 0, practice: 0 };
  for (const s of sources) c[kindOf(s)] += 1;
  return c;
}

/** '건별 확인' 항목을 근거 전체에서 모아 한 번씩만(공백 차이는 같은 항목으로) */
export function collectChecks(sources: Source[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const s of sources) {
    for (const raw of s.checks || []) {
      const t = (raw || "").replace(/\s+/g, " ").trim();
      if (!t || seen.has(t)) continue;
      seen.add(t);
      out.push(t);
    }
  }
  return out;
}

/** 답변 본문의 [정리 카드 c773] · [과거 처리 관행 r58998] · [일 처리 안내 p4] · [기록물 관행] 같은 인용 → 해당 근거(순번).
 *  원문 [규정 제N조]는 ChatApp CITE_RE가 맡는다 */
const EXTRA_CITE_RE = /\[((?:정리 카드|과거 처리 관행|일 처리 안내)\s*[a-z]?\d+|기록물 관행[^\[\]\n]{0,30}|일 처리 안내[^\[\]\n]{0,30}|대표 페이지[^\[\]\n]{0,30}|플레이북[^\[\]\n]{0,30})\]/g;
const ID_KIND: Record<string, SourceKind> = { "정리 카드": "card", "과거 처리 관행": "practice", "일 처리 안내": "page" };
export function citedExtras(content: string, sources: Source[]): { label: string; i: number }[] {
  const out: { label: string; i: number }[] = [];
  const seen = new Set<number>();
  for (const mt of content.matchAll(EXTRA_CITE_RE)) {
    const label = mt[1].replace(/\s+/g, " ").trim();
    const idm = label.match(/^(정리 카드|과거 처리 관행|일 처리 안내)\s*([a-z]?\d+)$/);
    const i = sources.findIndex((s) => {
      const k = kindOf(s);
      if (k === "article") return false;
      if (s.tag && s.tag.replace(/\s+/g, " ").trim() === label) return true;
      if (idm) return k === ID_KIND[idm[1]] && (s.akb_id === idm[2] || s.조 === idm[2]);
      if (label.startsWith("기록물 관행")) return k === "practice";
      return k === "page" && (label.includes(s.규정명) || label.startsWith(s.분류 || "\u0000"));
    });
    if (i >= 0 && !seen.has(i)) { seen.add(i); out.push({ label, i }); }
  }
  return out.slice(0, 6);
}

/** 묶음 머리글 */
export function GroupHead({ g, count }: { g: Group; count: number }) {
  return (
    <div className={sx.groupHead}>
      <h3 className={sx.groupTitle}>
        {g.label} <span className={sx.groupCount}>{count}</span>
      </h3>
      {g.badge ? <span className={`${sx.badge} ${g.badgeTone === "warn" ? sx.badgeWarn : sx.badgeLine}`}>{g.badge}</span> : null}
      {g.hint ? <p className={sx.groupHint}>{g.hint}</p> : null}
    </div>
  );
}

/** 패널 맨 위 — 사용자가 ERP·전자결재에서 직접 확인할 것(근거 전체에서 한 번씩) */
export function CheckList({ checks }: { checks: string[] }) {
  if (!checks.length) return null;
  return (
    <section className={sx.checks} aria-label="직접 확인할 것">
      <h3 className={sx.checksTitle}>직접 확인할 것 <span>(ERP·전자결재)</span></h3>
      <ul className={sx.checkList}>
        {checks.map((c) => <li key={c}>{c}</li>)}
      </ul>
    </section>
  );
}

/** 근거끼리 어긋나는 곳 한 줄 */
export function ConflictLine({ text }: { text?: string }) {
  if (!text) return null;
  return <span className={sx.conflict}>⚠ 근거끼리 어긋남: {text}</span>;
}

/** 원문이 아닌 근거 — 그 자리에서 펼치는 카드 */
export function ExtraSourceCard({
  s, open, onToggle, id, renderSnippet,
}: {
  s: Source;
  open: boolean;
  onToggle: () => void;
  id: string;
  renderSnippet: (text: string) => ReactNode;
}) {
  const k = kindOf(s);
  // 관행 snippet 앞의 "(기록물 관행 · 서식 「…」 · 문서 6건에서)" 꼬리표는 제목 아래 한 줄로 옮기고 본문에서 뺀다(같은 말 두 번 방지)
  const meta = k === "practice" ? (s.snippet || "").match(/^\s*\(([^()]*)\)\s*/) : null;
  const nDocs = meta?.[1].match(/문서\s*(\d+)\s*건/)?.[1];
  const docLine = k === "practice"
    ? [s.practice_form ? `서식 「${s.practice_form}」` : "", s.practice_doc ? `공문 「${s.practice_doc}」` : "", s.practice_date || "",
       nDocs ? `문서 ${nDocs}건에서` : ""].filter(Boolean).join(" · ")
    : "";
  const body = meta && docLine ? (s.snippet || "").slice(meta[0].length) : s.snippet || "";
  const kindLabel = s.분류 || (k === "card" ? "정리 카드" : k === "page" ? "일 처리 안내" : "기록물 관행");
  return (
    <button type="button" id={id} className={`${sx.extra} ${open ? sx.extraOpen : ""}`}
      aria-expanded={open} onClick={onToggle}>
      <span className={sx.extraTop}>
        <span className={sx.kindChip}>{kindLabel}</span>
        {s.akb_id ? <span className={sx.akbId}>{s.akb_id}</span> : null}
        {s.trust ? <span className={sx.trust}>{s.trust}</span> : null}
        {s.stale ? <span className={sx.stale} title="예전 판이거나 숨김 처리된 자료예요">구판</span> : null}
        {k === "practice" ? <span className={sx.notRule}>규정 아님</span> : null}
      </span>
      <span className={sx.extraTitle}>{s.규정명}</span>
      {docLine ? <span className={sx.docLine}>{docLine}</span> : null}
      <span className={open ? sx.snippetFull : sx.snippet}>{renderSnippet(body)}</span>
      <ConflictLine text={s.conflict} />
      <span className={sx.more} aria-hidden>{open ? "접기" : "펼쳐 보기"}</span>
    </button>
  );
}

export { sx as sourceExtraStyles };
