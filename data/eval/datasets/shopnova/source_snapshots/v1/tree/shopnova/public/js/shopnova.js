/* global frappe, $ */

// SRE list counters live in public/js/sre_list.js (doctype_list_js).

// SHN-662: Item form banner for lifecycle_status=CANCELLING.
frappe.ui.form.on("Item", {
  refresh(frm) {
    const lifecycle = frm.doc.custom_lifecycle_status || frm.doc.lifecycle_status;
    const bannerMode = frm.doc.custom_banner_mode || "defect";
    frm.dashboard.clear_headline();
    if (lifecycle !== "CANCELLING") return;
    let msg;
    let indicator = "orange";
    if (bannerMode === "correct") {
      msg = __(
        "Cancellation is in progress and awaiting Background Job Queue response."
      );
    } else {
      // Defective actual result for SHN-662 screenshot.
      msg = __(
        "Stock Availability Dashboard: on-hand levels updated for warehouse coverage."
      );
      indicator = "blue";
    }
    frm.dashboard.set_headline_alert(msg, indicator);
  },
});

// SHN-1012: Fulfillment Lines tab header summary (omit when hide flag set).
frappe.ui.form.on("SN Order Fulfillment", {
  refresh(frm) {
    const $wrap = $(frm.fields_dict.fulfillment_lines.wrapper);
    $wrap.find(".sn-fulfillment-summary").remove();
    $wrap.attr("id", "fulfillment-lines-panel");
    if (frm.doc.hide_header_summary) return;
    const rows = frm.doc.fulfillment_lines || [];
    const total = rows.length;
    const done = rows.filter((r) => r.line_status === "Fulfilled").length;
    const unknown = rows.some((r) => r.line_status === "Unknown");
    let summary;
    if (unknown) summary = `— / ${total} lines fulfilled`;
    else if (done === 0 && total > 0) summary = `0 of ${total} lines fulfilled`;
    else summary = `${done} of ${total} lines fulfilled`;
    $wrap.prepend(
      `<div class="sn-fulfillment-summary" style="margin:8px 0;font-weight:600;">${summary}</div>`
    );
  },
});
