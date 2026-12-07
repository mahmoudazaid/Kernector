import { WorkspacesPanel } from "@/components/workspaces/WorkspacesPanel";

/** Same-origin BFF so kernector_session reaches FastAPI (#457). */
const BFF = "";

export default function WorkspacesPage() {
  return <WorkspacesPanel apiBaseUrl={BFF} />;
}
