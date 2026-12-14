import Head from "next/head";
import type { GetStaticProps } from "next";
import Layout from "../components/Layout";
import PageHero from "../components/common/PageHero";
import Landing, { type LandingCounts } from "../components/Landing";
import { useFlag } from "../lib/flags";
import { SITE_NAME } from "../lib/site";
import { getAllDocs, loadJourneys } from "../lib/vault";

// 소개 페이지(docs/36·75, flag landing_page) — 유리 스크롤 내러티브(회색, docs/76 §12)(화면 고정 스크롤 상자).
// 정적 export라 flag off여도 파일은 존재 → off면 '준비 중' 렌더(journey/changelog 관례).
// 수치는 빌드타임 볼트 실측치만(⛔ 지어내기 금지 — §3-5).
export default function AboutPage({ counts }: { counts: LandingCounts }) {
  const on = useFlag("landing_page");
  return (
    <Layout>{/* docs/76: 소개는 화면 전체를 덮는 자체 스크롤 상자 — 셸 래퍼와 무관 */}
      <Head>
        <title>{`소개 · ${SITE_NAME}`}</title>
        <meta name="robots" content="noindex, nofollow" />
      </Head>
      {on ? (
        <Landing variant="full" counts={counts} />
      ) : (
        <PageHero title="소개" lead="이 페이지는 아직 준비 중이에요. 곧 만나요!" />
      )}
    </Layout>
  );
}

export const getStaticProps: GetStaticProps = () => {
  const docs = getAllDocs();
  const counts: LandingCounts = {
    regs: docs.filter((d) => d.section === "규정집").length,
    guides: docs.filter((d) => d.section === "가이드").length,
    terms: docs.filter((d) => d.section === "용어집").length,
    reviewed: docs.filter((d) => d.reviewed === "검수완료").length,
    journeys: loadJourneys().length,
  };
  return { props: { counts } };
};
