// Customer-specific selling price list by transaction currency.
// Standard Customer.default_price_list is the local/KES list;
// Customer.default_price_list_usd is the USD list. The server resolves the
// list (including fallbacks for older USD customers), so both the form and
// the save-time validation agree.

frappe.provide("apil_customer_price_list");

apil_customer_price_list.get_customer = function (frm) {
	if (frm.doc.customer) {
		return frm.doc.customer;
	}
	if (frm.doctype === "Quotation" && frm.doc.quotation_to === "Customer") {
		return frm.doc.party_name;
	}
	return null;
};

apil_customer_price_list.has_config = function () {
	return frappe.meta.has_field("Customer", "default_price_list_usd");
};

apil_customer_price_list.apply_for_currency = function (frm) {
	const customer = apil_customer_price_list.get_customer(frm);
	if (!customer || !frm.doc.currency || !apil_customer_price_list.has_config()) {
		return;
	}

	frappe.call({
		method: "apil_custom.customer_price_list.resolve_for_form",
		args: {
			customer: customer,
			currency: frm.doc.currency,
		},
		callback: function (r) {
			const price_list = r.message;
			if (price_list && frm.doc.selling_price_list !== price_list) {
				frm.set_value("selling_price_list", price_list);
			}
		},
	});
};

apil_customer_price_list.fetch_and_apply = function (frm, set_currency) {
	const customer = apil_customer_price_list.get_customer(frm);
	if (!customer || !apil_customer_price_list.has_config()) {
		return;
	}

	frappe.db.get_value(
		"Customer",
		customer,
		["default_currency"],
		function (r) {
			if (!r.message) {
				return;
			}

			const apply = function () {
				apil_customer_price_list.apply_for_currency(frm);
			};

			if (
				set_currency &&
				r.message.default_currency &&
				frm.doc.currency !== r.message.default_currency
			) {
				frm.set_value("currency", r.message.default_currency).then(apply);
			} else {
				apply();
			}
		}
	);
};

["Quotation", "Sales Order", "Sales Invoice"].forEach(function (doctype) {
	frappe.ui.form.on(doctype, {
		onload: function (frm) {
			if (apil_customer_price_list.get_customer(frm)) {
				apil_customer_price_list.fetch_and_apply(frm, false);
			}
		},
		customer: function (frm) {
			apil_customer_price_list.fetch_and_apply(frm, true);
		},
		party_name: function (frm) {
			apil_customer_price_list.fetch_and_apply(frm, true);
		},
		quotation_to: function (frm) {
			apil_customer_price_list.fetch_and_apply(frm, true);
		},
		currency: function (frm) {
			apil_customer_price_list.apply_for_currency(frm);
		},
	});
});
