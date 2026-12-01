import type { ReactNode } from "react";
import { SettingsSubnav } from "@/components/settings/SettingsSubnav";

export default function SettingsLayout({ children }: { children: ReactNode }) {
  return (
    <div className="kern-settings-layout">
      <SettingsSubnav />
      {children}
    </div>
  );
}
