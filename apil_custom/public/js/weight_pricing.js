// APIL Weight x Rate/Kg live preview.
//
// FINAL RULE:
//   Quotation   -> Catalogue Weight for every Customer
//   Sales Order -> Catalogue Weight for every Customer
//   Sales Invoice -> customer's configured Billing Weight Basis
//
// All actual pricing mathematics remain server-side in
// apil_custom.weight_pricing.sales.


function apil_get_customer(frm) {
	if (frm.doctype === "Quotation") {
		if (frm.doc.quotation_to !== "Customer") {
			return null;
		}

		return frm.doc.party_name;
	}

	return frm.doc.customer;
}


function apil_has_weight_fields(row) {
	if (!row || !row.doctype) {
		return false;
	}

	return Boolean(
		frappe.meta.get_docfield(
			row.doctype,
			"custom_rate_per_kg",
			row.name
		)
	);
}


// Pre-fills the Category dropdown with this Item's own PC/Non-PC Category
// (the "original" discount row) as soon as an Item is picked, so the field
// never sits blank - it's always visibly set to the original by default,
// and a user who wants a different tier (e.g. "PC - Tier 2") simply changes
// it from there. Leaves an already-set value (a deliberate tier choice)
// alone.
function apil_default_discount_category(frm, cdt, cdn, callback) {
	let row = locals[cdt][cdn];

	if (
		!row
		|| !row.item_code
		|| row.custom_discount_category
	) {
		if (callback) {
			callback();
		}

		return;
	}

	if (
		!frappe.meta.get_docfield(
			cdt,
			"custom_discount_category",
			cdn
		)
	) {
		if (callback) {
			callback();
		}

		return;
	}

	frappe.db
		.get_value(
			"Item",
			row.item_code,
			"custom_pc_category"
		)
		.then(function (r) {
			let category =
				r.message
				&& r.message.custom_pc_category;

			if (category) {
				frappe.model.set_value(
					cdt,
					cdn,
					"custom_discount_category",
					category
				);
			}

			if (callback) {
				callback();
			}
		});
}


function apil_apply_weight_rate(frm, cdt, cdn) {
	let row = locals[cdt][cdn];

	if (!row) {
		return;
	}

	if (!apil_has_weight_fields(row)) {
		return;
	}

	if (!row.item_code || !row.qty) {
		return;
	}

	let customer = apil_get_customer(frm);

	if (!customer) {
		return;
	}

	frappe.call({
		method:
			"apil_custom.weight_pricing.sales.get_weight_amount_preview",

		args: {
			item_code:
				row.item_code,

			customer:
				customer,

			qty:
				row.qty,

			rate_per_kg:
				row.custom_rate_per_kg || 0,

			actual_weight:
				row.custom_actual_weight || 0,

			// Blank (auto) matches this Item's own PC/Non-PC Category.
			// Set only when the user picked a specific Discount Price row
			// of this customer's own from the Category dropdown below -
			// lets one customer have more than one PC (or Non-PC) tier.
			category:
				row.custom_discount_category || null,

			quotation_mode:
				frm.doctype === "Quotation"
					? 1
					: 0,

			sales_order_mode:
				frm.doctype === "Sales Order"
					? 1
					: 0,

			// The server re-reads the gross rate from this price list so
			// repeated previews cannot apply the discount again and again.
			selling_price_list:
				frm.doc.selling_price_list || null,

			currency:
				frm.doc.currency || null,
		},

		callback: function (r) {
			if (
				!r.message
				|| !r.message.is_weight_item
			) {
				return;
			}

			frappe.model.set_value(
				cdt,
				cdn,
				"custom_catalogue_weight",
				r.message.catalogue_weight
			);

			frappe.model.set_value(
				cdt,
				cdn,
				"custom_weight_used",
				r.message.weight_used
			);

			frappe.model.set_value(
				cdt,
				cdn,
				"custom_rate_per_kg",
				r.message.rate_per_kg
			);

			frappe.model.set_value(
				cdt,
				cdn,
				"custom_base_rate_per_kg",
				r.message.base_rate_per_kg
			);

			frappe.model.set_value(
				cdt,
				cdn,
				"custom_discount_percent_applied",
				r.message
					.discount_percent_applied
			);

			frappe.model.set_value(
				cdt,
				cdn,
				"rate",
				r.message.adjusted_rate
			);
		},
	});
}


[
	"Quotation Item",
	"Sales Order Item",
	"Sales Invoice Item",
].forEach(function (doctype) {
	frappe.ui.form.on(doctype, {
		item_code: function (
			frm,
			cdt,
			cdn
		) {
			apil_default_discount_category(
				frm,
				cdt,
				cdn,
				function () {
					apil_apply_weight_rate(
						frm,
						cdt,
						cdn
					);
				}
			);
		},

		qty: function (
			frm,
			cdt,
			cdn
		) {
			apil_apply_weight_rate(
				frm,
				cdt,
				cdn
			);
		},

		custom_rate_per_kg: function (
			frm,
			cdt,
			cdn
		) {
			apil_apply_weight_rate(
				frm,
				cdt,
				cdn
			);
		},

		custom_actual_weight: function (
			frm,
			cdt,
			cdn
		) {
			apil_apply_weight_rate(
				frm,
				cdt,
				cdn
			);
		},

		custom_discount_category: function (
			frm,
			cdt,
			cdn
		) {
			apil_apply_weight_rate(
				frm,
				cdt,
				cdn
			);
		},
	});
});


[
	"Sales Order",
	"Sales Invoice",
].forEach(function (doctype) {
	frappe.ui.form.on(doctype, {
		customer: function (frm) {
			(frm.doc.items || []).forEach(
				function (row) {
					apil_default_discount_category(
						frm,
						row.doctype,
						row.name,
						function () {
							apil_apply_weight_rate(
								frm,
								row.doctype,
								row.name
							);
						}
					);
				}
			);
		},
	});
});


frappe.ui.form.on("Quotation", {
	quotation_to: function (frm) {
		if (
			frm.doc.quotation_to !== "Customer"
		) {
			return;
		}

		(frm.doc.items || []).forEach(
			function (row) {
				apil_default_discount_category(
					frm,
					row.doctype,
					row.name,
					function () {
						apil_apply_weight_rate(
							frm,
							row.doctype,
							row.name
						);
					}
				);
			}
		);
	},

	party_name: function (frm) {
		if (
			frm.doc.quotation_to !== "Customer"
			|| !frm.doc.party_name
		) {
			return;
		}

		(frm.doc.items || []).forEach(
			function (row) {
				apil_default_discount_category(
					frm,
					row.doctype,
					row.name,
					function () {
						apil_apply_weight_rate(
							frm,
							row.doctype,
							row.name
						);
					}
				);
			}
		);
	},
});


// RAL picker: searchable Item link instead of a frozen Select list.
// New RAL items appear automatically because the lookup is live.
function apil_set_ral_query(frm) {
	// frm.set_query(fieldname, parent_table_fieldname, query) expects the
	// parent fieldname ("items"), not the child doctype. Passing the child
	// doctype makes fields_dict[cdt] undefined and breaks the whole form.
	// Crystal also lacks custom_ral, so guard both the grid and the field.
	const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
	if (!grid || !grid.get_field("custom_ral")) {
		return;
	}

	grid.get_field("custom_ral").get_query = function () {
		return {
			filters: {
				name: ["like", "RAL%"],
				disabled: 0,
			},
		};
	};
}


[
	"Quotation",
	"Sales Order",
	"Sales Invoice",
].forEach(function (doctype) {
	frappe.ui.form.on(doctype, {
		setup: function (frm) {
			apil_set_ral_query(frm);
		},
		onload: function (frm) {
			apil_set_ral_query(frm);
		},
		refresh: function (frm) {
			apil_set_ral_query(frm);
		},
	});
});
