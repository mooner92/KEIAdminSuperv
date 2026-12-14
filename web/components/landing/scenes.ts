// 소개 페이지 장면 정의(docs/76) — 스크롤 진행(0~1)과 시간(초)을 받아 유리 장면을 돌려주는 순수 함수들.
// 배경색은 무채색 흑연 램프(2026-12-14 회색 전환, docs/76 §12) — 예전 청록 램프와 밝기 단계만 같다. 따뜻한 색은 호롱 불꽃뿐.
// 셰이더 입력값이라 CSS 토큰이 아니라 여기 둔다(테마 불변 — 소개 페이지는 라이트/다크와 무관한 고정 팔레트).
import { hex, type Circle, type RGB, type Scene } from "./glass";

export const clamp = (x: number, a = 0, b = 1) => Math.min(b, Math.max(a, x));
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
export const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
/** p가 [a,b] 구간에서 0→1 */
export const win = (p: number, a: number, b: number) => clamp((p - a) / (b - a));
const rnd = (i: number) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
const g4 = (a: string, b: string, c: string, d: string): [RGB, RGB, RGB, RGB] => [hex(a), hex(b), hex(c), hex(d)];
const mixRGB = (a: RGB, b: RGB, t: number): RGB => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];

// ── 히어로 시퀀스: 구슬 둘 → 문장 → 두 구슬(규정×가이드) → 물방울 + 숫자 → 유리 타일 속 호롱 ──
type Bg = { c: [RGB, RGB, RGB, RGB]; s: [number, number] };
const BG: Record<string, Bg> = {
  hero: { c: g4("#0e0f10", "#4f5255", "#b6b9bc", "#eceef0"), s: [0.33, 0.67] },
  state: { c: g4("#222427", "#26282b", "#26282b", "#2f3134"), s: [0.33, 0.67] },
  venn: { c: g4("#17181a", "#4a4d50", "#acafb2", "#e2e4e6"), s: [0.36, 0.7] },
  bub: { c: g4("#131415", "#2e3033", "#66696d", "#8e9195"), s: [0.3, 0.68] },
  lamp: { c: g4("#18191b", "#323437", "#5b5e62", "#7e8185"), s: [0.3, 0.7] },
};
// 구슬 상태 단위: 화면 높이 H. x는 가운데 기준.
type Unit = [number, number, number, number];
const HID: Unit = [0, 1.3, 0.004, 0];
const SEEDS = Array.from({ length: 14 }, (_, i) => ({
  x: (rnd(i * 3 + 1) - 0.5) * 1.75, y: rnd(i * 7 + 2) * 1.1, r: 0.012 + Math.pow(rnd(i * 5 + 3), 2.2) * 0.05,
  sp: 0.015 + rnd(i * 11 + 4) * 0.03, ph: rnd(i * 13 + 5) * 6.28,
}));
const bubbles = (t: number, vis: number, k = 1): Unit[] => SEEDS.map((s) => {
  let y = s.y - t * s.sp;
  y = (((y % 1.25) + 1.25) % 1.25) - 0.1;
  return [s.x + Math.sin(t * 0.4 + s.ph) * 0.012, y, s.r * k, vis];
});
const pad = (a: Unit[]) => { while (a.length < 16) a.push(HID); return a; };
const ST: Record<string, (t: number) => Unit[]> = {
  hero: () => pad([[0, 0.145, 0.68, 1], [0, 1.2, 0.62, 1]]),
  state: () => pad([[0, -0.95, 0.62, 1], [0, 1.58, 0.62, 1]]),
  venn: () => pad([[-0.27, 0.5, 0.4, 1], [0.27, 0.5, 0.4, 1]]),
  bub: (t) => [[-0.42, 0.42, 0.18, 1], [0.24, 0.56, 0.22, 1], ...bubbles(t, 1)],
  lamp: (t) => [[-0.6, -0.3, 0.12, 0], [0.5, 1.35, 0.16, 0], ...bubbles(t, 0.75, 0.8)],
};
const SEG: [number, number, string, string][] = [
  [0, 0.12, "hero", "hero"], [0.12, 0.22, "hero", "state"], [0.22, 0.3, "state", "state"], [0.3, 0.4, "state", "venn"], [0.4, 0.47, "venn", "venn"],
  [0.47, 0.57, "venn", "bub"], [0.57, 0.7, "bub", "bub"], [0.7, 0.8, "bub", "lamp"], [0.8, 1.01, "lamp", "lamp"],
];
export function heroScene(p: number, t: number, W: number, H: number): Scene {
  const sg = SEG.find((s) => p >= s[0] && p < s[1]) || SEG[SEG.length - 1];
  const k = ease(win(p, sg[0], sg[1]));
  const A = ST[sg[2]](t), B = ST[sg[3]](t);
  const circles = A.map((a, i) => {
    const b = B[i];
    return [W / 2 + lerp(a[0], b[0], k) * H, lerp(a[1], b[1], k) * H, Math.max(lerp(a[2], b[2], k) * H, 0), lerp(a[3], b[3], k)] as Circle;
  });
  const ba = BG[sg[2]], bb = BG[sg[3]];
  const bg = ba.c.map((c, i) => mixRGB(c, bb.c[i], k)) as [RGB, RGB, RGB, RGB];
  const lp = ease(win(p, 0.7, 0.86)), bx = ease(win(p, 0.68, 0.8));
  const side = 0.34 * H * lerp(0.82, 1, bx);
  return {
    time: t, bg, stops: [lerp(ba.s[0], bb.s[0], k), lerp(ba.s[1], bb.s[1], k)], circles,
    box: [W / 2, 0.52 * H, side, side, 0.1 * H, bx],
    lamps: [[W / 2, lerp(1.35, 0.53, lp) * H, 0.46 * H, lp > 0 ? 1 : 0]], // 유리 타일 속 백자 호롱(받침대 없이 크게)
    flame: lerp(0.2, 1, ease(win(p, 0.78, 0.9))),
  };
}

// ── 나머지 장면 ──
const MIST = g4("#ecedee", "#ecedee", "#ecedee", "#ecedee");
/** 흐린 호롱(호롱은 압니다) — 받침대 없이 백자 호롱만: 흐려도 흰 몸통 + 불빛으로 읽힌다 */
export const blurLampScene = (W: number, H: number, t: number): Scene => ({ time: t, bg: MIST, lamps: [[W * 0.46, H * 0.56, Math.min(H * 0.5, W * 1.1), 1]] });
export const goalScene = (W: number, H: number, t: number): Scene => ({
  time: t, bg: g4("#ecedee", "#ecedee", "#e2e3e5", "#d8dadc"), tint: [0.8, 0.81, 0.82],
  // 등잔대 위 호롱 하나 + 바닥에 내려놓은 작은 호롱 하나
  lamps: [[W * 0.44, H * 0.6, Math.min(H * 0.56, W * 1.2), 1, 1], [W * 0.8, H * 0.92 - Math.min(H * 0.1, W * 0.19), Math.min(H * 0.2, W * 0.38), 1]],
  circles: [[W * 0.5, -H * 0.3, H * 0.6, 1]],
});
export const dropsScene = (W: number, H: number, t: number): Scene => {
  const circles: Circle[] = [];
  for (let i = 0; i < 18; i++) circles.push([rnd(i * 9 + 1) * W, rnd(i * 17 + 2) * H, (10 + Math.pow(rnd(i * 23 + 3), 3) * 120) * (H / 900), 1]);
  return { time: t, bg: g4("#252628", "#4a4c4f", "#606366", "#313336"), stops: [0.35, 0.7], tint: [0.8, 0.81, 0.82], circles };
};
/** 네 가지 약속 — 약속마다 다른 유리 */
export const pillarScene = (i: number, W: number, H: number, t: number): Scene => {
  const s: Scene = { time: t, bg: g4("#f5f6f7", "#ecedee", "#dfe1e3", "#cdd0d3"), tint: [0.76, 0.77, 0.78] };
  if (i === 0) s.circles = [[W * 0.39, H * 0.5, H * 0.22, 1], [W * 0.61, H * 0.5, H * 0.22, 1]]; // 규정 × 답
  else if (i === 1) s.circles = [[W * 0.5, H * 0.5, H * 0.3, 1]]; // 비어 있는 맑은 구슬
  else if (i === 2) s.lamps = [[W * 0.5, H * 0.52, H * 0.66, 1, 1]]; // 등잔대 위 켜진 호롱
  else { s.box = [W * 0.5, H * 0.5, H * 0.27, H * 0.27, H * 0.08, 1]; s.circles = [[W * 0.5, H * 0.5, H * 0.16, 1]]; } // 안에 담긴 구슬
  return s;
};
export const conceptScene = (W: number, H: number, t: number): Scene => ({
  time: t, bg: g4("#2a2c2f", "#3d4043", "#2e3033", "#1e1f21"), stops: [0.35, 0.72],
  box: [W / 2, H / 2, H * 0.33, H * 0.33, H * 0.1, 1],
  circles: [[W / 2 + Math.sin(t * 0.3) * 8, H / 2, H * 0.25, 1], [W * 0.16, H * 0.82, H * 0.07, 1], [W * 0.86, H * 0.2, H * 0.04, 1]],
});
export const howScene = (W: number, H: number, t: number): Scene => ({
  time: t, bg: g4("#26282b", "#26282b", "#26282b", "#26282b"),
  box: [W / 2, H / 2, H * 0.42, H * 0.42, H * 0.12, 1], circles: [[W / 2, H / 2, H * 0.3, 1]],
});
export const finalScene = (W: number, H: number, t: number): Scene => ({
  time: t, bg: g4("#0e0f10", "#2a2c2f", "#55585b", "#9da0a4"), stops: [0.3, 0.7],
  circles: [[W * 0.14, H * 0.95, H * 0.42, 1], [W * 0.88, H * 0.18, H * 0.3, 1], [W * 0.72, H * 0.86, H * 0.08, 1], [W * 0.3, H * 0.16, H * 0.05, 1], [W * 0.5, H * 1.25, H * 0.45, 1]],
});
/** 앱 빈 채팅 화면의 인사 타일 — 정사각 캔버스 하나에 유리 타일 + 백자 호롱 + 작은 물방울 */
export const tileScene = (W: number, H: number, t: number): Scene => ({
  time: t, bg: g4("#18191b", "#323437", "#5b5e62", "#7e8185"), stops: [0.3, 0.7],
  box: [W / 2, H / 2, W * 0.36, H * 0.36, W * 0.12, 1],
  lamps: [[W / 2, H * 0.53, H * 0.5, 1]],
  circles: [[W * 0.83, H * 0.18, W * 0.05, 1], [W * 0.16, H * 0.8, W * 0.035, 1]],
});
