// 소개 페이지 유리 렌더러(docs/76) — 캔버스 하나에 프래그먼트 셰이더 하나.
// 외부 라이브러리 0: WebGL1 + 화면 공간 유리(구슬·둥근 타일)와 전통 호롱(흰 백자 호롱·무명 심지·불꽃, 나무 등잔대)을 직접 그린다.
// 그림은 전부 실시간 렌더라 이미지 자산·저작권 문제가 없다. WebGL이 없으면 부르는 쪽이 폴백을 붙인다(status "dead").

export type RGB = [number, number, number];
/** 구슬: [x, y, r, 보임(0~1)] — CSS px, 캔버스 왼쪽 위 기준 */
export type Circle = [number, number, number, number];
/** 호롱: [x, y, 높이, 보임, 등잔대(1이면 나무 받침대 위)] — 중심 기준. 높이 = 받침대 전체 또는 호롱(불꽃 끝~굽) */
type Lamp = [number, number, number, number, number?];
/** 유리 타일: [cx, cy, 반폭, 반높이, 모서리 반지름, 보임] */
type Box = [number, number, number, number, number, number];
export type Scene = {
  time: number;
  bg: [RGB, RGB, RGB, RGB]; // 위 → 아래 그라데이션 4색
  stops?: [number, number]; // 가운데 두 색의 위치(0~1)
  tint?: RGB; // 유리 가장자리 흡수색
  circles?: Circle[];
  box?: Box | null;
  lamps?: Lamp[];
  flame?: number; // 불꽃 세기
};

const MAXC = 18;
const MAXL = 3;

export const hex = (h: string): RGB => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255) as RGB;

const VS = "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
const FS = `
precision highp float;
#define MAXC ${MAXC}
#define MAXL ${MAXL}
uniform vec2 uRes; uniform float uDpr; uniform float uTime;
uniform vec3 uBg0; uniform vec3 uBg1; uniform vec3 uBg2; uniform vec3 uBg3; uniform vec2 uStops;
uniform vec3 uTint;
uniform vec4 uC[MAXC]; uniform int uN;
uniform vec4 uBox; uniform vec2 uBoxP;
uniform vec4 uL[MAXL]; uniform float uLS[MAXL]; uniform int uNL; uniform float uFlame;
float H;

float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
vec3 bgc(float y){
  float t = clamp(y / H, 0.0, 1.0);
  vec3 c = mix(uBg0, uBg1, smoothstep(0.0, uStops.x, t));
  c = mix(c, uBg2, smoothstep(uStops.x, uStops.y, t));
  return mix(c, uBg3, smoothstep(uStops.y, 1.0, t));
}
float sdRBox(vec2 p, vec2 b, float r){ vec2 q = abs(p) - b + r; return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r; }
float sdE(vec2 p, vec2 r){ return (length(p / r) - 1.0) * min(r.x, r.y); }
float sdSeg(vec2 p, vec2 a, vec2 b){ vec2 pa = p - a, ba = b - a; return length(pa - ba * clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0)); }
float cov(float d, float px){ return clamp(0.5 - d / px, 0.0, 1.0); }
float flameD(vec2 u){
  float wob = 0.010 * sin(uTime * 7.0 + u.y * 28.0) + 0.005 * sin(uTime * 13.0 + u.y * 51.0);
  u.x += wob * clamp(-u.y * 8.0 + 0.4, 0.0, 1.0);
  u /= 0.19;
  float yb = 0.17;
  float up = step(u.y, yb);
  vec2 v = vec2(u.x * (1.0 + 1.6 * clamp(yb - u.y, 0.0, 1.2)), (u.y - yb) * mix(1.0, 0.5, up));
  return (length(v) - 0.22) * 0.19;
}
// 흰 백자 — 살짝 푸른 흰빛, 주변(배경) 반사 + 위왼쪽 빛 + 불빛(wl) + 유약 정반사
vec3 whiteLit(vec3 n, vec3 env, float wl, float occ){
  vec3 Lk = normalize(vec3(-0.55, -0.72, 0.45));
  float w = clamp(dot(n, Lk) * 0.5 + 0.5, 0.0, 1.0);
  vec3 c = vec3(0.93, 0.945, 0.94) * (mix(env, vec3(1.0), 0.45) * 0.34 + vec3(1.0, 0.99, 0.97) * (0.12 + 0.76 * w * w)) * occ;
  c += vec3(1.0, 0.62, 0.32) * wl;
  float sp = max(dot(n, normalize(Lk + vec3(0.0, 0.0, 1.0))), 0.0);
  c += pow(sp, 80.0) * 0.75 + pow(sp, 12.0) * 0.05;
  c = mix(c, env * 1.05 + 0.04, pow(1.0 - clamp(n.z, 0.0, 1.0), 3.0) * 0.45);
  return c;
}
// 옻칠한 짙은 나무(등잔대) — s: 가로 -1~1(원기둥 음영)
vec3 woodLit(float s, float y, float S, float wl){
  float l = 0.42 + 0.85 * exp(-pow((s + 0.42) / 0.3, 2.0)) + 0.3 * exp(-pow((s - 0.78) / 0.12, 2.0));
  vec3 c = vec3(0.125, 0.082, 0.06) * l;
  c *= 0.9 + 0.1 * sin(y * S * 0.3 + 2.0 * sin(y * S * 0.043));
  c += vec3(0.92, 0.93, 0.94) * 0.14 * exp(-pow((s + 0.55) / 0.07, 2.0));
  return c + vec3(1.0, 0.55, 0.25) * wl;
}
float warmAt(vec2 q, vec2 fp, vec3 n, float fl, float k){
  vec2 d = fp - q;
  return fl * 0.75 * max(dot(n, normalize(vec3(d, 0.12 * k))), 0.0) / (1.0 + 14.0 * dot(d, d) / (k * k));
}
// 백자 호롱 — 단위: 호롱 높이 1(불꽃 끝 -0.46 ~ 굽 0.5), y 아래로 +. oy: 화면 y(px), ground: 바닥 그림자
vec3 hoAt(vec2 q, vec3 col, float vis, float S, float oy, float fl, float ground){
  float px = 1.0 / S;
  vec2 fp = vec2(0.0, -0.21);
  if (ground > 0.5) col *= 1.0 - 0.3 * vis * smoothstep(0.05, -0.04, sdE(q - vec2(0.0, 0.5), vec2(0.36, 0.035)));
  vec2 fq = vec2(q.x * 1.9, q.y + 0.27) / 2.5;
  float fu = flameD(fq), fd = fu * 1.7;
  col += vis * fl * vec3(1.0, 0.8, 0.55) * 0.2 * exp(-max(fd, 0.0) * 22.0);
  if (abs(q.x) > 0.6 || q.y < -0.62 || q.y > 0.62) return col;
  // 손잡이(고리) — 몸통 밖으로 나온 부분만
  vec2 hv = q - vec2(0.33, 0.215); float hr = length(hv);
  float ah = cov(max(abs(hr - 0.085) - 0.026, 0.27 - q.x), px) * vis;
  if (ah > 0.0) {
    float tt = clamp((hr - 0.085) / 0.026, -1.0, 1.0);
    vec3 n = normalize(vec3(hv / max(hr, 1e-4) * tt, sqrt(max(1.0 - tt * tt, 0.0)) + 0.05));
    col = mix(col, whiteLit(n, bgc(oy + q.y * S), warmAt(q, fp, n, fl, 1.0), 0.93), ah);
  }
  // 몸통(둥근 항아리꼴) + 굽
  float yn = clamp((q.y - 0.25) / 0.235, -1.0, 1.0);
  vec2 bq = (q - vec2(0.0, 0.25)) / vec2(0.29 * (1.0 + 0.07 * yn), 0.235);
  float r = pow(pow(abs(bq.x), 2.25) + pow(abs(bq.y), 2.25), 1.0 / 2.25);
  float dB = (r - 1.0) * 0.235;
  float dF = sdRBox(q - vec2(0.0, 0.486), vec2(0.15, 0.014), 0.01);
  float ab = cov(min(dB, dF), px) * vis;
  if (ab > 0.0) {
    vec2 g = vec2(sign(bq.x) * pow(abs(bq.x), 1.25) / 0.29, sign(bq.y) * pow(abs(bq.y), 1.25) / 0.235);
    vec2 nxy = normalize(g + 1e-5) * clamp(r, 0.0, 1.0) * 0.97;
    vec3 n = vec3(nxy, sqrt(max(1.0 - dot(nxy, nxy), 0.0)));
    if (dF < dB) n = vec3(q.x / 0.15 * 0.8, 0.6, 0.4);
    n = normalize(n);
    vec3 c = whiteLit(n, bgc(oy + (q.y + nxy.y * 0.4) * S), warmAt(q, fp, n, fl, 1.0), 1.0 - 0.3 * smoothstep(0.3, 0.5, q.y));
    c += 0.07 * exp(-pow((bq.x - 0.72) / 0.1, 2.0)) * smoothstep(0.9, 0.2, abs(bq.y + 0.1));
    c = mix(c, c * 0.8, exp(-pow((q.y - 0.462) * S / 1.3, 2.0)) * step(abs(q.x), 0.2));
    col = mix(col, c, ab);
  }
  // 목 + 뚜껑(심지 꽂는 마개)
  float dN = sdRBox(q - vec2(0.0, -0.0), vec2(0.062, 0.026), 0.01);
  float an = cov(dN, px) * vis;
  if (an > 0.0) {
    float sx = clamp(q.x / 0.062, -1.0, 1.0);
    vec3 n = normalize(vec3(sx, 0.0, sqrt(1.0 - sx * sx) + 0.05));
    col = mix(col, whiteLit(n, bgc(oy + q.y * S), warmAt(q, fp, n, fl, 1.0), 0.86), an);
  }
  float dL = sdRBox(q - vec2(0.0, -0.036), vec2(0.088, 0.014), 0.012);
  float al = cov(dL, px) * vis;
  if (al > 0.0) {
    float sx = clamp(q.x / 0.088, -1.0, 1.0);
    vec3 n = normalize(vec3(sx, -0.5 * smoothstep(-0.03, -0.05, q.y), sqrt(1.0 - sx * sx) + 0.05));
    col = mix(col, whiteLit(n, bgc(oy + q.y * S), warmAt(q, fp, n, fl, 1.0), 1.0), al);
  }
  // 심지(무명실) — 아래는 흰 실, 위는 그을린 끝
  float dW = sdSeg(q, vec2(0.0, -0.048), vec2(0.004, -0.092)) - 0.01;
  float aw = cov(dW, px) * vis;
  if (aw > 0.0) {
    vec3 wc = mix(vec3(0.86, 0.82, 0.72), vec3(0.13, 0.09, 0.07), smoothstep(-0.068, -0.082, q.y));
    wc *= 0.85 + 0.15 * sin((q.y + q.x) * S * 1.4);
    wc += vec3(1.0, 0.45, 0.15) * fl * smoothstep(-0.086, -0.095, q.y);
    col = mix(col, wc, aw);
  }
  // 불꽃
  float fa = clamp(0.5 - fd / (px * 2.2), 0.0, 1.0) * vis * fl;
  if (fa > 0.0) {
    float core = smoothstep(-0.004, -0.03, fu);
    vec3 fc = mix(vec3(1.0, 0.5, 0.18), vec3(1.0, 0.82, 0.42), smoothstep(0.0, -0.012, fu));
    fc = mix(fc, vec3(1.0, 0.97, 0.86), core);
    float blue = smoothstep(0.045, 0.072, fq.y);
    fc = mix(fc, vec3(0.38, 0.52, 1.0), blue * 0.55);
    col = mix(col, fc, fa * (1.0 - 0.35 * blue));
  }
  return col;
}
// 등잔대(나무 받침대) 위 호롱 — 단위: 받침대 높이 1(-0.5 ~ 0.5)
vec3 standAt(vec2 q, vec3 col, float vis, float S, float oy, float fl){
  float px = 1.0 / S;
  const float K = 0.38; vec2 to = vec2(0.06, 0.085);
  vec2 fp = to + vec2(0.0, -0.71 * K);
  if (abs(q.x) > 0.62 || abs(q.y) > 0.62) return col;
  // 팔각 받침 — 옆면(면 셋) + 윗면
  vec2 bc = vec2(0.0, 0.43), br = vec2(0.28, 0.042);
  float dTop = sdE(q - bc, br);
  float dSide = max(abs(q.x) - br.x, max(bc.y - q.y, min(q.y - bc.y - 0.05, sdE(q - bc - vec2(0.0, 0.05), br))));
  float as_ = cov(dSide, px) * vis;
  if (as_ > 0.0) {
    float ax = abs(q.x) / br.x;
    float f = ax < 0.383 ? 0.0 : (ax < 0.924 ? 0.62 : 0.93);
    vec3 c = woodLit(sign(q.x) * f, q.y, S, 0.0) * 0.85;
    c += 0.05 * exp(-pow((ax - 0.383) * br.x * S / 1.2, 2.0)) + 0.04 * exp(-pow((ax - 0.924) * br.x * S / 1.2, 2.0));
    col = mix(col, c, as_);
  }
  float at = cov(dTop, px) * vis;
  if (at > 0.0) {
    vec3 n = normalize(vec3(q.x / br.x * 0.4, -0.85, 0.5));
    col = mix(col, woodLit(q.x / br.x * 0.5, q.y, S, warmAt(q, fp, n, fl, 1.0) * 0.6) * 1.25, at);
  }
  // 기둥 — 아래 소켓, 마디 셋, 위는 휘어진 갈고리
  const float P = -0.10;
  float pw = mix(0.015, 0.021, smoothstep(-0.35, 0.42, q.y));
  float dP = max(abs(q.x - P) - pw, max(-0.35 - q.y, q.y - 0.42));
  float dS = sdRBox(q - vec2(P, 0.405), vec2(0.046, 0.02), 0.012);
  float dR = min(min(sdRBox(q - vec2(P, 0.32), vec2(0.03, 0.008), 0.007), sdRBox(q - vec2(P, 0.15), vec2(0.028, 0.008), 0.007)), sdRBox(q - vec2(P, -0.2), vec2(0.024, 0.007), 0.006));
  vec2 cc = vec2(P + 0.052, -0.35); float cr = length(q - cc);
  float dC = max(abs(cr - 0.052) - 0.0135, q.y - cc.y);
  dC = min(dC, sdSeg(q, vec2(P + 0.104, -0.35), vec2(P + 0.11, -0.318)) - mix(0.006, 0.0135, smoothstep(-0.318, -0.35, q.y)));
  float dBr = sdSeg(q, vec2(P, 0.2), vec2(P + 0.09, 0.1)) - 0.008;
  float dPost = min(min(dP, dS), min(min(dR, dC), dBr));
  float ap = cov(dPost, px) * vis;
  if (ap > 0.0) {
    float s = clamp((q.x - P) / pw, -1.0, 1.0);
    if (dS < 0.0) s = (q.x - P) / 0.046;
    else if (dR < 0.0) s = (q.x - P) / 0.03;
    else if (dC < 0.004 && q.y < -0.33) s = clamp((cr - 0.052) / 0.0135, -1.0, 1.0);
    vec3 n = normalize(vec3(s, 0.0, sqrt(max(1.0 - s * s, 0.0)) + 0.1));
    col = mix(col, woodLit(s, q.y, S, warmAt(q, fp, n, fl, 1.0) * 0.5), ap);
  }
  // 받침 접시(호롱 올려 두는 판) — 옆 띠 + 윗면 + 오목한 안쪽
  vec2 tr = vec2(0.165, 0.032);
  float dTs = max(abs(q.x - to.x) - tr.x, max(to.y - q.y, min(q.y - to.y - 0.02, sdE(q - to - vec2(0.0, 0.02), tr))));
  float ats = cov(dTs, px) * vis;
  if (ats > 0.0) col = mix(col, woodLit((q.x - to.x) / tr.x * 0.8, q.y, S, 0.0) * 0.8, ats);
  float dTt = sdE(q - to, tr);
  float att = cov(dTt, px) * vis;
  if (att > 0.0) {
    vec3 n = normalize(vec3((q.x - to.x) / tr.x * 0.3, -0.9, 0.45));
    vec3 c = woodLit((q.x - to.x) / tr.x * 0.4, q.y, S, warmAt(q, fp, n, fl, 1.0)) * 1.2;
    c *= 1.0 - 0.18 * smoothstep(0.004, -0.004, sdE(q - to, tr * 0.8));
    c *= 1.0 - 0.45 * smoothstep(0.012, -0.01, sdE(q - to - vec2(0.004, 0.0), vec2(0.085, 0.016)));
    col = mix(col, c, att);
  }
  return hoAt((q - to + vec2(0.0, 0.5 * K)) / K, col, vis, S * K, oy, fl, 0.0);
}
vec3 lampAt(vec2 q, vec3 col, float vis, float S, float oy, float stand){
  float fl = uFlame * (0.94 + 0.06 * sin(uTime * 9.0) * sin(uTime * 3.7 + 1.0));
  vec2 fp = stand > 0.5 ? vec2(0.06, 0.085 - 0.71 * 0.38) : vec2(0.0, -0.21);
  float k = stand > 0.5 ? 0.38 : 1.0;
  float hd = length((q - fp) * vec2(1.0, 0.8)) / k;
  col += vis * fl * (vec3(1.0, 0.58, 0.3) * 0.22 * exp(-hd * 3.2) + vec3(1.0, 0.78, 0.5) * 0.18 * exp(-hd * 9.0));
  return stand > 0.5 ? standAt(q, col, vis, S, oy, fl) : hoAt(q, col, vis, S, oy, fl, 1.0);
}
vec3 base(vec2 p){
  vec3 c = bgc(p.y);
  for (int i = 0; i < MAXL; i++) {
    if (i >= uNL) break;
    vec4 L = uL[i];
    if (L.w > 0.001) c = lampAt((p - L.xy) / L.z, c, L.w, L.z, L.y, uLS[i]);
  }
  return c;
}
vec3 shade(vec3 col, vec2 nxy, float nz, float e, float vis, float yc){
  float s = length(nxy);
  col *= mix(vec3(1.0), mix(vec3(1.0), uTint, clamp(pow(s, 4.0) * 0.75 + 0.06, 0.0, 1.0)), vis);
  float F = 0.02 + 0.85 * pow(1.0 - nz, 4.0);
  vec3 env = bgc(yc + nxy.y * H * 0.6);
  env = mix(env, vec3(1.0), 0.18 * max(nxy.y, 0.0));
  col = mix(col, env, F * vis * 0.9);
  float line = exp(-e * e / 1.6);
  vec3 lc = mix(vec3(0.09, 0.095, 0.1), vec3(1.0), smoothstep(-0.65, 0.7, nxy.y));
  col = mix(col, lc, line * vis * 0.85);
  col += vis * 0.05 * exp(-pow(e - 3.5, 2.0) / 1.5);
  float ang = atan(nxy.y, nxy.x);
  vec3 ir = 0.5 + 0.5 * cos(6.2831 * (vec3(0.0, 0.33, 0.67) + ang * 0.35 + e * 0.05));
  col += vis * 0.2 * ir * exp(-e / 2.6) * smoothstep(0.15, 0.9, abs(nxy.x));
  vec3 n = vec3(nxy, nz); vec3 Ld = normalize(vec3(-0.35, -0.7, 0.6));
  float d = max(dot(n, Ld), 0.0);
  col += vis * (pow(d, 90.0) * 0.16 + pow(d, 6.0) * 0.035);
  return col;
}
float boxD(vec2 p){ return sdRBox(p - uBox.xy, uBox.zw, uBoxP.x); }
void main(){
  vec2 p = vec2(gl_FragCoord.x, uRes.y - gl_FragCoord.y) / uDpr;
  H = uRes.y / uDpr;
  vec2 off = vec2(0.0);
  float wb = 0.16 * min(uBox.z, uBox.w);
  float bd = 1.0; vec2 bg2 = vec2(0.0); float bs = 0.0; float bvis = 0.0;
  if (uBoxP.y > 0.001) {
    bd = boxD(p);
    if (bd < 1.0) {
      bg2 = normalize(vec2(boxD(p + vec2(1.0, 0.0)) - boxD(p - vec2(1.0, 0.0)), boxD(p + vec2(0.0, 1.0)) - boxD(p - vec2(0.0, 1.0))) + 1e-6);
      bs = 1.0 - clamp(-bd / wb, 0.0, 1.0);
      bvis = uBoxP.y * clamp(0.5 - bd, 0.0, 1.0);
      off += bg2 * pow(bs, 2.0) * wb * 0.55 * bvis;
    }
  }
  for (int i = 0; i < MAXC; i++) {
    if (i >= uN) break;
    vec4 c = uC[i];
    if (c.w < 0.001 || c.z < 0.5) continue;
    vec2 v = p - c.xy; float dist = length(v);
    if (dist < c.z + 1.0) {
      float s = clamp(dist / c.z, 0.0, 1.0);
      float a = c.w * clamp(c.z - dist + 0.5, 0.0, 1.0);
      off += (v / max(dist, 1e-3)) * c.z * 0.11 * pow(s, 3.0) * a;
    }
  }
  vec3 col;
  if (dot(off, off) < 0.01) col = base(p);
  else col = vec3(base(p + off * 0.95).r, base(p + off).g, base(p + off * 1.07).b);
  if (bvis > 0.0) {
    float nz = sqrt(max(1.0 - bs * bs, 0.0));
    col = shade(col, bg2 * bs, nz, max(-bd, 0.0), bvis, uBox.y);
    col += bvis * 0.05 * exp(-pow(-bd - wb, 2.0) / 2.0);
  }
  for (int i = 0; i < MAXC; i++) {
    if (i >= uN) break;
    vec4 c = uC[i];
    if (c.w < 0.001 || c.z < 0.5) continue;
    vec2 v = p - c.xy; float dist = length(v);
    if (dist < c.z + 1.0) {
      float s = clamp(dist / c.z, 0.0, 1.0);
      float a = c.w * clamp(c.z - dist + 0.5, 0.0, 1.0);
      vec2 nxy = (v / max(dist, 1e-3)) * s;
      col = shade(col, nxy, sqrt(max(1.0 - s * s, 0.0)), c.z - dist, a, c.y);
    }
  }
  gl_FragColor = vec4(col + (hash(p + uTime) - 0.5) / 255.0, 1.0);
}`;

export type GlassRenderer = {
  /** pending: 셰이더를 GPU가 뒤에서 컴파일하는 중 · ok: 그릴 수 있음 · dead: WebGL을 못 씀(부르는 쪽이 폴백) */
  status: "pending" | "ok" | "dead";
  W: number;
  H: number;
  /** 해상도 배율(0~1) — 느린 그래픽에서 부르는 쪽이 낮춘다. 바꾼 뒤 다음 size()부터 적용 */
  scale: number;
  /** 캔버스 CSS 크기에 맞춰 버퍼를 맞춘다(바뀌면 true) */
  size: () => boolean;
  /** 그렸으면 true. 아직 컴파일 중이면 아무것도 안 하고 false(다음 프레임에 다시 부르면 된다) */
  draw: (s: Scene) => boolean;
  dispose: () => void;
};

/** 유리 그림을 쉬는 브라우저 기억(docs/76 §13). 그래픽 가속이 없는 PC는 셰이더를 CPU로 번역하느라 화면 전체가
 *  수 초(사무용 PC에서 10초 가까이) 멈췄고, 새로고침마다 되풀이됐다. 가속이 없거나, 준비하는 동안 화면이 1초 넘게
 *  멈춘 적이 있으면 7일 동안 처음부터 WebGL을 만들지 않는다(부르는 쪽이 CSS 그림·로고로 대신 — status "dead"). */
const OFF_KEY = "horong.glass.off";
const OFF_MS = 7 * 24 * 3600 * 1000;
const STALL_MS = 1000;
let offMemo: boolean | null = null;
export function glassOff(): boolean {
  if (offMemo === null) {
    try { offMemo = Number(localStorage.getItem(OFF_KEY) || 0) > Date.now(); } catch { offMemo = false; }
  }
  return offMemo;
}
function rememberGlassOff() {
  offMemo = true;
  try { localStorage.setItem(OFF_KEY, String(Date.now() + OFF_MS)); } catch { /* 저장 못 하면 이번 방문만 */ }
}
/** 셰이더 준비 중인 렌더러 수 — 하나라도 있으면 화면 멈춤을 잰다(한 페이지에 감시 하나, 최대 10초) */
let pendingCount = 0;
let watching = false;
function watchStall() {
  if (watching) return;
  watching = true;
  let prev = 0;
  const stopAt = performance.now() + 10_000;
  // 탭이 숨으면 프레임이 멈추는 게 정상 — 돌아온 첫 프레임을 멈춤으로 세지 않는다
  const reset = () => { prev = 0; };
  document.addEventListener("visibilitychange", reset);
  const tick = (t: number) => {
    if (prev && !document.hidden && t - prev > STALL_MS) rememberGlassOff();
    prev = document.hidden ? 0 : t;
    if (pendingCount > 0 && t < stopAt) requestAnimationFrame(tick);
    else { watching = false; document.removeEventListener("visibilitychange", reset); }
  };
  requestAnimationFrame(tick);
}

const UNIFORMS = ["uRes", "uDpr", "uTime", "uBg0", "uBg1", "uBg2", "uBg3", "uStops", "uTint", "uC", "uN", "uBox", "uBoxP", "uL", "uLS", "uNL", "uFlame"] as const;
type ParallelCompile = { COMPLETION_STATUS_KHR: number };

/** maxDpr: 전면 캔버스는 1.25로 낮춰 내장 그래픽에서도 가볍게.
 *  ⚠ 컴파일 결과(COMPILE/LINK_STATUS)를 만들자마자 묻지 않는다 — 묻는 순간 컴파일이 끝날 때까지 메인 스레드가
 *  멈춘다(첫 방문·빈 셰이더 캐시에서 캔버스당 수백 ms~수 초, docs/76 §10). KHR_parallel_shader_compile로 끝났는지만
 *  매 프레임 확인하고, 끝난 뒤 첫 장을 그리며 캔버스를 드러낸다(그 전엔 투명 — 아래 CSS 배경이 보인다). */
export function createGlass(canvas: HTMLCanvasElement, maxDpr = 1.5): GlassRenderer {
  let dpr = 1;
  const o: GlassRenderer = {
    status: "pending", W: 1, H: 1, scale: 1,
    size() {
      const r = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, maxDpr) * o.scale;
      const w = Math.max(1, Math.round(r.width * dpr)), h = Math.max(1, Math.round(r.height * dpr));
      o.W = r.width; o.H = r.height;
      if (canvas.width === w && canvas.height === h) return false;
      canvas.width = w; canvas.height = h;
      return true;
    },
    draw: () => false,
    dispose: () => {},
  };
  // 버퍼 크기는 컴파일을 맡기기 **전에** 맞춘다 — 컴파일 중에 canvas.width를 바꾸면 GPU가 컴파일을 끝낼 때까지
  // 메인 스레드가 기다려, 뒤로 돌린 보람이 없다(docs/76 §10)
  if (glassOff()) { o.status = "dead"; return o; }
  o.size();
  // failIfMajorPerformanceCaveat: 그래픽 가속이 없으면(SwiftShader·WARP 등) 브라우저가 문맥을 주지 않는다 → 셰이더 번역 자체를 안 한다
  const gl = canvas.getContext("webgl", { antialias: false, alpha: false, powerPreference: "low-power", failIfMajorPerformanceCaveat: true });
  if (!gl) { rememberGlassOff(); o.status = "dead"; return o; }
  try {
    // 위 옵션을 무시하는 브라우저 대비 — 이름으로 한 번 더 거른다
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    const name = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : "";
    if (/swiftshader|llvmpipe|softpipe|software|basic render/i.test(name)) {
      gl.getExtension("WEBGL_lose_context")?.loseContext();
      rememberGlassOff(); o.status = "dead"; return o;
    }
  } catch { /* 모르면 GPU로 본다 */ }
  const par = gl.getExtension("KHR_parallel_shader_compile") as ParallelCompile | null;
  const shader = (type: number, src: string) => {
    const sh = gl.createShader(type)!;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    return sh;
  };
  const vs = shader(gl.VERTEX_SHADER, VS), fs = shader(gl.FRAGMENT_SHADER, FS);
  const pr = gl.createProgram()!;
  gl.attachShader(pr, vs);
  gl.attachShader(pr, fs);
  gl.bindAttribLocation(pr, 0, "a");
  gl.linkProgram(pr);
  canvas.style.opacity = "0";
  pendingCount++;
  watchStall();
  let counted = true;
  const settle = () => { if (counted) { counted = false; pendingCount--; } };
  let buf: WebGLBuffer | null = null;
  let U = {} as Record<(typeof UNIFORMS)[number], WebGLUniformLocation | null>;
  const C = new Float32Array(MAXC * 4), L = new Float32Array(MAXL * 4), LS = new Float32Array(MAXL);
  let shown = false;
  /** 컴파일이 끝났으면 마무리하고 true. 확장이 없는 브라우저는 여기서 한 번 기다린다(예전과 같음) */
  const ready = (): boolean => {
    if (o.status !== "pending") return o.status === "ok";
    if (par && !gl.getProgramParameter(pr, par.COMPLETION_STATUS_KHR)) return false;
    settle();
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) { o.status = "dead"; canvas.style.opacity = ""; return false; }
    gl.useProgram(pr);
    buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    U = Object.fromEntries(UNIFORMS.map((n) => [n, gl.getUniformLocation(pr, n)])) as typeof U;
    o.status = "ok";
    return true;
  };
  o.draw = (s) => {
    if (!ready()) return false;
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.uniform2f(U.uRes, canvas.width, canvas.height);
    gl.uniform1f(U.uDpr, dpr);
    gl.uniform1f(U.uTime, s.time);
    gl.uniform3fv(U.uBg0, s.bg[0]); gl.uniform3fv(U.uBg1, s.bg[1]); gl.uniform3fv(U.uBg2, s.bg[2]); gl.uniform3fv(U.uBg3, s.bg[3]);
    gl.uniform2fv(U.uStops, s.stops || [0.33, 0.66]);
    gl.uniform3fv(U.uTint, s.tint || [0.74, 0.75, 0.76]);
    const cs = (s.circles || []).slice(0, MAXC);
    C.fill(0); cs.forEach((c, i) => C.set(c, i * 4));
    gl.uniform4fv(U.uC, C); gl.uniform1i(U.uN, cs.length);
    const b = s.box || [0, 0, 1, 1, 0, 0];
    gl.uniform4f(U.uBox, b[0], b[1], b[2], b[3]); gl.uniform2f(U.uBoxP, b[4], b[5]);
    const ls = (s.lamps || []).slice(0, MAXL);
    L.fill(0); LS.fill(0); ls.forEach((l, i) => { L.set([l[0], l[1], l[2], l[3]], i * 4); LS[i] = l[4] ? 1 : 0; });
    gl.uniform4fv(U.uL, L); gl.uniform1fv(U.uLS, LS); gl.uniform1i(U.uNL, ls.length);
    gl.uniform1f(U.uFlame, s.flame ?? 1);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    if (!shown) { shown = true; canvas.style.transition = "opacity 0.5s ease"; canvas.style.opacity = ""; }
    return true;
  };
  o.dispose = () => {
    settle();
    if (buf) gl.deleteBuffer(buf);
    gl.deleteProgram(pr); gl.deleteShader(vs); gl.deleteShader(fs);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  };
  return o;
}
