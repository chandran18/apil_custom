"""Pick a customer's selling price list from the sales document currency.

Crystal/APIL customers can hold more than one selling price list. The standard
Customer.default_price_list is treated as the local/KES list and the custom
Customer.default_price_list_usd field holds the USD list. Sales documents then
use the list that matches their currency.

For USD documents the USD Price List is authoritative: the weight-pricing
controller in weight_pricing/sales.py deliberately does not overwrite its
rates.
"""

import frappe

USD_FIELD = "default_price_list_usd"
KES_FIELD = "default_price_list"


def _price_list_currency(price_list):
	if not price_list or not frappe.db.exists("Price List", price_list):
		return None
	return frappe.db.get_value("Price List", price_list, "currency")


def _default_selling_price_list(currency):
	if not currency:
		return None
	rows = frappe.get_all(
		"Price List",
		filters={"currency": currency, "selling": 1},
		pluck="name",
		order_by="name",
		limit=1,
	)
	return rows[0] if rows else None


def resolve_selling_price_list(customer, currency):
	"""Resolve the selling Price List for a customer and document currency."""

	if not customer or not currency:
		return None

	if not frappe.db.has_column("Customer", USD_FIELD):
		return None

	values = frappe.db.get_value(
		"Customer",
		customer,
		[KES_FIELD, USD_FIELD],
		as_dict=True,
	)
	if not values:
		return None

	if currency == "USD":
		candidates = [values.get(USD_FIELD)]
		# Older USD customers were configured with the USD list in the
		# standard default_price_list field, so honour that too.
		if _price_list_currency(values.get(KES_FIELD)) == "USD":
			candidates.append(values.get(KES_FIELD))
	elif currency == "KES":
		candidates = [values.get(KES_FIELD)]
	else:
		candidates = []

	for candidate in candidates:
		if candidate and _price_list_currency(candidate) == currency:
			return candidate

	return _default_selling_price_list(currency)


@frappe.whitelist()
def resolve_for_form(customer, currency):
	"""Used by the client script to select the list immediately."""

	return resolve_selling_price_list(customer, currency)


def get_customer_price_lists(customer):
	"""Backward-compatible KES/USD mapping for a customer."""

	if not customer:
		return {}

	if not frappe.db.has_column("Customer", USD_FIELD):
		return {}

	values = frappe.db.get_value(
		"Customer",
		customer,
		["default_currency", KES_FIELD, USD_FIELD],
		as_dict=True,
	)
	if not values:
		return {}

	return {
		"KES": values.get(KES_FIELD),
		"USD": values.get(USD_FIELD),
		"default_currency": values.default_currency,
	}


def get_customer_name(doc):
	if getattr(doc, "customer", None):
		return doc.customer

	if (
		getattr(doc, "doctype", None) == "Quotation"
		and getattr(doc, "quotation_to", None) == "Customer"
	):
		return getattr(doc, "party_name", None)

	return None


def price_list_for_currency(doc):
	return resolve_selling_price_list(
		get_customer_name(doc),
		getattr(doc, "currency", None),
	)


def _should_apply_price_list(doc):
	"""Only enforce the mapping on new docs or when customer/currency changes."""

	if doc.is_new():
		return True

	fields = [
		fieldname
		for fieldname in ("customer", "party_name", "currency")
		if doc.meta.has_field(fieldname)
	]

	# On a normal form save Frappe keeps the pre-save copy and
	# has_value_changed() is reliable. In API/console contexts that copy may be
	# absent, so fall back to the stored values instead of treating every
	# field as changed.
	if doc.get_doc_before_save():
		for fieldname in fields:
			if doc.has_value_changed(fieldname):
				return True
		return False

	previous = frappe.db.get_value(
		doc.doctype,
		doc.name,
		fields,
		as_dict=True,
	)
	if not previous:
		return True

	for fieldname in fields:
		if (doc.get(fieldname) or None) != (previous.get(fieldname) or None):
			return True

	return False


def set_selling_price_list(doc, method=None):
	"""before_validate hook for sales documents."""

	if getattr(doc, "flags", None) and doc.flags.ignore_customer_price_list:
		return

	if not doc.meta.has_field("selling_price_list"):
		return

	if not _should_apply_price_list(doc):
		return

	price_list = price_list_for_currency(doc)
	if not price_list:
		return

	if not frappe.db.exists("Price List", price_list):
		return

	if doc.selling_price_list != price_list:
		doc.selling_price_list = price_list
