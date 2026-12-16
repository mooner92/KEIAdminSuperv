import { useEffect, useRef } from "react";
import { createGlass } from "../landing/glass";
import { tileScene } from "../landing/scenes";
import HorongMark from "./HorongMark";

/** 유리 타일 속 백자 호롱(docs/76 §9) — 빈 채팅 화면의 인사 그림. 소개 페이지와 같은 WebGL 렌더러.
 *  보일 때만 그리고(불꽃이 흔들림), 동작 줄이기면 한 장만 그린다. WebGL이 없으면 로고로 대신한다.
 *  크기·모서리는 부르는 쪽 className이 정한다(정사각 권장 — 장면이 정사각 기준). */
export default function HorongTile({ className }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const fallback = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const g = createGlass(el, 2);
    const showFallback = () => { el.style.display = "none"; if (fallback.current) fallback.current.style.display = "grid"; };
    if (g.status === "dead") { showFallback(); return; }
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0, vis = true;
    const io = new IntersectionObserver(([e]) => { vis = e.isIntersecting; });
    io.observe(el);
    const t0 = performance.now();
    let last = -1e9;
    // 셰이더는 GPU가 뒤에서 컴파일한다(docs/76 §10) — 끝날 때까지 프레임마다 다시 시도.
    // 불꽃 흔들림은 30fps로 충분(GPU 일 절반). 동작 줄이기면 첫 장만 그리고 멈춘다(그래픽 가속이 없으면 처음부터 로고 — docs/76 §13)
    const frame = (now: number) => {
      if (g.status === "dead") { showFallback(); return; }
      const still = reduced;
      let drew = false;
      if (vis && now - last >= 31) {
        g.size();
        drew = g.draw(tileScene(g.W, g.H, still ? 0 : (now - t0) / 1000));
        if (drew) last = now;
      }
      if (!still || !drew) raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => { cancelAnimationFrame(raf); io.disconnect(); g.dispose(); };
  }, []);
  return (
    <div className={className} aria-hidden>
      <canvas ref={ref} style={{ width: "100%", height: "100%", display: "block", borderRadius: "inherit" }} />
      <div ref={fallback} style={{ display: "none", placeItems: "center", width: "100%", height: "100%" }}><HorongMark size={56} /></div>
    </div>
  );
}
