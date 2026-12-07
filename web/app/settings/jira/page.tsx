import { JiraOAuthAppsPanel } from "@/components/settings/JiraOAuthAppsPanel";

/** Same-origin BFF so kernector_session reaches FastAPI (#570). */
const BFF = "";

export default function JiraOAuthSettingsPage() {
  return <JiraOAuthAppsPanel apiBaseUrl={BFF} />;
}
