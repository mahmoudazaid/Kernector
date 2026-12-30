/* global frappe, $ */

frappe.ui.form.on("SN Ops Dashboard", {
  onload(frm) {
    render_banner(frm);
  },
  onload_post_render(frm) {
    render_banner(frm);
  },
  refresh(frm) {
    render_banner(frm);
  },
});

function banner_host(frm) {
  const field = frm.fields_dict.health_html;
  if (!field) return null;
  // Prefer the HTML control body; fall back to the wrapper.
  const $w = field.$wrapper;
  let host = $w.find(".control-input-wrapper, .html-image, .form-control-static").first();
  if (!host.length) host = $w;
  return host;
}

function render_banner(frm) {
  const host = banner_host(frm);
  if (!host) return;
  const mode = frm.doc.banner_mode || "ok";
  const text =
    frm.doc.banner_text ||
    {
      ok: "All configured warehouses reporting healthy stock coverage.",
      warn: "Partial warehouse coverage — review degraded hubs.",
      empty: "No warehouses configured",
      dash: "—",
      wrong: "Stock Availability Dashboard: on-hand levels updated for warehouse coverage.",
    }[mode] ||
    "";
  const cls = {
    ok: "sn-health-banner--ok",
    warn: "sn-health-banner--warn",
    empty: "sn-health-banner--empty",
    dash: "sn-health-banner--dash",
    wrong: "sn-health-banner--ok",
  }[mode];
  host.html(
    `<div class="sn-health-banner ${cls}" data-banner-mode="${frappe.utils.escape_html(
      mode
    )}">${frappe.utils.escape_html(text)}</div>`
  );
}
