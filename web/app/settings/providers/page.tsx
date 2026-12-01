import { AiProvidersPanel } from "@/components/settings/AiProvidersPanel";

/** Same-origin BFF so kernector_session reaches FastAPI (#447). */
const BFF = "";

export default function AiProvidersPage() {
  return <AiProvidersPanel apiBaseUrl={BFF} />;
}
