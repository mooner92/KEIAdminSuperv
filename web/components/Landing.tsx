import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import Login from "./Login";
import { type User } from "../lib/api";
import { useAuth } from "../lib/auth";
import { CORPUS_AS_OF, RETURNING_KEY } from "../lib/site";
import { createGlass, type GlassRenderer, type Scene } from "./landing/glass";
import {
  blurLampScene, clamp, conceptScene, dropsScene, ease, finalScene, goalScene, heroScene, howScene, lerp, pillarScene, win,
} from "./landing/scenes";
import styles from "./Landing.module.css";

// 소개(랜딩) 페이지 — '유리'(docs/76, 2026-12-14부터 회색 §12). polpharmabiologics.com의 흐름을 따른다:
// 스크롤에 붙은 무대(sticky) 위에서 유리 구슬이 모이고 흩어지고, 유리 타일 안으로 호롱불이 떠오른다.
// variant="home": 비로그인 '/'(로그인 서랍 + 마지막 섹션 로그인 카드)
// variant="full": /about(로그인 폼 없음 — '/'로 보내는 버튼만)
// ⛔ 실규정 텍스트·수치 0 — 숫자는 빌드타임 볼트 집계(counts)와 문서 기준일뿐.
// ⛔ 비로그인 화면에 앱 메뉴를 두지 않는다(사용자 요청, docs/47) — 내비 알약은 이 페이지 안의 구간 이동이다.

export type LandingCounts = { regs: number; guides: number; terms: number; reviewed: number; journeys?: number };

const PILLARS = [
  { tab: "근거 표기", h: "근거부터", p: "모든 답변에 규정명과 조문이 달립니다. 근거 패널에서 원문을 바로 열어 확인하세요." },
  { tab: "지어내지 않기", h: "모르면 모른다고", p: "문서에서 확인되지 않으면 지어내지 않고, “규정에서 확인되지 않습니다”라고 답합니다." },
  { tab: "최신 문서", h: "늘 최신 문서로", p: `문서 기준일(${CORPUS_AS_OF})을 밝혀 둡니다. 개정된 규정은 새 문서로 반영합니다.` },
  { tab: "사내 전용", h: "사내에서만", p: "문서와 대화 기록은 원내 서버에만 둡니다. KEI 임직원 계정으로만 씁니다." },
];
const PILL_MS = 6500;

const STEPS: { t: string; rows: string[] }[] = [
  { t: "질문 이해", rows: ["행정 용어를 몰라도 평소 말로 물어보면 됩니다", "자주 묻는 상황은 시작 칩으로 바로 물어봅니다", "대화 기록은 계정별로 보관됩니다"] },
  { t: "문서 찾기", rows: ["규정·업무 가이드·서식·행정 용어를 함께 찾습니다", "질문에 맞는 조문을 골라냅니다", "관련 규정·가이드·서식으로 이어 봅니다"] },
  { t: "근거 맞춰 보기", rows: ["찾은 대목이 질문에 맞는지 다시 봅니다", "금액·한도가 나오면 원문 확인을 안내합니다", "근거가 없으면 “규정에서 확인되지 않습니다”라고 답합니다"] },
  { t: "답변과 출처", rows: ["절차를 순서대로 정리합니다", "문장마다 [규정명 제N조] 출처를 답니다", "근거 패널에서 원문과 서식으로 바로 이어집니다"] },
];

function Arrow() {
  return <svg width="12" height="12" viewBox="0 0 14 14" aria-hidden><path d="M2 7h10M8 3l4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>;
}
function FlameIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 36 36" aria-hidden>
      <path d="M18 3.2c5 6.6 10.6 11.6 10.6 18.6a10.6 10.6 0 0 1-21.2 0C7.4 14.8 13 9.8 18 3.2Z" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d="M18 15.2c2.3 3 4.6 5.1 4.6 8.3a4.6 4.6 0 0 1-9.2 0c0-3.2 2.3-5.3 4.6-8.3Z" fill="currentColor" />
    </svg>
  );
}
function Logo() {
  return (
    <svg viewBox="0 0 34 34" width="34" height="34" aria-hidden>
      <rect x="1" y="1" width="32" height="32" rx="10" fill="currentColor" opacity=".14" />
      <path d="M17 5.5c4.4 5.7 9.2 10 9.2 16.2a9.2 9.2 0 0 1-18.4 0C7.8 15.5 12.6 11.2 17 5.5Z" fill="currentColor" />
      <path d="M17 16c1.9 2.5 3.8 4.2 3.8 6.8a3.8 3.8 0 0 1-7.6 0c0-2.6 1.9-4.3 3.8-6.8Z" fill="var(--lp-flame)" />
    </svg>
  );
}

/** 스크롤 컨테이너를 rAF(easeOutCubic)로 굴린다 — 동작 줄이기면 바로 이동 */
function scrollBox(el: HTMLElement, to: number) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { el.scrollTop = to; return; }
  const from = el.scrollTop, t0 = performance.now(), dur = 900;
  const step = (now: number) => {
    const k = Math.min(1, (now - t0) / dur);
    el.scrollTop = from + (to - from) * (1 - Math.pow(1 - k, 3));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

type Anchor = "top" | "what" | "pillars" | "how" | "corpus";
const NAV: [string, Anchor][] = [["소개", "top"], ["하는 일", "what"], ["네 가지 약속", "pillars"], ["일하는 순서", "how"], ["문서 현황", "corpus"]];

export default function Landing({
  variant,
  counts,
  onAuthed,
}: {
  variant: "full" | "home";
  counts?: LandingCounts;
  /** 비로그인 '/'에서 로그인 성공 시 채팅으로 전환 */
  onAuthed?: (u: User) => void;
}) {
  const rootRef = useRef<HTMLDivElement>(null);
  const navRef = useRef<HTMLElement>(null);
  const seqRef = useRef<HTMLElement>(null);
  const knowRef = useRef<HTMLElement>(null);
  const knowT = useRef<HTMLHeadingElement>(null);
  const knowP = useRef<HTMLParagraphElement>(null);
  const knowS = useRef<HTMLDivElement>(null);
  const ringRef = useRef<SVGCircleElement>(null);
  const cvHero = useRef<HTMLCanvasElement>(null);
  const cvBlur = useRef<HTMLCanvasElement>(null);
  const cvGoal = useRef<HTMLCanvasElement>(null);
  const cvDrops = useRef<HTMLCanvasElement>(null);
  const cvPill = useRef<HTMLCanvasElement>(null);
  const cvConcept = useRef<HTMLCanvasElement>(null);
  const cvHow = useRef<HTMLCanvasElement>(null);
  const cvFin = useRef<HTMLCanvasElement>(null);
  const [pill, setPill] = useState(0);
  const pillRef = useRef({ i: 0, t0: 0 });
  const [drawer, setDrawer] = useState(false);
  const { user, ready } = useAuth();
  const me: User | null | undefined = ready ? user : undefined;
  const home = variant === "home";

  const choosePill = (i: number) => { pillRef.current = { i, t0: performance.now() }; setPill(i); };

  // 세션이 만료돼 돌아온 사용자 — 서랍을 바로 연다(처음 온 사람은 소개부터)
  useEffect(() => {
    if (!home) return;
    let t = 0;
    try { if (localStorage.getItem(RETURNING_KEY) === "1") t = window.setTimeout(() => setDrawer(true), 500); } catch { /* 무시 */ }
    return () => window.clearTimeout(t);
  }, [home]);

  useEffect(() => {
    if (!drawer) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setDrawer(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer]);

  // 스크롤 무대 + 유리 렌더 루프
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let heroP = 0;
    // 캔버스는 화면 가까이 올 때 하나씩(한 프레임에 하나) 만든다 — 처음 열 때 8개를 한꺼번에 만들며 셰이더를
    // 8번 컴파일하느라 화면이 0.6~2.4초 멈췄다(docs/76 §10).
    type Entry = { el: HTMLCanvasElement; g: GlassRenderer | null; fn: (W: number, H: number, t: number) => Scene; live: boolean; maxDpr: number; near: boolean; vis: boolean; dirty: boolean; dead: boolean; last: number };
    const entries: Entry[] = [];
    const add = (el: HTMLCanvasElement | null, fn: Entry["fn"], live: boolean, maxDpr = 1.5) => {
      if (el) entries.push({ el, g: null, fn, live, maxDpr, near: false, vis: false, dirty: true, dead: false, last: 0 });
    };
    add(cvHero.current, (W, H, t) => heroScene(heroP, t, W, H), true, 1.25);
    add(cvBlur.current, (W, H, t) => blurLampScene(W, H, t), true, 0.5); // CSS로 16px 흐리게 덮으니 해상도 반이면 충분
    add(cvGoal.current, (W, H, t) => goalScene(W, H, t), true);
    add(cvDrops.current, (W, H, t) => dropsScene(W, H, t), false, 1.25);
    add(cvPill.current, (W, H, t) => pillarScene(pillRef.current.i, W, H, t), true);
    add(cvConcept.current, (W, H, t) => conceptScene(W, H, t), true, 1.25);
    add(cvHow.current, (W, H, t) => howScene(W, H, t), false);
    add(cvFin.current, (W, H, t) => finalScene(W, H, t), false, 1.25);
    const heroEntry = entries.find((e) => e.el === cvHero.current);
    const pillEntry = entries.find((e) => e.el === cvPill.current);

    const io = new IntersectionObserver((es) => es.forEach((e) => {
      const en = entries.find((x) => x.el === e.target);
      if (en) { en.vis = e.isIntersecting; en.dirty = true; }
    }), { root, rootMargin: "120px" });
    // 한 화면 앞서 만들어 둔다(컴파일은 GPU가 뒤에서 — 스크롤해 닿을 때쯤 끝나 있다)
    const nio = new IntersectionObserver((es) => es.forEach((e) => {
      const en = entries.find((x) => x.el === e.target);
      if (en && e.isIntersecting) en.near = true;
    }), { root, rootMargin: "100% 0px" });
    entries.forEach((e) => { io.observe(e.el); nio.observe(e.el); });

    const overlays = [...root.querySelectorAll<HTMLElement>("[data-w]")].map((el) => ({ el, w: el.dataset.w!.split(",").map(Number), base: el.dataset.base || "" }));
    const zones = [...root.querySelectorAll<HTMLElement>("[data-nav]")];
    const progress = (el: HTMLElement | null) => (el ? clamp((root.scrollTop - el.offsetTop) / Math.max(1, el.offsetHeight - root.clientHeight)) : 0);

    const onScroll = () => {
      heroP = progress(seqRef.current);
      for (const { el, w, base } of overlays) {
        const a = win(heroP, w[0], w[1]), b = 1 - win(heroP, w[2], w[3]), v = Math.min(a, b);
        el.style.opacity = String(v);
        el.style.transform = `${base} translateY(${(1 - a) * 24 - (1 - b) * 24}px)`;
        el.style.visibility = v < 0.01 ? "hidden" : "visible";
      }
      // 호롱은 압니다 — 큰 제목이 줄며 왼쪽으로, 문단이 한 줄씩
      const kp = progress(knowRef.current);
      const t = knowT.current, para = knowP.current, small = knowS.current;
      if (t && para && small) {
        const W = root.clientWidth, tw = t.offsetWidth;
        if (W > 960) {
          const m = ease(win(kp, 0.28, 0.58)), sc = lerp(1, 0.36, m);
          const x = lerp(W / 2 - tw / 2, W * 0.49 - tw * 0.36 - (tw - tw * 0.36) / 2, m);
          t.style.transform = `translate(${x}px, -50%) scale(${sc})`;
        } else {
          t.style.transform = `translate(${W / 2 - tw / 2}px, -50%) scale(${lerp(1, 0.6, ease(win(kp, 0.25, 0.5)))})`;
        }
        [...para.children].forEach((ln, i) => {
          const a = ease(win(kp, 0.4 + i * 0.05, 0.55 + i * 0.05));
          (ln as HTMLElement).style.opacity = String(a);
          (ln as HTMLElement).style.transform = `translateY(${(1 - a) * 18}px)`;
        });
        const sa = ease(win(kp, 0.68, 0.82));
        small.style.opacity = String(sa);
        small.style.transform = `translateY(${(1 - sa) * 16}px)`;
      }
      // 내비 톤 — 내비 아래 구간이 밝으면 흰 알약
      let tone = "dark";
      const y = root.scrollTop + 44;
      for (const z of zones) if (z.offsetTop <= y && z.offsetTop + z.offsetHeight > y) tone = z.dataset.nav || "dark";
      navRef.current?.classList.toggle(styles.navLight, tone === "light");
      if (heroEntry) heroEntry.dirty = true;
    };
    root.addEventListener("scroll", onScroll, { passive: true });
    const onResize = () => { entries.forEach((e) => { e.dirty = true; }); onScroll(); };
    window.addEventListener("resize", onResize);

    // 리빌 — 보이면 한 번(이중 rAF: 초기 상태가 한 프레임 그려진 뒤 전환 — docs/46 §2-9)
    const rio = new IntersectionObserver((es) => es.forEach((e) => {
      if (!e.isIntersecting) return;
      const el = e.target;
      requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add(styles.in)));
      rio.unobserve(el);
    }), { root, threshold: 0.2 });
    root.querySelectorAll("[data-reveal]").forEach((el) => rio.observe(el));

    const T0 = performance.now();
    let raf = 0, lastPill = -1;
    // 느린 그래픽 — 살아 움직이는 캔버스를 그리는데 프레임이 계속 30fps 아래면 해상도를 한 단씩 낮춘다(최저 0.6배)
    let scale = 1, slow = 0, prev = 0;
    const frame = (now: number) => {
      const t = reduced ? 0 : (now - T0) / 1000;
      if (pillEntry?.vis && !reduced) {
        const k = (now - pillRef.current.t0) / PILL_MS;
        if (ringRef.current) ringRef.current.style.strokeDashoffset = String(311.6 * (1 - clamp(k)));
        if (k >= 1) choosePill((pillRef.current.i + 1) % PILLARS.length);
      }
      if (pillEntry && lastPill !== pillRef.current.i) { pillEntry.dirty = true; lastPill = pillRef.current.i; }
      let made = false, liveDrawn = false;
      for (const e of entries) {
        if (e.dead) continue;
        if (!e.g) {
          if (made || !e.near) continue;
          e.g = createGlass(e.el, e.maxDpr);
          if (!e.g.soft) e.g.scale = scale;
          made = true;
        }
        if (e.g.status === "dead") { e.dead = true; e.el.classList.add(styles.nogl); continue; }
        if (!e.vis) continue;
        const resized = e.g.size();
        // 불꽃·구슬의 잔움직임은 30fps면 충분 — 스크롤·크기 변화(dirty)는 바로 그린다. CPU 렌더면 움직이지 않는다
        const tick = e.live && !reduced && !e.g.soft && now - e.last >= 31;
        if (!resized && !e.dirty && !tick) continue;
        if (e.g.draw(e.fn(e.g.W, e.g.H, e.g.soft ? 0 : t))) { e.dirty = false; e.last = now; liveDrawn ||= tick; }
      }
      if (liveDrawn && prev && !document.hidden) {
        slow = now - prev > 34 ? slow + 1 : Math.max(0, slow - 2);
        if (slow > 45 && scale > 0.6) {
          scale = Math.max(0.6, scale - 0.2);
          slow = 0;
          entries.forEach((e) => { if (e.g && !e.g.soft) { e.g.scale = scale; e.dirty = true; } });
        }
      }
      prev = now;
      raf = requestAnimationFrame(frame);
    };
    pillRef.current.t0 = performance.now();
    onScroll();
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      root.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onResize);
      io.disconnect();
      nio.disconnect();
      rio.disconnect();
      entries.forEach((e) => e.g?.dispose());
    };
  }, []);

  // 내비 알약 — 이 페이지 안 구간 이동
  const jump = (to: Anchor) => {
    const root = rootRef.current;
    if (!root) return;
    const seq = seqRef.current;
    const y =
      to === "top" ? 0
      : to === "what" && seq ? seq.offsetTop + 0.63 * (seq.offsetHeight - root.clientHeight)
      : (root.querySelector<HTMLElement>(`[data-anchor="${to}"]`)?.offsetTop ?? 0);
    scrollBox(root, y);
  };

  const openLogin = () => setDrawer(true);
  /** 문서·도구 바로가기 — 로그인했으면 이동, 아니면 로그인 서랍('/') 또는 '/'로 */
  const go = (href: string, label: React.ReactNode) =>
    me ? <Link href={href} className={styles.go}>{label}</Link>
      : home ? <button type="button" className={styles.go} onClick={openLogin}>{label}</button>
      : <Link href="/" className={styles.go}>{label}</Link>;

  const cta = home ? (
    <button type="button" className={styles.cta} onClick={openLogin}>로그인</button>
  ) : (
    <Link href="/" className={styles.cta}>{me ? "질문하러 가기" : "로그인"}</Link>
  );
  const askBtn = (label: string) => home
    ? <button type="button" className={styles.btn} onClick={openLogin}>{label} <Arrow /></button>
    : <Link href="/" className={styles.btn}>{label} <Arrow /></Link>;

  const stats = [
    { n: counts?.regs, label: "규정 원문" },
    { n: counts?.guides, label: "업무 가이드" },
    { n: counts?.terms, label: "행정 용어" },
  ].filter((s) => (s.n ?? 0) > 0);
  const rows = [
    { nm: "규정 원문", d: "원내 규정 전문, 조문 단위로", n: counts?.regs, href: "/browse/" },
    { nm: "업무 가이드", d: "업무별 처리 절차 안내", n: counts?.guides, href: "/browse/" },
    { nm: "행정 용어", d: "용어 풀이와 관련 규정", n: counts?.terms, href: "/browse/" },
    { nm: "업무 한 장", d: "상황별로 따라가는 업무 여정", n: counts?.journeys, href: "/journey/" },
    { nm: "별지 서식", d: "번호·이름으로 찾아 원문 그대로 내려받기", n: undefined, href: "/forms/" },
  ];

  return (
    <div className={styles.root} ref={rootRef} data-landing="">
      <svg width="0" height="0" className={styles.defs} aria-hidden>
        <filter id="lp-goo"><feGaussianBlur in="SourceGraphic" stdDeviation="5" result="b" /><feColorMatrix in="b" mode="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9" result="g" /><feComposite in="SourceGraphic" in2="g" operator="atop" /></filter>
      </svg>

      {/* 내비 — 알약이 끈적하게 이어지는 메뉴(goo) */}
      <header className={styles.nav} ref={navRef}>
        <button type="button" className={styles.logo} onClick={() => jump("top")} aria-label="호롱 — 맨 위로">
          <Logo /><span><b>호롱</b><small>KEI 행정 가이드</small></span>
        </button>
        <div className={styles.menu}>
          <div className={styles.pills}>
            <div className={`${styles.pillset} ${styles.pillBg}`} aria-hidden>{NAV.map(([l]) => <span key={l}>{l}</span>)}</div>
            <nav className={`${styles.pillset} ${styles.pillFg}`} aria-label="소개 구간 이동">
              {NAV.map(([l, to]) => <button type="button" key={l} onClick={() => jump(to)}>{l}</button>)}
            </nav>
          </div>
          {cta}
        </div>
      </header>

      {/* 1. 히어로 시퀀스 */}
      <section className={styles.seq} ref={seqRef} data-nav="dark">
        <div className={styles.stage}>
          <canvas className={styles.fill} ref={cvHero} aria-hidden />
          <div className={`${styles.ov} ${styles.heroT}`} data-w="-1,0,.08,.13" data-base="translateX(-50%)">
            <h1 className={styles.d1}>물어보면,<br />문서가 답합니다.</h1>
            <p className={styles.ts}>모든 답변에 규정명과 조문이 달립니다.</p>
          </div>
          <div className={`${styles.ov} ${styles.stateT}`} data-w=".17,.22,.3,.34" data-base="translate(-50%,-50%)">
            <h2 className={styles.d2}>KEI 행정 문서를 근거로 답하는<br />사내 전용 행정 도우미.</h2>
            <p>규정 원문부터 업무 가이드, 서식, 행정 용어까지 한곳에서.</p>
          </div>
          <div className={`${styles.ov} ${styles.vennL}`} style={{ left: "calc(50% - 42vh)" }} data-w=".38,.42,.46,.49" data-base="translate(-50%,-50%)">규정 원문</div>
          <div className={`${styles.ov} ${styles.vennL}`} style={{ left: "calc(50% + 42vh)" }} data-w=".38,.42,.46,.49" data-base="translate(-50%,-50%)">업무 가이드</div>
          <div className={`${styles.ov} ${styles.vennL} ${styles.vennMid}`} style={{ left: "50%" }} data-w=".39,.43,.46,.49" data-base="translate(-50%,-50%)">근거 있는 답</div>
          <div className={`${styles.ov} ${styles.what}`} data-w=".55,.6,.7,.74">
            <p className={styles.cap}>호롱이 하는 일</p>
            <h3 className={styles.d3}>질문 하나에, 근거가 달린<br />답 하나. 문서에 없으면<br />지어내지 않습니다.</h3>
          </div>
          {stats.length ? (
            <div className={`${styles.ov} ${styles.stats}`} data-w=".56,.61,.7,.74" data-base="translateY(-50%)" aria-label="코퍼스 규모(빌드타임 실측)">
              {stats.map((s) => <div key={s.label} className={styles.stat}><span>{s.label}</span><b>{s.n!.toLocaleString()}</b></div>)}
              <div className={styles.stat}><span>출처 표기</span><b>100%</b></div>
            </div>
          ) : null}
          <div className={`${styles.ov} ${styles.what}`} data-w=".8,.85,2,3">
            <p className={styles.cap}>이름에 담은 뜻</p>
            <h3 className={styles.d3}>호롱은 어둠을 밝히던<br />작은 등잔입니다. 문서 속<br />필요한 한 줄을 비춥니다.</h3>
          </div>
          <div className={`${styles.ov} ${styles.stats} ${styles.labels}`} data-w=".81,.86,2,3" data-base="translateY(-50%)">
            <div className={styles.stat}><span>켜져 있는 곳</span><b>원내 서버</b></div>
            <div className={styles.stat}><span>쓰는 사람</span><b>KEI 임직원</b></div>
            <div className={styles.stat}><span>문서 기준일</span><b>{CORPUS_AS_OF}</b></div>
          </div>
          <button type="button" className={`${styles.ov} ${styles.down}`} data-w="-1,0,.06,.1" aria-label="아래로" onClick={() => jump("what")}>
            <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden><path d="M8 3v10m-4-4 4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </button>
          {home ? (
            <button type="button" className={`${styles.ov} ${styles.touch}`} data-w="-1,0,.08,.12" onClick={openLogin}>
              <span className={styles.dots} aria-hidden><i /><i /><i /><i /></span>로그인하고 질문하기
            </button>
          ) : null}
        </div>
      </section>

      {/* 2. 호롱은 압니다 */}
      <section className={styles.know} ref={knowRef} data-nav="light">
        <div className={`${styles.stage} ${styles.stageLight}`}>
          <div className={styles.moon} />
          <canvas className={styles.blurlamp} ref={cvBlur} aria-hidden />
          <h2 className={`${styles.d1} ${styles.knowT}`} ref={knowT}>호롱은 압니다</h2>
          <p className={`${styles.d3} ${styles.knowP}`} ref={knowP}>
            <span>같은 질문이 부서마다,</span><span>해마다 되풀이된다는 것을.</span><span>그래서 흩어진 규정과 가이드를</span><span>한곳에 모아 두었습니다.</span>
          </p>
          <div className={styles.knowS} ref={knowS}><FlameIcon className={styles.markIc} />답을 지어내지 않습니다.<br />문서에서 찾아 보여 줍니다.</div>
        </div>
      </section>

      {/* 3. 우리의 목표 */}
      <section className={styles.goal} data-nav="light">
        <div className={styles.goalImg}><canvas className={styles.fill} ref={cvGoal} aria-hidden /></div>
        <div className={styles.goalTxt}>
          <h3 className={styles.d3} data-reveal>우리의 목표</h3>
          <div data-reveal>
            <p className={styles.d3}>담당자에게 묻기 전에, 누구나 먼저 확인할 수 있게. 질문에서 원문까지 한 번에.</p>
            <FlameIcon className={styles.markIc} />
            <p className={styles.bs}>기다리는 시간은 줄이고,<br />확인은 더 정확하게.</p>
          </div>
        </div>
      </section>

      {/* 4. 사내에서만 */}
      <section className={styles.drops} data-nav="dark">
        <canvas className={styles.fill} ref={cvDrops} aria-hidden />
        <div className={styles.center}><h2 className={styles.d1} data-reveal>사내에서 만들고,<br />사내에서만 돕니다.</h2></div>
        <p className={styles.dropsNote} data-reveal>문서와 대화 기록은 원내 서버에만 머뭅니다.</p>
      </section>

      {/* 5. 네 가지 약속 */}
      <section className={styles.pillars} data-nav="light" data-anchor="pillars">
        <div className={styles.plLeft}>
          <div>
            <p className={styles.cap}>네 가지 약속</p>
            <h3 key={`h${pill}`} className={`${styles.d3} ${styles.plH} ${styles.swap}`}>{PILLARS[pill].h}</h3>
            <p key={`p${pill}`} className={`${styles.bs} ${styles.plP} ${styles.swap}`}>{PILLARS[pill].p}</p>
            {askBtn("질문하러 가기")}
          </div>
          <div className={styles.tabs} role="tablist" aria-label="네 가지 약속">
            {PILLARS.map((p, i) => (
              <button type="button" role="tab" aria-selected={i === pill} key={p.tab} className={i === pill ? styles.tabOn : undefined} onClick={() => choosePill(i)}>
                <Arrow />{p.tab}
              </button>
            ))}
          </div>
        </div>
        <div className={styles.ring}>
          <svg viewBox="0 0 100 100" aria-hidden>
            <circle cx="50" cy="50" r="49.6" fill="none" className={styles.ringBase} strokeWidth=".25" />
            <circle ref={ringRef} cx="50" cy="50" r="49.6" fill="none" className={styles.ringBar} strokeWidth=".35" strokeDasharray="311.6" strokeDashoffset="311.6" strokeLinecap="round" />
          </svg>
          <canvas ref={cvPill} aria-hidden />
        </div>
        <div className={styles.diamond}>
          <div className={styles.pdots}>{PILLARS.map((p, i) => <button type="button" key={p.tab} aria-label={p.tab} className={i === pill ? styles.pdotOn : undefined} onClick={() => choosePill(i)} />)}</div>
        </div>
      </section>

      {/* 6. 질문에서 원문까지 */}
      <section className={styles.concept} data-nav="dark">
        <canvas className={styles.fill} ref={cvConcept} aria-hidden />
        <div className={styles.center}><h2 className={styles.d1} data-reveal>질문에서 원문까지</h2><p className={styles.ts} data-reveal>호롱이 답을 찾는 순서</p></div>
      </section>

      {/* 7. 일하는 순서 */}
      <section className={styles.how} data-nav="dark" data-anchor="how">
        <div className={styles.howL}>
          <p className={styles.cap}>일하는 순서</p>
          <h3 className={styles.d3}>질문에서 원문까지,<br />네 단계</h3>
          <p className={styles.bs}>말하듯 물어보면 호롱이 문서를 찾고, 맞춰 보고, 출처와 함께 답합니다.</p>
          {askBtn("질문하러 가기")}
          <div className={styles.howTile}><canvas className={styles.fill} ref={cvHow} aria-hidden /></div>
        </div>
        <div>
          {STEPS.map((s, i) => (
            <div className={styles.cat} key={s.t} data-reveal>
              <h3 className={styles.tm}><i>{i + 1}</i>{s.t}</h3>
              {s.rows.map((r, j) => <div className={styles.row} key={r}><span>{i + 1}.{j + 1}</span><span>{r}</span></div>)}
            </div>
          ))}
        </div>
      </section>

      {/* 8. 문서 현황 */}
      <section className={styles.corpus} data-nav="light" data-anchor="corpus">
        <h2 className={styles.d1} data-reveal>문서 현황</h2>
        <div className={styles.band}>
          <div className={styles.tbl} data-reveal>
            <div className={`${styles.tr} ${styles.th}`}><span>분류</span><span>무엇이 있나</span><span>건수</span><span>상태</span><span /></div>
            {rows.map((r) => (
              <div className={styles.tr} key={r.nm}>
                <span className={styles.nm}>{r.nm}</span><span>{r.d}</span>
                <span className={r.n ? styles.n : styles.nSans}>{r.n ? r.n.toLocaleString() : "PDF · 한글"}</span>
                <span><span className={styles.st}>현행</span></span>
                {go(r.href, <>열어 보기 <Arrow /></>)}
              </div>
            ))}
          </div>
          <p className={styles.footN}>건수는 문서 기준일 {CORPUS_AS_OF} 기준입니다. 답변은 참고용이며 최종 확인은 규정 원문으로 해 주세요.</p>
        </div>
      </section>

      {/* 9. 업무 도구 */}
      <section className={styles.tools} data-nav="light">
        <h2 className={styles.d1} data-reveal>업무 도구</h2>
        <div className={styles.cards}>
          <div className={styles.card} data-reveal><div><span className={styles.tag}>{counts?.journeys ? `여정 ${counts.journeys}종` : "여정"}</span></div><div><h4>업무 한 장</h4><p>자주 하는 행정 업무를 상황별로 한 장에 정리했어요. 순서대로 따라가면 됩니다.</p></div></div>
          <div className={`${styles.card} ${styles.cardDark}`} data-reveal><div><span className={styles.tag}>달력</span></div><div><h4>업무 캘린더</h4><p>이번 달 챙길 행정 일정을 한눈에 봐요. 1년 치도 한 화면에.</p></div></div>
          <div className={`${styles.card} ${styles.cardGray}`} data-reveal><div><span className={styles.tag}>PDF · 한글</span></div><div><h4>서식 찾기</h4><p>별지 서식을 번호·이름으로 찾아 원문 그대로 내려받아요.</p></div></div>
        </div>
      </section>

      {/* 10. 마지막 — 시작하기 */}
      <section className={styles.final} data-nav="dark">
        <canvas className={styles.fill} ref={cvFin} aria-hidden />
        <div className={styles.finalIn}>
          <h2 className={styles.d1} data-reveal>물어보면,<br />문서가 답합니다.</h2>
          <p className={styles.ts} data-reveal>KEI 임직원이라면 지금 바로 시작하세요.</p>
          {home ? (
            <div className={styles.finalLogin} data-reveal>{onAuthed ? <Login onAuthed={onAuthed} embedded tone="glass" /> : null}</div>
          ) : (
            <div className={styles.finalBtns} data-reveal>
              {me === undefined ? null : <Link href="/" className={styles.white}>{me ? "질문하러 가기" : "로그인하고 시작하기"} <Arrow /></Link>}
            </div>
          )}
        </div>
      </section>

      <footer className={styles.footer} data-nav="dark">
        <div className={styles.fTop}>
          <div><p className={styles.ts}>호롱 · KEI 행정 가이드</p><p>행정 문서를 근거로 답하는 사내 전용 행정 도우미</p></div>
          <div><p className={styles.ts}>이 페이지</p>{NAV.map(([l, to]) => <button type="button" key={l} onClick={() => jump(to)}>{l}</button>)}</div>
          <div><p className={styles.ts}>안내</p><p>문서 기준일 {CORPUS_AS_OF}</p><p>답변은 참고용, 최종 확인은 원문으로</p><p>문의는 시스템 관리자에게</p></div>
        </div>
        <div className={styles.fBig}>호롱<small>사내 전용 · 모든 데이터는 원내 서버에만<br />KEI 행정 가이드</small></div>
      </footer>

      {/* 로그인 서랍 — 내비 '로그인'·히어로 버튼·바로가기 */}
      {home ? (
        <>
          <div className={`${styles.scrim} ${drawer ? styles.open : ""}`} onClick={() => setDrawer(false)} aria-hidden />
          <aside className={`${styles.drawer} ${drawer ? styles.open : ""}`} aria-label="로그인" aria-hidden={!drawer}>
            <button type="button" className={styles.x} onClick={() => setDrawer(false)} aria-label="닫기">
              <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden><path d="m3.5 3.5 7 7m0-7-7 7" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>
            </button>
            {drawer && onAuthed ? <Login onAuthed={onAuthed} embedded tone="glass" /> : null}
          </aside>
        </>
      ) : null}
    </div>
  );
}
