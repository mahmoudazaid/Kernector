import { AdminUsersPanel } from "@/components/admin/AdminUsersPanel";

/** Same-origin BFF so kernector_session reaches FastAPI (#454). */
const BFF = "";

export default function AdminUsersPage() {
  return <AdminUsersPanel apiBaseUrl={BFF} />;
}
