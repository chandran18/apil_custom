// Live form calculations for Extrusion Log: per finished-goods (FG) row
// Total Input, Die Running Time, Rec%, Output/Hr, BOM/stock-availability
// lookup, plus a document-level aggregate stock indicator and quick-nav
// buttons to each row's resulting Stock Entry (the transaction form) and
// Stock Ledger (the actual qty/valuation entries that transaction posted).
//
// One document can now cover several FG rows (several Die runs/items) in
// one shift - everything that used to be a single set of document-level
// fields is now computed per row in the "Extrusion Log FG Item" child
// table. Billet Charges stays a flat, document-level table (Frappe doesn't
// support a child table nested inside another child table); each billet
// row says which FG row it fed via "FG Row #" (fg_row_idx).

frappe.ui.form.on("Extrusion Log", {
	refresh: function (frm) {
		show_stock_indicator(frm);
		set_cut_length_queries(frm);
		add_stock_entry_connection(frm);
	},
	source_warehouse: function (frm) {
		(frm.doc.fg_items || []).forEach(function (row) {
			fetch_row_availability(frm, row.doctype, row.name);
		});
	},
});

frappe.ui.form.on("Extrusion Log FG Item", {
	fg_items_add: function (frm) {
		set_cut_length_queries(frm);
	},
	sec_no: function (frm, cdt, cdn) {
		fetch_row_availability(frm, cdt, cdn);
	},
	die_in: function (frm, cdt, cdn) {
		calc_running_time(frm, cdt, cdn);
	},
	die_out: function (frm, cdt, cdn) {
		calc_running_time(frm, cdt, cdn);
	},
	output: function (frm, cdt, cdn) {
		calc_rec(frm, cdt, cdn);
	},
	view_stock_entry: function (frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.stock_entry) {
			frappe.set_route("Form", "Stock Entry", row.stock_entry);
		}
	},
	view_stock_ledger: function (frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.stock_entry) {
			frappe.set_route("query-report", "Stock Ledger", { voucher_no: row.stock_entry });
		}
	},
});

frappe.ui.form.on("Extrusion Log Billet Charge", {
	fg_row_idx: function (frm) {
		calc_total_input(frm);
	},
	billet_weight: function (frm) {
		calc_total_input(frm);
	},
	billet_charges_remove: function (frm) {
		calc_total_input(frm);
	},
});

function set_cut_length_queries(frm) {
	// Only offer UOMs actually set up as alternates on that row's item (its
	// Stock UOM, e.g. standard "6.4M Length", plus any special-order
	// lengths added to its UOM table) - stops an operator picking an
	// unrelated length that has no conversion factor on this item at all.
	const grid = frm.fields_dict.fg_items.grid;
	grid.get_field("cut_length").get_query = function (doc, cdt, cdn) {
		const row = locals[cdt][cdn];
		return {
			query: "apil_custom.extrusion_log.query_item_uoms",
			filters: { item_code: row.sec_no },
		};
	};
}

function fetch_row_availability(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row.sec_no) return;
	frappe.call({
		method: "apil_custom.extrusion_log.get_extrusion_rm_availability",
		args: { item_code: row.sec_no, warehouse: frm.doc.source_warehouse },
		callback: function (r) {
			if (r.message) {
				frappe.model.set_value(cdt, cdn, "rm_item", r.message.rm_item);
				frappe.model.set_value(cdt, cdn, "available_stock", r.message.available_qty);
				frappe.model.set_value(cdt, cdn, "bom", r.message.bom);
				show_stock_indicator(frm);
			}
		},
	});
}

function calc_total_input(frm) {
	// Recomputed for every FG row (not just one) on any Billet Charges
	// change - an operator can move a billet from one FG row to another by
	// editing FG Row #, which affects two rows' totals at once, and
	// recomputing all of them together is simpler and safer than trying to
	// track which row a billet used to belong to.
	const totals = {};
	(frm.doc.billet_charges || []).forEach(function (b) {
		if (!b.fg_row_idx) return;
		totals[b.fg_row_idx] = (totals[b.fg_row_idx] || 0) + flt(b.billet_weight);
	});
	(frm.doc.fg_items || []).forEach(function (row) {
		frappe.model.set_value(row.doctype, row.name, "total_input", totals[row.idx] || 0);
		calc_rec(frm, row.doctype, row.name);
	});
	show_stock_indicator(frm);
}

function calc_running_time(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (row.die_in && row.die_out) {
		let diff = moment.duration(row.die_out) - moment.duration(row.die_in);
		if (diff < 0) diff += 24 * 3600 * 1000;
		frappe.model.set_value(cdt, cdn, "die_running_time", diff / 1000);
		calc_output_per_hr(frm, cdt, cdn);
	}
}

function calc_rec(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (row.output && row.total_input) {
		frappe.model.set_value(cdt, cdn, "rec_percent", flt((row.output / row.total_input) * 100, 2));
	}
	calc_output_per_hr(frm, cdt, cdn);
}

function calc_output_per_hr(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (row.output && row.die_running_time) {
		let hours = row.die_running_time / 3600;
		if (hours > 0) frappe.model.set_value(cdt, cdn, "output_per_hr", flt(row.output / hours, 2));
	}
}

function add_stock_entry_connection(frm) {
	// Frappe's built-in "Connections" panel only shows reverse references -
	// doctypes that have a field pointing AT this document. That doesn't
	// apply here: it's this document's own child table (fg_items.stock_entry)
	// that points OUT to Stock Entry, so there's nothing for the automatic
	// Connections scan to find. This button is the practical substitute:
	// a document-level (not buried per-row) shortcut to a Stock Entry list
	// correctly filtered to exactly the entries this document created.
	const stock_entries = (frm.doc.fg_items || [])
		.map(function (row) { return row.stock_entry; })
		.filter(Boolean);

	if (!stock_entries.length) return;

	frm.add_custom_button(
		__("Stock Entry ({0})", [stock_entries.length]),
		function () {
			frappe.set_route("List", "Stock Entry", { name: ["in", stock_entries] });
		},
		__("View")
	);
}

function show_stock_indicator(frm) {
	// Aggregate by resolved rm_item across all FG rows, since different
	// rows can use different items/BOMs and therefore different raw
	// materials even though they share one Billet Source Warehouse -
	// previews exactly what the server's aggregate before_submit check
	// will do.
	frm.dashboard.clear_headline();
	const needed_by_item = {};
	const available_by_item = {};
	(frm.doc.fg_items || []).forEach(function (row) {
		if (!row.rm_item) return;
		needed_by_item[row.rm_item] = (needed_by_item[row.rm_item] || 0) + flt(row.total_input);
		available_by_item[row.rm_item] = flt(row.available_stock);
	});

	const items = Object.keys(needed_by_item);
	if (!items.length) return;

	const lines = items.map(function (item) {
		const needed = needed_by_item[item];
		const available = available_by_item[item] || 0;
		const short = needed > available;
		return (short ? "Insufficient " : "OK: ") + item + " - available " + available + " kg, needs " + needed + " kg" +
			(frm.doc.source_warehouse ? " in " + frm.doc.source_warehouse : "");
	});

	const any_short = items.some(function (item) {
		return needed_by_item[item] > (available_by_item[item] || 0);
	});

	frm.dashboard.set_headline_alert(lines.join("<br>"), any_short ? "red" : "green");
}
