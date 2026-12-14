import Link from "next/link";
import { useRouter } from "next/router";
import type { ComponentType } from "react";
import { IconChat, IconGrid, IconSearch } from "../common/icons";
import m from "./MobileTabBar.module.css";

// 모바일 하단 탭바(docs/54 v2) — ≤640px 전용 내비(상단 GNB 대체). flag mobile_shell.
// 설계: 유저 사용의 ~90%가 채팅 → 첫 탭. 부가기능은 전부 ☰ 더보기(/now)로 몰아 화면을 비운다.
// Expo 대비: 탭을 데이터(MOBILE_TABS)로 분리 — 추후 React Navigation 탭으로 1:1 매핑 가능.
export type MobileTab = {
  key: string;
  icon: string;
  label: string;
  href: string;
  /** 이 프리픽스 중 하나로 시작하면 활성(더보기는 부가 화면 전체를 커버) */
  match: string[];
};

export const MOBILE_TABS: MobileTab[] = [
  { key: "chat", icon: "💬", label: "질문", href: "/", match: ["/"] },
  { key: "browse", icon: "📚", label: "문서", href: "/browse/", match: ["/browse", "/d/"] },
  {
    key: "more", icon: "☰", label: "더보기", href: "/now/",
    match: ["/now", "/graph", "/calendar", "/forms", "/approval", "/journey", "/travel", "/gian",
      "/changelog", "/feedback", "/help", "/about", "/admin"],
  },
];

/** v4: 화면엔 선 아이콘(데스크톱 사이드바와 같은 세트). 데이터의 이모지는 Expo 매핑·폴백용으로 남긴다 */
const TAB_ICON: Record<string, ComponentType<{ size?: number }>> = { chat: IconChat, browse: IconSearch, more: IconGrid };

function isActive(t: MobileTab, pathname: string): boolean {
  if (t.href === "/") return pathname === "/";
  return t.match.some((p) => pathname.startsWith(p));
}

export default function MobileTabBar() {
  const { pathname } = useRouter();
  return (
    <nav className={m.bar} aria-label="모바일 메뉴">
      <div className={m.pill}>
        {MOBILE_TABS.map((t) => {
          const on = isActive(t, pathname);
          const Icon = TAB_ICON[t.key];
          return (
            <Link key={t.key} href={t.href} className={`${m.tab} ${on ? m.on : ""}`}
              aria-current={on ? "page" : undefined}>
              <span className={m.icon} aria-hidden>{Icon ? <Icon size={20} /> : t.icon}</span>
              <span className={m.label}>{t.label}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
