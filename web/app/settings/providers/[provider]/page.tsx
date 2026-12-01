import { redirect } from "next/navigation";

/** Legacy detail URLs redirect to the single providers settings page. */
export default function ProviderDetailsRedirectPage() {
  redirect("/settings/providers");
}
