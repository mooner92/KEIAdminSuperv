import Head from "next/head";
import Link from "next/link";
import Layout from "../components/Layout";
import PageHero from "../components/common/PageHero";
import HorongMark from "../components/common/HorongMark";
import { useFlag } from "../lib/flags";
import { SITE_NAME } from "../lib/site";
import s from "../styles/Brand.module.css";

// 브랜드·디자인 이야기(flag brand_page) — 푸터 구석 진입. 사용자 지시(2026-07-27):
// "FAQ 같은 곳 어디 구석에 디자인 원칙·호롱 의미를 정리해 보여주는 페이지".
// ⛔ 여기는 사용자 언어다 — 파일 경로·토큰 변수명·내부 구현 용어를 쓰지 않는다.
//    개발자용 정본은 docs/design-system.md(원칙 P1~P10) · 원본 자산은 design/horong/.
// 이 페이지 자체가 원칙의 예시가 되도록: 선 대신 여백·톤, 그라데이션은 심볼에만(v4 — docs/76 §11·§12 회색).

/** 심볼이 겹쳐 담은 세 가지 */
const MEANINGS = [
  { emoji: "💧", title: "물방울", body: "행정 문서라는 큰 흐름에서 지금 내게 필요한 한 방울만 떠서 건넵니다. 전문을 다 읽지 않아도 되도록." },
  { emoji: "🌿", title: "잎", body: "처음 온 사람도 자라납니다. 신입·전입자가 스스로 답을 찾아가는 과정을 곁에서 돕는다는 뜻이에요." },
  { emoji: "🔥", title: "호롱불", body: "밝히되 눈부시지 않게. 답을 대신 정해주지 않고, 근거가 있는 곳까지만 비춥니다." },
];

/** 팔레트 — 값은 화면에 실제로 쓰이는 색 */
const PALETTE = [
  { name: "먹", hex: "#17181a", note: "본문 글자 · 지금 있는 곳 · 주 행동 버튼(라이트)" },
  { name: "흑연", hex: "#1c1d1f", note: "어두운 화면의 본문 면(다크 기본)" },
  { name: "회색", hex: "#6d7074", note: "보조 글자 · 가는 선" },
  { name: "안개", hex: "#ececed", note: "페이지 바탕 — 순백보다 눈이 편해요" },
  { name: "잎", hex: "#3b7560", note: "확인된 것 · 검수완료" },
  { name: "황토", hex: "#9a6a22", note: "확인이 필요한 것 · 미검수" },
];

const SECTIONS = [
  { name: "규정", hex: "#5a7894" }, { name: "가이드", hex: "#5a8271" },
  { name: "용어집", hex: "#9c7d45" }, { name: "사내 시스템", hex: "#7a72a0" },
  { name: "대외업무", hex: "#9e6d86" }, { name: "상위 법령", hex: "#737b82" },
];

/** 모양 — 화면 어디서나 같은 뜻으로 쓰는 세 가지 알약 */
const PILLS = [
  { kind: "ink", label: "지금 있는 곳", note: "왼쪽 메뉴·탭에서 지금 보고 있는 화면 — 한 단 짙은 회색" },
  { kind: "line", label: "눌러 볼 수 있는 것", note: "칩·버튼·필터 — 가는 테두리만" },
  { kind: "cta", label: "보내기", note: "그 화면의 주 행동 하나 — 가장 진한 알약" },
] as const;

/** 사용자가 화면에서 체감하는 형태로 옮긴 원칙 */
const PRINCIPLES = [
  { n: "01", title: "선 대신 여백으로 나눕니다",
    body: "칸을 진한 테두리로 가르지 않아요. 여백과 아주 옅은 톤 차이로 구역을 나눠서, 화면이 빽빽해 보이지 않게 합니다." },
  { n: "02", title: "색은 아껴 씁니다",
    body: "화면은 흰색·회색·검은색의 높낮이로만 짓고, 색은 검수 상태나 문서 분류를 알릴 때만 낮은 채도로 씁니다. 따뜻한 색은 호롱 불꽃 하나, 여러 색이 섞인 그라데이션은 로고에만 남겼어요." },
  { n: "03", title: "색만으로 알리지 않습니다",
    body: "검수완료·미검수 같은 상태는 색과 함께 항상 글자를 같이 보여줍니다. 색을 구분하기 어려운 분도 같은 정보를 얻어야 하니까요." },
  { n: "04", title: "읽기 쉬움이 먼저입니다",
    body: "표에 빽빽하게 밀어넣기보다 한 줄에 하나씩. 규정·지침처럼 긴 글을 읽는 화면이라 글자 크기와 줄 간격을 넉넉히 잡았습니다." },
  { n: "05", title: "어두운 화면도 같이 만듭니다",
    body: "밝은 화면에서 만든 색을 그대로 뒤집지 않고, 어두운 화면용 색을 따로 골랐습니다. 기본값은 컴퓨터 설정을 따라가요." },
  { n: "06", title: "밖으로 나가지 않습니다",
    body: "글꼴·아이콘까지 전부 원내 서버에 두고 씁니다. 외부 서비스를 부르지 않으니 문서 내용이 밖으로 새어 나갈 길이 없습니다." },
];

export default function BrandPage() {
  const on = useFlag("brand_page");
  return (
    <Layout>
      <Head>
        <title>{`브랜드 이야기 · ${SITE_NAME}`}</title>
        <meta name="robots" content="noindex, nofollow" />
      </Head>
      {!on ? (
        <PageHero title="브랜드 이야기" lead="이 페이지는 아직 준비 중이에요. 곧 만나요!" />
      ) : (
        <div className={s.wrap}>
          {/* 히어로 — 크고 가는 제목(소개 페이지와 같은 문법). 그라데이션은 심볼에만(원칙 02) */}
          <section className={s.hero}>
            <HorongMark size={64} />
            <p className={s.eyebrow}>브랜드 이야기</p>
            <h1 className={s.heroTitle}>
              어두운 행정 문서를<br /><span className={s.accent}>호롱불</span>처럼
            </h1>
            <p className={s.heroLead}>
              호롱은 등잔에 불을 밝히던 옛 등불입니다. 방 전체를 환하게 비추진 못해도,
              지금 손에 든 것을 읽기에는 충분하죠. 이 서비스가 하려는 일도 같습니다 —
              문서 전체를 외우게 하는 대신, 지금 하려는 업무에 필요한 부분만 비춥니다.
            </p>
          </section>

          <section className={s.block}>
            <h2 className={s.h2}>심볼에 담은 세 가지</h2>
            <p className={s.sub}>하나의 실루엣이 물방울이면서 잎이고 불꽃입니다.</p>
            <div className={s.cards}>
              {MEANINGS.map((m) => (
                <div key={m.title} className={s.card}>
                  <span className={s.cardIcon} aria-hidden>{m.emoji}</span>
                  <b className={s.cardTitle}>{m.title}</b>
                  <p className={s.cardBody}>{m.body}</p>
                </div>
              ))}
            </div>
          </section>

          <section className={s.block}>
            <h2 className={s.h2}>색</h2>
            <p className={s.sub}>흰색·회색·검은색이 주인공이고, 높낮이(밝기 단계)로 면을 나눕니다. 눈이 오래 머물러도 편하도록 바탕은 순백 대신 옅은 회색이에요.</p>
            <ul className={s.swatches}>
              {PALETTE.map((c) => (
                <li key={c.hex} className={s.swatch}>
                  <span className={s.chip} style={{ background: c.hex }} aria-hidden />
                  <b>{c.name}</b>
                  <code className={s.hex}>{c.hex}</code>
                  <span className={s.note}>{c.note}</span>
                </li>
              ))}
            </ul>
            <p className={s.sub} style={{ marginTop: 18 }}>
              문서의 성격은 여섯 가지 색으로 구분합니다. 색 옆에는 늘 이름을 함께 적어요(원칙 03).
            </p>
            <ul className={s.tags}>
              {SECTIONS.map((c) => (
                <li key={c.name} className={s.tag}>
                  <span className={s.dot} style={{ background: c.hex }} aria-hidden />{c.name}
                </li>
              ))}
            </ul>
          </section>

          <section className={s.block}>
            <h2 className={s.h2}>모양과 글자</h2>
            <p className={s.sub}>화면 제목은 크고 가늘게, 읽는 글은 넉넉하게. 누를 수 있는 것은 모두 둥근 알약입니다.</p>
            <div className={s.typeCard}>
              <span className={s.typeDisplay}>문서가 답합니다</span>
              <span className={s.typeMeta}>화면 제목 · 페이퍼로지 가는 굵기</span>
              <p className={s.typeBody}>
                본문은 같은 글꼴의 보통 굵기로, 줄 간격을 넓게 잡아 규정처럼 긴 글도 편하게 읽히도록 했습니다.
              </p>
              <span className={s.typeMeta}>본문 · 페이퍼로지 보통 굵기</span>
            </div>
            <ul className={s.pills}>
              {PILLS.map((p) => (
                <li key={p.kind} className={s.pillRow}>
                  <span className={`${s.pill} ${s[`pill_${p.kind}`]}`}>{p.label}</span>
                  <span className={s.note}>{p.note}</span>
                </li>
              ))}
            </ul>
          </section>

          <section className={s.block}>
            <h2 className={s.h2}>화면을 만들 때 지키는 것</h2>
            <p className={s.sub}>새 화면을 붙일 때마다 아래 여섯 가지에 비춰 봅니다.</p>
            <ol className={s.principles}>
              {PRINCIPLES.map((p) => (
                <li key={p.n} className={s.principle}>
                  <span className={s.pnum}>{p.n}</span>
                  <div>
                    <b className={s.ptitle}>{p.title}</b>
                    <p className={s.pbody}>{p.body}</p>
                  </div>
                </li>
              ))}
            </ol>
          </section>

          <section className={s.outro}>
            <p>
              이름과 색은 바뀔 수 있지만, <b>근거 없이는 답하지 않는다</b>는 원칙은 바뀌지 않습니다.
              답변 아래 출처가 늘 붙어 있는 이유예요.
            </p>
            <p className={s.links}>
              <Link href="/help/">사용법이 궁금하다면 → 도움말</Link>
              <Link href="/about/">서비스가 궁금하다면 → 소개</Link>
            </p>
          </section>
        </div>
      )}
    </Layout>
  );
}
