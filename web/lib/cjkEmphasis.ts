// 한글 조사 앞 굵게(**…**)가 풀리는 문제 고침(2026-12-14, 3199 실측: `**[별표 1 제4호]**에`가 `**` 그대로 보임).
// CommonMark 규칙상 닫는 `**`는 앞이 문장부호(] ) % ' " 등)이고 뒤가 글자(한글 조사)면 닫는 표시로 인정되지 않는다.
// 여는 `**`도 앞이 글자이고 뒤가 문장부호면 마찬가지다. 뜻을 바꾸지 않고 표시만 고친다:
//  · 닫기: `**30%**를` → `**30%를**`(조사까지 굵게 — 닫는 `**` 앞이 글자가 된다)
//  · 열기: `은**[별표 1]**` → `은 **[별표 1]**`(앞에 띄어쓰기 한 칸)
const PUNCT = /[\p{P}\p{S}]$/u;
const PUNCT_START = /^[\p{P}\p{S}]/u;

export function fixCjkEmphasis(md: string): string {
  if (!md.includes("**")) return md;
  return md.replace(/(^|[^*])\*\*([^*\n]+?)\*\*(?!\*)([가-힣]*)/gu, (all, pre: string, inner: string, tail: string) => {
    let open = "**";
    if (PUNCT_START.test(inner) && /[가-힣A-Za-z0-9]$/u.test(pre)) open = " **";
    if (tail && PUNCT.test(inner)) return `${pre}${open}${inner}${tail}**`;
    return `${pre}${open}${inner}**${tail}`;
  });
}
