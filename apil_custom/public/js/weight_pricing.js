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


// Populates the Category dropdown on every item row with this customer's
// own Discount Price rows (e.g. "PC", "PC - Bulk", "PC - VIP", "Non-PC"),
// so more than one discount tier per Category can be picked manually.
// A blank selection keeps the old auto-match-by-Item-Category behaviour.
function apil_refresh_discount_category_options(frm, retried) {
	let customer = apil_get_customer(frm);
	let grid = frm.fields_dict.items && frm.fields_dict.items.grid;

	if (!grid) {
		return;
	}

	let field = grid.get_field("custom_discount_category");

	if (!field || !field.df) {
		// The grid can still be mid-render when this first runs (e.g.
		// right after onload on a document that already has item rows).
		// One short retry covers that without looping forever.
		if (!retried) {
			setTimeout(function () {
				apil_refresh_discount_category_options(frm, true);
			}, 400);
		}

		return;
	}

	if (!customer) {
		field.df.options = "";
		grid.refresh();
		return;
	}

	frappe.call({
		method:
			"apil_custom.weight_pricing.sales.get_customer_discount_rows",

		args: {
			customer: customer,
		},

		callback: function (r) {
			// Re-fetch fresh references instead of trusting the ones
			// captured above - the user may have switched forms, or the
			// grid may have been torn down/rebuilt, while this request
			// was still in flight.
			let current_grid =
				frm.fields_dict.items
				&& frm.fields_dict.items.grid;

			if (!current_grid) {
				return;
			}

			let current_field = current_grid.get_field(
				"custom_discount_category"
			);

			if (!current_field || !current_field.df) {
				return;
			}

			let categories = (r.message || []).map(
				function (row) {
					return row.category;
				}
			);

			current_field.df.options =
				[""].concat(categories).join("\n");

			current_grid.refresh();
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
			apil_apply_weight_rate(
				frm,
				cdt,
				cdn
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
			apil_refresh_discount_category_options(frm);

			(frm.doc.items || []).forEach(
				function (row) {
					apil_apply_weight_rate(
						frm,
						row.doctype,
						row.name
					);
				}
			);
		},
	});
});


frappe.ui.form.on("Quotation", {
	quotation_to: function (frm) {
		apil_refresh_discount_category_options(frm);

		if (
			frm.doc.quotation_to !== "Customer"
		) {
			return;
		}

		(frm.doc.items || []).forEach(
			function (row) {
				apil_apply_weight_rate(
					frm,
					row.doctype,
					row.name
				);
			}
		);
	},

	party_name: function (frm) {
		apil_refresh_discount_category_options(frm);

		if (
			frm.doc.quotation_to !== "Customer"
			|| !frm.doc.party_name
		) {
			return;
		}

		(frm.doc.items || []).forEach(
			function (row) {
				apil_apply_weight_rate(
					frm,
					row.doctype,
					row.name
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
			apil_refresh_discount_category_options(frm);
		},
		// onload/refresh can fire before the items grid has actually
		// finished rendering its columns, so grid.get_field() comes back
		// empty and the Category dropdown is left with no real options.
		// onload_post_render fires once the form (grid included) is fully
		// in the DOM, which is what this needs.
		onload_post_render: function (frm) {
			apil_refresh_discount_category_options(frm);
		},
		refresh: function (frm) {
			apil_set_ral_query(frm);
			apil_refresh_discount_category_options(frm);
		},
	});
});
