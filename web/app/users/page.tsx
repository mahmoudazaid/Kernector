import { redirect } from "next/navigation";

/** Legacy Users URL → /admin/users (#454). */
export default function UsersRedirectPage() {
  redirect("/admin/users");
}
