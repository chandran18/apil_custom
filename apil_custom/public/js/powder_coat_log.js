// Live form calculations for Powder Coat Log: per-batch powder/paint
// consumption (Catalogue Weight x Powder Consumption % x Pieces), BOM-driven
// M/F availability, a document-level aggregate stock indicator, and quick-nav
// buttons to each row's resulting Stock Entry - mirrors public/js/extrusion_log.js.
//
// One document now covers several batches (several colours/items) in one
// shift, the same shape change Extrusion Log already went through - each
// batch is a row in the "entries" child table instead of its own document.

frappe.ui.form.on("Powder Coat Log", {
	refresh: function (frm) {
		show_stock_indicator(frm);
		set_cut_length_queries(frm);
		set_powder_item_query(frm);
		set_consumption_item_query(frm);
		add_stock_entry_connection(frm);
	},
	source_warehouse: function (frm) {
		(frm.doc.entries || []).forEach(function (row) {
			fetch_row_availability(frm, row.doctype, row.name);
		});
	},
});

frappe.ui.form.on("Powder Coat Log Entry", {
	entries_add: function (frm) {
		set_cut_length_queries(frm);
	},
	item: function (frm, cdt, cdn) {
		fetch_row_availability(frm, cdt, cdn);
	},
	pieces: function (frm, cdt, cdn) {
		calc_row_powder_consumption(frm, cdt, cdn);
		calc_all_actual_consumption(frm);
	},
	powder_item: function (frm, cdt, cdn) {
		calc_row_powder_consumption(frm, cdt, cdn);
		calc_all_actual_consumption(frm);
		set_consumption_item_query(frm);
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

frappe.ui.form.on("Powder Coat Log Consumption", {
	actual_total_qty: function (frm) {
		calc_all_actual_consumption(frm);
	},
	item: function (frm) {
		calc_all_actual_consumption(frm);
	},
	actual_consumption_remove: function (frm) {
		calc_all_actual_consumption(frm);
	},
});

function calc_all_actual_consumption(frm) {
	// Client-side preview only - apil_custom.powder_coat_log.before_save is
	// the source of truth and recomputes this the same way on save. Divides
	// each colour's actual/measured total consumption across every batch
	// row using that colour, in proportion to the row's own Catalogue
	// Weight x Pieces, overriding that row's Actual Powder Consumption. A
	// colour not on this table is left untouched (each row keeps its own
	// value).
	const actual_by_item = {};
	(frm.doc.actual_consumption || []).forEach(function (c) {
		if (c.item) actual_by_item[c.item] = flt(c.actual_total_qty);
	});
	if (!Object.keys(actual_by_item).length) return;

	const basis_by_item = {};
	(frm.doc.entries || []).forEach(function (row) {
		if (row.powder_item in actual_by_item) {
			basis_by_item[row.powder_item] = (basis_by_item[row.powder_item] || 0) +
				flt(row.catalogue_weight) * flt(row.pieces);
		}
	});

	const totals = {};
	(frm.doc.entries || []).forEach(function (row) {
		if (!(row.powder_item in actual_by_item)) return;
		const total_actual = actual_by_item[row.powder_item] || 0;
		const basis_total = basis_by_item[row.powder_item] || 0;
		const row_basis = flt(row.catalogue_weight) * flt(row.pieces);
		const qty = (total_actual && basis_total)
			? flt((row_basis / basis_total) * total_actual, precision("actual_powder_consumption", row))
			: 0;
		frappe.model.set_value(row.doctype, row.name, "actual_powder_consumption", qty);
		totals[row.powder_item] = (totals[row.powder_item] || 0) + qty;
	});

	(frm.doc.actual_consumption || []).forEach(function (c) {
		if (c.item in totals) {
			frappe.model.set_value(c.doctype, c.name, "distributed_qty",
				flt(totals[c.item] || 0, precision("distributed_qty", c)));
		}
	});
}

function set_powder_item_query(frm) {
	// Only offer real powder/paint items (named "RAL ..." in this catalog) -
	// the generic 'Consumables' item group also holds unrelated furnace
	// chemicals and filters.
	frm.fields_dict.entries.grid.get_field("powder_item").get_query = function () {
		return { query: "apil_custom.powder_coat_log.query_powder_items" };
	};
}

function set_consumption_item_query(frm) {
	// Restrict the colour picker on the Actual Total Consumption table to
	// only colours already used in the Batches table below - picking any
	// other colour here is always a mistake (nothing to distribute into,
	// silently leaves the row at 0).
	const used_items = Array.from(
		new Set((frm.doc.entries || []).map(function (row) { return row.powder_item; }).filter(Boolean))
	);
	frm.fields_dict.actual_consumption.grid.get_field("item").get_query = function () {
		return { filters: { name: ["in", used_items.length ? used_items : [""]] } };
	};
}

function set_cut_length_queries(frm) {
	// Reuses the same generic UOM link-query already built for Extrusion
	// Log - it just filters UOM Conversion Detail by item_code, so it works
	// for any item, not only Extrusion Log's own sec_no field.
	const grid = frm.fields_dict.entries.grid;
	grid.get_field("cut_length").get_query = function (doc, cdt, cdn) {
		const row = locals[cdt][cdn];
		return {
			query: "apil_custom.extrusion_log.query_item_uoms",
			filters: { item_code: row.item },
		};
	};
}

function fetch_row_availability(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row.item) return;
	frappe.call({
		method: "apil_custom.powder_coat_log.get_powder_coat_rm_availability",
		args: { item_code: row.item, warehouse: frm.doc.source_warehouse },
		callback: function (r) {
			if (r.message) {
				frappe.model.set_value(cdt, cdn, "rm_item", r.message.rm_item);
				frappe.model.set_value(cdt, cdn, "available_stock", r.message.available_qty);
				frappe.model.set_value(cdt, cdn, "bom", r.message.bom);
				show_stock_indicator(frm);
			}
		},
	});
	calc_row_powder_consumption(frm, cdt, cdn);
	calc_all_actual_consumption(frm);
}

function calc_row_powder_consumption(frm, cdt, cdn) {
	// Client-side preview only - apil_custom.powder_coat_log.before_save is
	// the source of truth and recomputes this the same way on save.
	const row = locals[cdt][cdn];
	if (!row.item) return;
	frappe.db.get_value("Item", row.item, ["custom_catalogue_weight", "custom_powder_consumption_percent"]).then((r) => {
		let weight = flt(r.message.custom_catalogue_weight);
		let percent = flt(r.message.custom_powder_consumption_percent);
		let calculated = flt(weight * (percent / 100) * flt(row.pieces), precision("calculated_powder_consumption", row));
		frappe.model.set_value(cdt, cdn, "catalogue_weight", weight);
		frappe.model.set_value(cdt, cdn, "consumption_percent", percent);
		frappe.model.set_value(cdt, cdn, "calculated_powder_consumption", calculated);
		if (!row.actual_powder_consumption) {
			frappe.model.set_value(cdt, cdn, "actual_powder_consumption", calculated);
		}
	});
}

function add_stock_entry_connection(frm) {
	// Frappe's built-in "Connections" panel only shows reverse references -
	// doctypes that have a field pointing AT this document. That doesn't
	// apply here: it's this document's own child table (entries.stock_entry)
	// that points OUT to Stock Entry, so there's nothing for the automatic
	// Connections scan to find. This button is the practical substitute.
	const stock_entries = (frm.doc.entries || [])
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
	// Aggregate by resolved rm_item across all batch rows, since different
	// rows can use different items/BOMs and therefore different M/F items
	// even though they share one M/F Source Warehouse - previews exactly
	// what the server's aggregate before_submit check will do.
	frm.dashboard.clear_headline();
	const needed_by_item = {};
	const available_by_item = {};
	(frm.doc.entries || []).forEach(function (row) {
		if (!row.rm_item) return;
		needed_by_item[row.rm_item] = (needed_by_item[row.rm_item] || 0) + flt(row.pieces);
		available_by_item[row.rm_item] = flt(row.available_stock);
	});

	const items = Object.keys(needed_by_item);
	if (!items.length) return;

	const lines = items.map(function (item) {
		const needed = needed_by_item[item];
		const available = available_by_item[item] || 0;
		const short = needed > available;
		return (short ? "Insufficient " : "OK: ") + item + " - available " + available + ", needs " + needed +
			(frm.doc.source_warehouse ? " in " + frm.doc.source_warehouse : "");
	});

	const any_short = items.some(function (item) {
		return needed_by_item[item] > (available_by_item[item] || 0);
	});

	frm.dashboard.set_headline_alert(lines.join("<br>"), any_short ? "red" : "green");
}
