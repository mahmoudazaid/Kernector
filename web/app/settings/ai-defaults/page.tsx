import { AiDefaultsPanel } from "@/components/settings/AiDefaultsPanel";

/** Same-origin BFF so kernector_session reaches FastAPI (#447). */
const BFF = "";

export default function AiDefaultsPage() {
  return <AiDefaultsPanel apiBaseUrl={BFF} />;
}
