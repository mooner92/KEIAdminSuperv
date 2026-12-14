// docs/76 수용 기준 실렌더 검증 — 소개(랜딩) '청록 유리': /about · 비로그인 '/' · 로그인 서랍 · flag off.
// (docs/36·46·47의 슬라이드/스냅 기준은 docs/76으로 대체됐다 — 화면 고정 스크롤 상자 + sticky 무대.)
import { chromium } from "playwright";

// ⛔ 라이브 계정 비밀번호를 코드에 두지 않는다(보안 스캔 F1/F3/F12).
//    실행: set -a; . tools/.test_credentials; set +a; node <이 파일>
//    ⛔ admintest는 실재하지 않는 계정이다 — 기본값은 상주 픽스처 b6test.
const TEST_USER = process.env.APP_TEST_USER || "b6test";
const TEST_PW = process.env.APP_TEST_PASS;
if (!TEST_PW) {
  console.error("❌ APP_TEST_PASS 미설정 — 검증 계정 비밀번호는 환경변수로만 받습니다.");
  process.exit(2);
}
const BASE = process.env.VERIFY_BASE || "http://localhost:3199";
// 헤드리스는 GPU가 없어 WebGL을 CPU(SwiftShader)로 그린다 — 동작 줄이기로 연속 렌더를 끄면 스크롤 때만 그린다.
const b = await chromium.launch({ args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
import { makeCheck } from "./verify-lib.mjs";
const { check, finish } = makeCheck();
const ROOT = "[data-landing]";
const errorsOf = (page) => { const errs = []; page.on("pageerror", (e) => errs.push(e.message)); return errs; };

// ① /about (로그인 상태)
const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
await ctx.request.post(BASE + "/api/app/auth/login", { data: { username: TEST_USER, password: TEST_PW } });
const p = await ctx.newPage();
const pErr = errorsOf(p);
await p.goto(BASE + "/about/", { waitUntil: "load" });
await p.waitForSelector(ROOT, { timeout: 10000 }).catch(() => {});
await p.waitForTimeout(1500);
const body = await p.innerText("body");
check("① 히어로 문구", body.includes("물어보면") && body.includes("문서가 답합니다"));
check("① /about 로그인 폼 없음", (await p.locator('input[autocomplete="username"]').count()) === 0);
check("① 가드레일 문구(지어내지 않음)", body.includes("규정에서 확인되지 않습니다"));
check("① 로그인 상태 → 질문하러 가기", body.includes("질문하러 가기"));
const heroTypo = await p.locator("h1").first().evaluate(async (el) => {
  const cs = getComputedStyle(el);
  await document.fonts.ready;
  return { size: parseFloat(cs.fontSize), ls: parseFloat(cs.letterSpacing), w: parseFloat(cs.fontWeight), fam: cs.fontFamily.slice(0, 24),
    loaded: document.fonts.check(`300 48px "Paperlogy"`, "문서") };
});
check("① 히어로 대형 타이포(≥42px·음수 자간·페이퍼로지 가는 굵기 ≤350·글꼴 실제 로드)", heroTypo.size >= 42 && heroTypo.ls < 0 && heroTypo.w <= 350 && heroTypo.fam.replace(/"/g, "").startsWith("Paperlogy") && heroTypo.loaded, JSON.stringify(heroTypo));
// 수치 패널은 스크롤 구간에서만 보인다(처음엔 숨김) — 보이는 글자(innerText) 대신 textContent로 읽는다
const meta = await p.locator('[aria-label="코퍼스 규모(빌드타임 실측)"]').textContent().catch(() => "") || "";
check("① 코퍼스 수치(빌드타임 실측)", /\d{2,}/.test(meta) && meta.includes("규정 원문"), meta.replace(/\s+/g, " ").slice(0, 60));
check("① 유리 캔버스 8개", (await p.locator(`${ROOT} canvas`).count()) === 8);
const pillScroll = await p.evaluate(async (sel) => {
  const root = document.querySelector(sel);
  const btn = [...root.querySelectorAll("header nav button")].find((x) => x.textContent.includes("네 가지 약속"));
  btn.click();
  await new Promise((r) => setTimeout(r, 300));
  const target = root.querySelector('[data-anchor="pillars"]').offsetTop;
  return { top: root.scrollTop, target };
}, ROOT);
check("② 내비 알약 → 페이지 안 구간 이동(동작 줄이기: 즉시)", Math.abs(pillScroll.top - pillScroll.target) < 4, JSON.stringify(pillScroll));
check("① 페이지 오류 없음", pErr.length === 0, pErr.join(" | ").slice(0, 120));
await p.screenshot({ path: "verify-landing.png" });

// ③ 다크 테마 — 소개는 테마 불변(흰 바탕·청록 글자 유지)
const pd = await ctx.newPage();
await pd.addInitScript(() => localStorage.setItem("kei-theme", "dark"));
await pd.goto(BASE + "/about/", { waitUntil: "load" });
await pd.waitForSelector(ROOT, { timeout: 10000 }).catch(() => {});
const darkBg = await pd.evaluate((sel) => getComputedStyle(document.querySelector(sel)).backgroundColor, ROOT);
check("③ 다크: 소개는 테마 불변", darkBg === "rgb(255, 255, 255)", darkBg);
await pd.close();

// ④ 375px — 가로 스크롤 0
const pm = await ctx.newPage();
await pm.setViewportSize({ width: 375, height: 800 });
await pm.goto(BASE + "/about/", { waitUntil: "load" });
await pm.waitForSelector(ROOT, { timeout: 10000 }).catch(() => {});
await pm.waitForTimeout(800);
check("④ 375px 가로 스크롤 없음", await pm.evaluate((sel) => {
  const r = document.querySelector(sel);
  return document.documentElement.scrollWidth <= innerWidth + 1 && r.scrollWidth <= r.clientWidth + 1;
}, ROOT));
await pm.close();

// ⑤ reduced-motion — 리빌 요소가 즉시 보임(이동 0)
const pr = await ctx.newPage();
await pr.goto(BASE + "/about/", { waitUntil: "load" });
await pr.waitForSelector(ROOT, { timeout: 10000 }).catch(() => {});
await pr.waitForTimeout(800);
const rm = await pr.evaluate(() =>
  [...document.querySelectorAll("[data-reveal]")].slice(0, 6).map((el) => {
    const cs = getComputedStyle(el);
    return { op: parseFloat(cs.opacity), tf: cs.transform };
  }));
check("⑤ reduced-motion: 이동 없음 + 표시(op>0.9)",
  rm.length > 0 && rm.every((x) => x.op > 0.9 && (x.tf === "none" || x.tf === "matrix(1, 0, 0, 1, 0, 0)")),
  JSON.stringify(rm.map((x) => x.op.toFixed(2))));
await pr.close();

// ⑥ flag off — /about 준비 중 + '/' 기존 Login 폼
const ctxOff = await b.newContext();
await ctxOff.route("**/api/app/flags**", async (route) => {
  try {
    const r = await route.fetch();
    const j = await r.json();
    j.landing_page = false;
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  } catch { await route.abort().catch(() => {}); }
});
const poff = await ctxOff.newPage();
await poff.goto(BASE + "/about/", { waitUntil: "load" });
const offAbout = await poff.waitForFunction(() => document.body.innerText.includes("준비 중"),
  undefined, { timeout: 8000 }).then(() => true).catch(() => false);
check("⑥ flag off: /about 준비 중", offAbout);
await poff.goto(BASE + "/", { waitUntil: "load" });
const offHome = await poff.waitForFunction(() => {
  const t = document.body.innerText;
  return t.includes("로그인") && !t.includes("문서가 답합니다") && !document.querySelector("[data-landing]");
}, undefined, { timeout: 8000 }).then(() => true).catch(() => false);
check("⑥ flag off: '/' 기존 Login 폼(소개 미노출)", offHome);
await ctxOff.close().catch(() => {});

// ⑦ 비로그인 '/' — 소개 + 로그인 1클릭 + track 0건 + 앱 메뉴 없음
const ctxAnon = await b.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" });
const pa = await ctxAnon.newPage();
let anonTracks = 0;
pa.on("request", (r) => { if (r.url().includes("/api/app/track")) anonTracks++; });
await pa.goto(BASE + "/", { waitUntil: "load" });
const landed = await pa.waitForFunction(() => document.querySelector("[data-landing]") && document.body.innerText.includes("문서가 답합니다"),
  undefined, { timeout: 8000 }).then(() => true).catch(() => false);
check("⑦ 비로그인 '/': 소개 표시", landed);
await pa.waitForTimeout(800);
check("⑦ 처음 온 사람: 서랍 닫힘", (await pa.locator('aside[aria-label="로그인"] input').count()) === 0);
await pa.locator("header button:has-text('로그인')").click();
await pa.waitForTimeout(1200);
const drawerInput = await pa.evaluate(() => {
  const i = document.querySelector('aside[aria-label="로그인"] input[autocomplete="username"]');
  if (!i) return false;
  const r = i.getBoundingClientRect();
  return r.top > 0 && r.bottom < innerHeight && r.left >= 0 && r.right <= innerWidth;
});
check("⑦ 내비 '로그인' 1클릭 → 서랍 로그인 입력 가시", drawerInput);
await pa.keyboard.press("Escape");
await pa.waitForTimeout(900);
check("⑦ Esc → 서랍 닫힘", (await pa.locator('aside[aria-label="로그인"] input').count()) === 0);
check("⑦ 마지막 구간 로그인 카드", (await pa.locator(`${ROOT} section input[autocomplete="username"]`).count()) === 1);
await pa.waitForTimeout(1000);
check("⑦ 비로그인 track 전송 0건(401 노이즈 근절)", anonTracks === 0, String(anonTracks));
const hdr = await pa.innerText(`${ROOT} header`);
check("⑦ 비로그인: 앱 메뉴 없음(구간 이동만)", !/규정 둘러보기|관계 그래프|지금 KEI|문서 찾기|업무 캘린더|질문하기/.test(hdr), hdr.replace(/\s+/g, " ").slice(0, 80));
check("⑦ 비로그인: 푸터 소개 링크 없음", (await pa.locator('footer a[href="/about/"]').count()) === 0);
await pa.screenshot({ path: "verify-landing-home.png" });
await ctxAnon.close().catch(() => {});

// ⑦-2 돌아온 사용자(이 브라우저에서 로그인한 적 있음) — 서랍이 바로 열림
const ctxBack = await b.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: "reduce" });
await ctxBack.addInitScript(() => localStorage.setItem("horong-returning", "1"));
const pb = await ctxBack.newPage();
await pb.goto(BASE + "/", { waitUntil: "load" });
const autoOpen = await pb.waitForFunction(() => !!document.querySelector('aside[aria-label="로그인"] input[autocomplete="username"]'),
  undefined, { timeout: 8000 }).then(() => true).catch(() => false);
check("⑦-2 돌아온 사용자: 로그인 서랍 자동 열림(0클릭)", autoOpen);
await ctxBack.close().catch(() => {});

// ⑧ 로그인 후 '/' 기존 채팅 불변 + 사이드바 아래 '소개' 링크(Layout libFoot — footer 태그가 아니다)
await p.goto(BASE + "/", { waitUntil: "load" });
await p.waitForTimeout(1500);
const chatBody = await p.innerText("body");
check("⑧ 로그인 '/': 채팅 유지(소개 없음)", (await p.locator(ROOT).count()) === 0 && ((await p.locator("textarea, input[placeholder*='질문']").count()) > 0
  || chatBody.includes("무엇이든 물어보세요") || chatBody.includes("질문")));
check("⑧ 사이드바 소개 링크", (await p.locator('a[href="/about/"]').count()) >= 1);

await b.close();
process.exit(finish());
