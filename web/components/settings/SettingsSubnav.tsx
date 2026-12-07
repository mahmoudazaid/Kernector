"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSyncExternalStore } from "react";
import {
  getAuthSession,
  subscribeAuthSession,
} from "@/lib/auth/session-store";
import { canManageSystemSettings } from "@/lib/auth/types";

type SettingsNavItem = {
  href: string;
  label: string;
  adminOnly?: boolean;
};

const ITEMS: readonly SettingsNavItem[] = [
  { href: "/settings/providers", label: "AI Providers", adminOnly: true },
  { href: "/settings/ai-defaults", label: "AI Defaults", adminOnly: true },
  { href: "/settings/jira", label: "Jira", adminOnly: true },
  { href: "/settings", label: "Generation parameters" },
] as const;

function isItemActive(pathname: string, href: string): boolean {
  if (href === "/settings") {
    return pathname === "/settings";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function SettingsSubnav() {
  const pathname = usePathname();
  const auth = useSyncExternalStore(
    subscribeAuthSession,
    getAuthSession,
    getAuthSession,
  );
  const showAdmin = canManageSystemSettings(auth.user);

  const visible = ITEMS.filter((item) => !item.adminOnly || showAdmin);

  return (
    <nav className="kern-settings-subnav" aria-label="Settings sections">
      {visible.map((item) => {
        const active = isItemActive(pathname, item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            className={`kern-settings-subnav-link${active ? " is-active" : ""}`}
            aria-current={active ? "page" : undefined}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}
