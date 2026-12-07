export type NavItem = {
  label: string;
  href: string;
  /** When set, SidebarNav shows the item only if the session has this permission. */
  requiresPermission?: string;
  /** When true, SidebarNav shows the item only for a signed-in session (#457). */
  requiresSignedIn?: boolean;
};

export const PRODUCT_LABEL = "Multi-source knowledge hub";

/** Static destinations (auth entry is rendered separately when signed out). */
export const NAV_ENTRIES: readonly NavItem[] = [
  { label: "Dashboard", href: "/" },
  { label: "Workspaces", href: "/workspaces", requiresSignedIn: true },
  { label: "Knowledge Hub", href: "/documents" },
  { label: "Chat", href: "/chat" },
  { label: "Settings", href: "/settings" },
  { label: "MCP Access", href: "/settings/mcp" },
  {
    label: "Users",
    href: "/admin/users",
    requiresPermission: "system.users.manage",
  },
] as const;

/** Flat list of leaf destinations (for active-path matching and placeholders). */
export const NAV_ITEMS: readonly NavItem[] = NAV_ENTRIES;

function pathMatchesHref(pathname: string, href: string): boolean {
  if (href === "/") {
    return pathname === "/";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

/**
 * True when ``href`` is the most specific nav match for ``pathname``.
 * Avoids parent routes (e.g. ``/settings``) staying active on children
 * (e.g. ``/settings/mcp``).
 */
export function isActivePath(pathname: string, href: string): boolean {
  if (!pathMatchesHref(pathname, href)) {
    return false;
  }
  const moreSpecific = NAV_ITEMS.some(
    (item) =>
      item.href !== href &&
      item.href.length > href.length &&
      pathMatchesHref(pathname, item.href),
  );
  return !moreSpecific;
}

export function navItemForPath(pathname: string): NavItem {
  let best: NavItem | undefined;
  for (const item of NAV_ITEMS) {
    if (!pathMatchesHref(pathname, item.href)) {
      continue;
    }
    if (!best || item.href.length > best.href.length) {
      best = item;
    }
  }
  return best ?? NAV_ITEMS[0];
}
