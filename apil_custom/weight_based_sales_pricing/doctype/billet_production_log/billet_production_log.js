const BILLET_METHOD =
	"apil_custom.weight_based_sales_pricing.doctype.billet_production_log.billet_production_log.";


frappe.ui.form.on("Billet Production Log", {

	onload(frm) {
		ensure_defaults(frm);
	},

	onload_post_render(frm) {
		ensure_defaults(frm);
	},

	refresh(frm) {

		/*
		 * A new Billet Production Log must always open with the
		 * standard Furnace / Consumable / By-product / Finished
		 * Output rows already loaded.
		 *
		 * onload alone is not sufficient because Desk may reuse
		 * form state during navigation. refresh gives us a safe
		 * second opportunity to populate an empty new document.
		 */
		ensure_defaults(frm);

		calculate_interface(frm);

		if (
			frm.doc.stock_entry
		) {
			frm.add_custom_button(
				__("View Stock Entry"),
				function () {
					frappe.set_route(
						"Form",
						"Stock Entry",
						frm.doc.stock_entry
					);
				},
				__("View")
			);
		}
	},

	view_stock_entry(frm) {

		if (frm.doc.stock_entry) {
			frappe.set_route(
				"Form",
				"Stock Entry",
				frm.doc.stock_entry
			);
		}
	},

	view_stock_ledger(frm) {

		if (frm.doc.stock_entry) {
			frappe.set_route(
				"query-report",
				"Stock Ledger",
				{
					voucher_no:
						frm.doc.stock_entry,
				}
			);
		}
	},
});


frappe.ui.form.on(
	"Billet Production Material",
	{

		actual_qty(frm) {
			calculate_interface(
				frm
			);
		},

		qty_in_pcs(frm) {
			calculate_interface(
				frm
			);
		},

		item_code(
			frm,
			cdt,
			cdn
		) {

			const row =
				locals[cdt][cdn];

			if (!row.item_code) {
				return;
			}

			frappe.call({

				method:
					BILLET_METHOD +
					"get_material_row_defaults",

				args: {
					item_code:
						row.item_code,

					company:
						frm.doc.company,

					furnace_warehouse:
						frm.doc
							.furnace_warehouse,

					consumables_warehouse:
						frm.doc
							.consumables_warehouse,

					billet_target_warehouse:
						frm.doc
							.billet_target_warehouse,

					byproduct_warehouse:
						frm.doc
							.byproduct_warehouse,

					bom:
						frm.doc.bom,
				},

				callback(r) {

					const data =
						r.message || {};

					Object.keys(
						data
					).forEach(
						function (
							fieldname
						) {
							frappe.model.set_value(
								cdt,
								cdn,
								fieldname,
								data[
									fieldname
								]
							);
						}
					);

					calculate_interface(
						frm
					);
				},
			});
		},
	}
);


function ensure_defaults(frm) {

	if (!frm.is_new()) {
		return;
	}

	/*
	 * Frappe may create one blank child-table row automatically
	 * on a new form. That row must NOT count as populated data.
	 *
	 * Only stop the auto-loader when at least one real Item Code
	 * already exists in the Materials table.
	 */
	const has_real_material =
		(frm.doc.materials || []).some(
			function (row) {
				return Boolean(
					row &&
					row.item_code
				);
			}
		);

	if (has_real_material) {
		return;
	}

	if (frm.__billet_defaults_loading) {
		return;
	}

	load_defaults(frm);
}


function load_defaults(frm) {

	if (frm.__billet_defaults_loading) {
		return;
	}

	frm.__billet_defaults_loading = true;

	frappe.call({

		method:
			BILLET_METHOD +
			"get_billet_form_defaults",

		args: {
			billet_item:
				frm.doc.billet_item ||
				null,

			company:
				frm.doc.company ||
				null,
		},

		callback(r) {

			frm.__billet_defaults_loading = false;

			const data =
				r.message;

			if (!data) {
				frappe.msgprint(
					__("Unable to load Billet Production defaults.")
				);
				return;
			}

			[
				"company",
				"billet_item",
				"bom",
				"furnace_warehouse",
				"consumables_warehouse",
				"billet_target_warehouse",
				"byproduct_warehouse",
			].forEach(
				function (
					fieldname
				) {
					if (
						data[
							fieldname
						]
					) {
						frm.set_value(
							fieldname,
							data[
								fieldname
							]
						);
					}
				}
			);

			frm.clear_table(
				"materials"
			);

			(
				data.materials ||
				[]
			).forEach(
				function (
					material
				) {

					const row =
						frm.add_child(
							"materials"
						);

					Object.keys(
						material
					).forEach(
						function (
							fieldname
						) {
							row[
								fieldname
							] =
								material[
									fieldname
								];
						}
					);
				}
			);

			frm.refresh_field(
				"materials"
			);

			calculate_interface(
				frm
			);

			frm.__billet_defaults_loaded = true;
		},

		error() {
			frm.__billet_defaults_loading = false;
		},
	});
}


function calculate_interface(frm) {

	let metal_input = 0;
	let byproduct_qty = 0;

	let outgoing_value = 0;
	let byproduct_value = 0;

	let billet_row = null;

	(
		frm.doc.materials ||
		[]
	).forEach(
		function (row) {

			const qty =
				flt(
					row.actual_qty
				);

			const rate =
				flt(
					row.basic_rate
				);

			if (
				row.movement_type ===
				"Consume"
			) {

				outgoing_value +=
					qty * rate;

				if (
					row
						.include_in_metal_balance
				) {
					metal_input +=
						qty;
				}
			}

			else if (
				row.movement_type ===
				"By-product"
			) {

				byproduct_qty +=
					qty;

				byproduct_value +=
					qty * rate;
			}

			else if (
				row.movement_type ===
				"Finished Output"
			) {
				billet_row = row;
			}
		}
	);

	const billet_output =
		billet_row
			? flt(
				billet_row.actual_qty
			)
			: 0;

	const billet_pcs =
		billet_row
			? flt(
				billet_row.qty_in_pcs
			)
			: 0;

	const accounted_output =
		billet_output +
		byproduct_qty;

	const process_loss_qty =
		metal_input -
		accounted_output;

	const process_loss_percentage =
		billet_output > 0
			? (
				process_loss_qty /
				billet_output
			) * 100
			: 0;

	const recovery =
		metal_input > 0
			? (
				billet_output /
				metal_input
			) * 100
			: 0;

	const billet_value =
		Math.max(
			outgoing_value -
				byproduct_value,
			0
		);

	const billet_rate =
		billet_output > 0
			? billet_value /
				billet_output
			: 0;

	if (billet_row) {

		billet_row.basic_rate =
			flt(
				billet_rate,
				9
			);

		frm.refresh_field(
			"materials"
		);
	}

	const incoming_value =
		byproduct_value +
		billet_value;

	frm.set_value(
		"billet_output_kg",
		flt(
			billet_output,
			4
		)
	);

	frm.set_value(
		"billet_pcs",
		billet_pcs
	);

	frm.set_value(
		"metal_input_kg",
		flt(
			metal_input,
			4
		)
	);

	frm.set_value(
		"total_accounted_output_kg",
		flt(
			accounted_output,
			4
		)
	);

	frm.set_value(
		"burning_loss_kg",
		flt(
			process_loss_qty,
			6
		)
	);

	frm.set_value(
		"process_loss_percentage",
		flt(
			process_loss_percentage,
			6
		)
	);

	frm.set_value(
		"recovery_percent",
		flt(
			recovery,
			2
		)
	);

	frm.set_value(
		"total_outgoing_value",
		flt(
			outgoing_value,
			4
		)
	);

	frm.set_value(
		"total_incoming_value",
		flt(
			incoming_value,
			4
		)
	);

	frm.set_value(
		"value_difference",
		flt(
			incoming_value -
				outgoing_value,
			4
		)
	);
}
