/* global frappe, $ */

frappe.ui.form.on("SN Stock Item Ops", {
  refresh(frm) {
    render_header(frm);
    render_volume_share(frm);
    render_empty(frm);
    if (frm.doc.page_title) {
      frm.set_df_property("ops_key", "description", "");
      try {
        frappe.utils.set_title(frm.doc.page_title);
      } catch (e) {
        /* ignore */
      }
      frm.page.set_title(frm.doc.page_title);
    }
  },
});

function render_header(frm) {
  const wrap = frm.fields_dict.header_html;
  if (!wrap) return;
  const item = frm.doc.item || "";
  const health = frm.doc.stock_health || "Unknown";
  const lifecycle = frm.doc.lifecycle_status || "";
  wrap.$wrapper.html(`
    <div class="sn-item-ops-header" style="padding:8px 0 12px;">
      <div style="font-size:18px;font-weight:600;">${frappe.utils.escape_html(frm.doc.page_title || item)}</div>
      <div class="text-muted" style="margin-top:4px;">
        Item: <b>${frappe.utils.escape_html(item)}</b>
        · Lifecycle: <b>${frappe.utils.escape_html(lifecycle)}</b>
        · Stock Health: <span class="sn-stock-health">${frappe.utils.escape_html(health)}</span>
        · On hand: <b>${frm.doc.on_hand_qty ?? "—"}</b>
      </div>
    </div>
  `);
}

function render_volume_share(frm) {
  const wrap = frm.fields_dict.volume_share_html;
  if (!wrap) return;
  let data = [];
  try {
    data = JSON.parse(frm.doc.volume_share_json || "[]");
  } catch (e) {
    data = [];
  }
  if (!data.length) {
    wrap.$wrapper.html('<div class="text-muted">No volume share data</div>');
    return;
  }
  const rows = data
    .map(
      (d) =>
        `<tr><td>${frappe.utils.escape_html(d.label)}</td><td>${d.pct}%</td><td>${d.orders ?? ""}</td></tr>`
    )
    .join("");
  wrap.$wrapper.html(`
    <table class="table table-bordered" style="max-width:520px;">
      <thead><tr><th>Channel / Priority</th><th>Share</th><th>Orders</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `);
}

function render_empty(frm) {
  const wrap = frm.fields_dict.empty_state_html;
  if (!wrap) return;
  if (frm.doc.not_found) {
    wrap.$wrapper.html(`
      <div class="sn-health-banner sn-health-banner--empty">
        Stock Item not found
        <div style="margin-top:8px;">
          <a class="btn btn-sm btn-primary" href="/desk/item">Return to Item Stock</a>
        </div>
      </div>
    `);
    return;
  }
  if (frm.doc.broken_link) {
    wrap.$wrapper.html(`
      <div class="sn-health-banner sn-health-banner--warn">
        Configuration link target is broken: <code>${frappe.utils.escape_html(frm.doc.broken_link)}</code>
      </div>
    `);
    return;
  }
  if (frm.doc.show_warehouse_util === 0) {
    wrap.$wrapper.html(`
      <div class="text-muted sn-qa-outline" style="padding:8px;">Warehouse Utilization section is empty for this active stock item.</div>
    `);
    return;
  }
  wrap.$wrapper.empty();
}
