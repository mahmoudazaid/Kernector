/**
 * Stock Reservation Entry list: ShopNova counters + SHN-533 blank product name.
 * Native SRE statuses only (Draft / Reserved / Delivered / Cancelled / …).
 */
frappe.listview_settings["Stock Reservation Entry"] = frappe.listview_settings[
	"Stock Reservation Entry"
] || {};

(function () {
	const settings = frappe.listview_settings["Stock Reservation Entry"];
	const prevOnload = settings.onload;
	const prevFormatters = settings.formatters || {};

	settings.add_fields = [
		...(settings.add_fields || []),
		"item_code",
		"item_name",
		"delivered_qty",
		"reserved_qty",
		"warehouse",
		"status",
	];

	settings.formatters = Object.assign({}, prevFormatters, {
		item_code(value, df, doc) {
			const code = value || doc.item_code || "";
			if (code === "SKU-NOVA-BLANK") {
				// SHN-533: Product / Item name cell blank (code still present for ops)
				return `<div class="sn-item-cell sn-item-cell--blank" data-qa="shn-533">
					<div class="sn-item-code text-muted" style="font-size:11px">${frappe.utils.escape_html(code)}</div>
					<div class="sn-blank-item-name" title="Product name missing">
						<span class="sn-blank-item-name__label">Product:</span>
						<span class="sn-blank-item-name__value" aria-label="blank product name"></span>
					</div>
				</div>`;
			}
			const name = doc.item_name || "";
			if (name) {
				return `<div class="sn-item-cell">
					<div>${frappe.utils.escape_html(code)}</div>
					<div class="text-muted" style="font-size:11px">${frappe.utils.escape_html(name)}</div>
				</div>`;
			}
			return frappe.utils.escape_html(code);
		},
		delivered_qty(value, df, doc) {
			const qty = value ?? doc.delivered_qty;
			if (qty === undefined || qty === null || qty === "") return "0";
			return frappe.format(qty, { fieldtype: "Float", precision: 0 });
		},
	});

	settings.onload = function (listview) {
		if (typeof prevOnload === "function") {
			prevOnload(listview);
		}
		inject_counter_bar(listview);
		ensure_delivered_column(listview);
	};

	function ensure_delivered_column(listview) {
		// Prefer Delivered Qty in list for SHN-185 story columns
		try {
			if (!listview.columns.some((c) => c.df && c.df.fieldname === "delivered_qty")) {
				listview.columns.push({
					df: {
						fieldname: "delivered_qty",
						label: "Delivered Qty",
						fieldtype: "Float",
					},
				});
			}
		} catch (e) {
			/* listview API variance — counters still render */
		}
	}

	function inject_counter_bar(listview) {
		if (listview.$page.find(".sn-sre-counters").length) {
			return;
		}
		const $bar = $(`
			<div class="sn-sre-counters sn-reservation-counters flex align-center">
				<span class="indicator-pill blue sn-counter" data-key="total">Total: —</span>
				<span class="indicator-pill orange sn-counter" data-key="reserved">Reserved: —</span>
				<span class="indicator-pill green sn-counter" data-key="delivered">Delivered: —</span>
				<span class="text-muted" style="font-size:12px;margin-left:8px;">Columns: Status · Product · Warehouse · Reservation · Reserved Qty · Delivered Qty</span>
			</div>
		`);
		listview.$page.find(".page-form").after($bar);

		frappe.call({
			method: "shopnova.api.reservation_counters",
			callback(r) {
				const d = (r && r.message) || {};
				$bar.find('[data-key="total"]').text(`Total: ${d.total ?? 0}`);
				$bar.find('[data-key="reserved"]').text(`Reserved: ${d.reserved ?? 0}`);
				$bar.find('[data-key="delivered"]').text(`Delivered: ${d.delivered ?? 0}`);
			},
		});
	}
})();
