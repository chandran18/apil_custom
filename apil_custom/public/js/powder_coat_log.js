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
		frm.ignore_doctypes_on_cancel_all = Array.from(new Set([...(frm.ignore_doctypes_on_cancel_all || []), "Stock Entry"]));
		show_stock_indicator(frm);
		set_pc_item_query(frm);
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
		set_pc_item_query(frm);
		set_cut_length_queries(frm);
	},

	entries_remove: function (frm) {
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
	// ONE ROUND = ONE RAL.
	//
	// RAL is selected only under Actual Total Consumption.
	// All current Batch rows automatically inherit that RAL.
	// Measured Kg is distributed across all current Batch rows using
	// calculated_powder_consumption as the proportional basis.
	//
	// Server save_capture_round() remains the source of truth.

	const consumptions =
		(frm.doc.actual_consumption || [])
			.filter(function (row) {
				return (
					row.item ||
					flt(row.actual_total_qty)
				);
			});

	const entries =
		frm.doc.entries || [];

	// Until exactly one RAL row exists, there is no valid round
	// distribution to preview.
	if (consumptions.length !== 1) {
		(frm.doc.actual_consumption || [])
			.forEach(function (row) {
				frappe.model.set_value(
					row.doctype,
					row.name,
					"distributed_qty",
					0
				);
			});

		return;
	}

	const consumption =
		consumptions[0];

	const round_ral =
		consumption.item;

	const measured_actual =
		flt(
			consumption.actual_total_qty
		);

	// Store the round RAL internally against each Batch so the
	// frozen snapshot and eventual Stock Entry know which Powder
	// Item was consumed. This field is hidden from the operator.
	entries.forEach(function (row) {
		if (
			round_ral &&
			row.powder_item !== round_ral
		) {
			frappe.model.set_value(
				row.doctype,
				row.name,
				"powder_item",
				round_ral
			);
		}
	});

	const basis_total =
		entries.reduce(
			function (sum, row) {
				return (
					sum +
					flt(
						row.calculated_powder_consumption
					)
				);
			},
			0
		);

	if (
		!round_ral ||
		!measured_actual ||
		!basis_total ||
		!entries.length
	) {
		frappe.model.set_value(
			consumption.doctype,
			consumption.name,
			"distributed_qty",
			0
		);

		return;
	}

	let allocated_so_far = 0;
	let distributed_total = 0;

	entries.forEach(
		function (row, index) {
			const is_last =
				index === entries.length - 1;

			let qty = 0;

			if (is_last) {
				qty = flt(
					measured_actual -
						allocated_so_far,
					4
				);
			} else {
				qty = flt(
					(
						flt(
							row.calculated_powder_consumption
						)
						/ basis_total
					)
					* measured_actual,
					4
				);

				allocated_so_far += qty;
			}

			distributed_total += qty;

			frappe.model.set_value(
				row.doctype,
				row.name,
				"actual_powder_consumption",
				qty
			);
		}
	);

	frappe.model.set_value(
		consumption.doctype,
		consumption.name,
		"distributed_qty",
		flt(
			distributed_total,
			4
		)
	);
}


function set_powder_item_query(frm) {
	// Batch RAL is intentionally hidden.
	// One RAL is selected under Actual Total Consumption and is
	// automatically assigned internally to every Batch in the round.

	const grid =
		frm.fields_dict.entries &&
		frm.fields_dict.entries.grid;

	if (!grid) {
		return;
	}

	grid.update_docfield_property(
		"powder_item",
		"hidden",
		1
	);

	grid.update_docfield_property(
		"powder_item",
		"read_only",
		1
	);

	grid.update_docfield_property(
		"powder_item",
		"reqd",
		0
	);
}


function set_consumption_item_query(frm) {
	// ONE ROUND = ONE RAL.
	// Operator chooses the RAL here and enters the measured Kg.

	frm.set_query(
		"item",
		"actual_consumption",
		function () {
			return {
				query:
					"apil_custom.powder_coat_log.query_powder_items",
			};
		}
	);

	const grid =
		frm.fields_dict.actual_consumption &&
		frm.fields_dict.actual_consumption.grid;

	if (!grid) {
		return;
	}

	grid.update_docfield_property(
		"item",
		"read_only",
		0
	);

	grid.update_docfield_property(
		"actual_total_qty",
		"read_only",
		0
	);

	grid.update_docfield_property(
		"distributed_qty",
		"read_only",
		1
	);

	const field =
		grid.get_field("item");

	if (field) {
		field.get_query =
			function () {
				return {
					query:
						"apil_custom.powder_coat_log.query_powder_items",
				};
			};
	}
}


function set_pc_item_query(frm) {
	// Powder Coat Log only coats P/C finished goods - keep M/F items out
	// of the P/C Item picker entirely.
	frm.set_query("item", "entries", function () {
		return {
			query: "apil_custom.powder_coat_log.query_pc_items",
		};
	});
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

// === JAMIC POWDER ROUND UI START ===

frappe.ui.form.on("Powder Coat Log", {
	refresh(frm) {
		frm.ignore_doctypes_on_cancel_all = Array.from(new Set([...(frm.ignore_doctypes_on_cancel_all || []), "Stock Entry"]));
		setup_powder_round_ui(frm);
		render_powder_round_totals(frm);
	},

	save_round(frm) {
		save_powder_capture_round(frm);
	},

	before_submit(frm) {
		if (!cint(frm.doc.round_workflow_enabled || 0)) {
			return;
		}

		if (!(frm.doc.round_history || []).length) {
			frappe.throw(
				__("Save at least one capture round before submitting.")
			);
		}

		if (
			(frm.doc.entries || []).length ||
			(frm.doc.actual_consumption || []).length
		) {
			frappe.throw(
				__(
					"The current round has not been frozen. Click Save This Round before submitting."
				)
			);
		}
	},
});


frappe.ui.form.on("Powder Coat Capture Round", {
	view_round(frm, cdt, cdn) {
		const row = locals[cdt][cdn];

		if (!row || !row.round_no) {
			return;
		}

		show_powder_round_details(
			frm,
			row.round_no
		);
	},
});


function setup_powder_round_ui(frm) {
	const round_no = cint(
		frm.doc.current_round || 1
	);

	frm.set_df_property(
		"section_break_entries",
		"label",
		`Batches — Round ${round_no}`
	);

	frm.set_df_property(
		"section_break_consumption",
		"label",
		`Actual Total Consumption — Round ${round_no}`
	);

	frm.set_df_property(
		"entries",
		"description",
		`Current Round ${round_no} only. Add all P/C batches captured in this round, then click Save This Round.`
	);

	frm.set_df_property(
		"actual_consumption",
		"description",
		`Current Round ${round_no} only. Enter one measured actual consumption per RAL. The existing proportional distribution formula will distribute it across this round's matching batches.`
	);

	const closed = frm.doc.docstatus !== 0;

	frm.set_df_property(
		"save_round",
		"hidden",
		closed ? 1 : 0
	);

	frm.set_df_property(
		"round_note",
		"read_only",
		closed ? 1 : 0
	);
}


function save_powder_capture_round(frm) {
	if (frm.doc.docstatus !== 0) {
		frappe.msgprint(
			__("This Powder Coat Log is already closed.")
		);

		return;
	}

	if (!(frm.doc.entries || []).length) {
		frappe.msgprint({
			title: __("No Batches"),
			message: __(
				"Add at least one batch before saving this round."
			),
			indicator: "orange",
		});

		return;
	}

	const round_no = cint(
		frm.doc.current_round || 1
	);

	frappe.confirm(
		__(
			"Save Round {0}? The batches and RAL consumption for this round will be frozen in the history and the capture area will be cleared for the next round.",
			[round_no]
		),
		function () {
			frm.save()
				.then(function () {
					return frappe.call({
						method:
							"apil_custom.powder_coat_log.save_capture_round",
						args: {
							docname: frm.doc.name,
						},
						freeze: true,
						freeze_message:
							__("Saving Round {0}...", [
								round_no,
							]),
					});
				})
				.then(function (r) {
					const data = r.message || {};

					frappe.show_alert(
						{
							message: __(
								"Round {0} saved. Round {1} is ready.",
								[
									data.saved_round,
									data.next_round,
								]
							),
							indicator: "green",
						},
						7
					);

					return frm.reload_doc();
				});
		}
	);
}


function render_powder_round_totals(frm) {
	if (!frm.fields_dict.round_totals_html) {
		return;
	}

	const wrapper =
		frm.fields_dict.round_totals_html.$wrapper;

	const rounds = (
		frm.doc.round_history || []
	).slice().sort(function (a, b) {
		return cint(a.round_no) - cint(b.round_no);
	});

	if (!rounds.length) {
		wrapper.html(`
			<div style="
				padding:12px 14px;
				margin:4px 0 12px 0;
				border:1px solid var(--border-color);
				border-radius:8px;
				background:var(--control-bg);
			">
				<div style="font-weight:600;">
					No completed capture rounds yet
				</div>
				<div class="text-muted small" style="margin-top:4px;">
					Capture the batches and RAL actual consumption below, then click
					<b>Save This Round</b>.
				</div>
			</div>
		`);

		return;
	}

	const esc = function (value) {
		return frappe.utils.escape_html(
			String(
				value === null ||
				value === undefined
					? ""
					: value
			)
		);
	};

	let total_batches = 0;
	let total_pieces = 0;
	let total_powder = 0;

	let rows = "";

	rounds.forEach(function (row) {
		total_batches += cint(
			row.batch_count
		);

		total_pieces += flt(
			row.total_pieces
		);

		total_powder += flt(
			row.total_actual_powder
		);

		rows += `
			<tr>
				<td style="font-weight:600;">
					${esc(row.round_no)}
				</td>

				<td>
					${esc(row.captured_on)}
				</td>

				<td>
					${esc(row.note || "-")}
				</td>

				<td class="text-right">
					${esc(row.batch_count)}
				</td>

				<td class="text-right">
					${format_number(
						flt(row.total_pieces)
					)}
				</td>

				<td class="text-right">
					${esc(row.ral_count || 0)}
				</td>

				<td class="text-right">
					${format_number(
						flt(row.total_actual_powder),
						null,
						4
					)}
				</td>

				<td class="text-center">
					<button
						type="button"
						class="btn btn-xs btn-default powder-round-view"
						data-round="${esc(row.round_no)}"
					>
						View
					</button>
				</td>
			</tr>
		`;
	});

	const html = `
		<div
			class="table-responsive"
			style="
				margin:4px 0 14px 0;
				border:1px solid var(--border-color);
				border-radius:8px;
				overflow:hidden;
			"
		>
			<table
				class="table table-bordered"
				style="margin:0;"
			>
				<thead>
					<tr>
						<th style="width:70px;">Round</th>
						<th style="width:170px;">Captured On</th>
						<th>Note</th>
						<th class="text-right" style="width:90px;">Batches</th>
						<th class="text-right" style="width:110px;">Pieces</th>
						<th class="text-right" style="width:70px;">RALs</th>
						<th class="text-right" style="width:150px;">Actual Powder (Kg)</th>
						<th style="width:80px;"></th>
					</tr>
				</thead>

				<tbody>
					${rows}
				</tbody>

				<tfoot>
					<tr style="font-weight:700;">
						<td colspan="3">
							Total
						</td>

						<td class="text-right">
							${total_batches}
						</td>

						<td class="text-right">
							${format_number(
								total_pieces
							)}
						</td>

						<td></td>

						<td class="text-right">
							${format_number(
								total_powder,
								null,
								4
							)}
						</td>

						<td></td>
					</tr>
				</tfoot>
			</table>
		</div>
	`;

	wrapper.html(html);

	wrapper
		.find(".powder-round-view")
		.on("click", function () {
			const round_no = cint(
				$(this).attr("data-round")
			);

			show_powder_round_details(
				frm,
				round_no
			);
		});
}


function show_powder_round_details(
	frm,
	round_no
) {
	frappe.call({
		method:
			"apil_custom.powder_coat_log.get_capture_round_details",
		args: {
			docname: frm.doc.name,
			round_no: round_no,
		},
		freeze: true,
		freeze_message:
			__("Loading Round {0}...", [
				round_no,
			]),
	}).then(function (r) {
		const data = r.message || {};
		const summary = data.summary || {};
		const batches = data.batches || [];
		const consumptions =
			data.consumptions || [];

		const esc = function (value) {
			return frappe.utils.escape_html(
				String(
					value === null ||
					value === undefined
						? ""
						: value
				)
			);
		};

		let batch_rows = "";

		batches.forEach(function (row, index) {
			batch_rows += `
				<tr>
					<td>${index + 1}</td>
					<td>${esc(row.item)}</td>
					<td>${esc(row.cut_length)}</td>
					<td class="text-right">${esc(row.pieces)}</td>
					<td>${esc(row.powder_item)}</td>
					<td class="text-right">${esc(row.calculated_powder_consumption)}</td>
					<td class="text-right"><b>${esc(row.actual_powder_consumption)}</b></td>
					<td>${esc(row.stock_entry)}</td>
				</tr>
			`;
		});

		let consumption_rows = "";

		consumptions.forEach(
			function (row) {
				consumption_rows += `
					<tr>
						<td>${esc(row.item)}</td>
						<td class="text-right"><b>${esc(row.actual_total_qty)}</b></td>
						<td class="text-right">${esc(row.distributed_qty)}</td>
					</tr>
				`;
			}
		);

		const html = `
			<div style="margin-bottom:14px;">
				<div><b>Captured On:</b> ${esc(summary.captured_on)}</div>
				<div><b>Captured By:</b> ${esc(summary.captured_by)}</div>
				<div><b>Note:</b> ${esc(summary.note || "-")}</div>
			</div>

			<h5>Batches</h5>

			<div class="table-responsive">
				<table class="table table-bordered table-sm">
					<thead>
						<tr>
							<th>No.</th>
							<th>P/C Item</th>
							<th>Length</th>
							<th>Pieces</th>
							<th>RAL</th>
							<th>Calculated Kg</th>
							<th>Distributed Actual Kg</th>
							<th>Stock Entry</th>
						</tr>
					</thead>
					<tbody>
						${batch_rows || '<tr><td colspan="8" class="text-muted">No batches.</td></tr>'}
					</tbody>
				</table>
			</div>

			<h5 style="margin-top:18px;">Measured RAL Consumption</h5>

			<div class="table-responsive">
				<table class="table table-bordered table-sm">
					<thead>
						<tr>
							<th>RAL / Powder Item</th>
							<th>Measured Actual Kg</th>
							<th>Distributed Kg</th>
						</tr>
					</thead>
					<tbody>
						${consumption_rows || '<tr><td colspan="3" class="text-muted">No separate measured RAL total was entered for this round.</td></tr>'}
					</tbody>
				</table>
			</div>
		`;

		const dialog =
			new frappe.ui.Dialog({
				title:
					__("Powder Coat Round {0}", [
						round_no,
					]),
				size: "extra-large",
				fields: [
					{
						fieldname:
							"round_detail_html",
						fieldtype: "HTML",
					},
				],
				primary_action_label:
					__("Close"),
				primary_action() {
					dialog.hide();
				},
			});

		dialog.fields_dict
			.round_detail_html
			.$wrapper
			.html(html);

		dialog.show();
	});
}

// === JAMIC POWDER ROUND UI END ===
