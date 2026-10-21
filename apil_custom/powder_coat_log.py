import frappe
from frappe.utils import flt


def _resolve_rm_item(base_rm_item, cut_length):
	"""A non-standard cut length isn't just a quantity conversion on the
	standard M/F item - this factory tracks it as a genuinely separate
	stock item (e.g. "AP 1707 M/F" at the standard 6.4M length vs.
	"AP 1707 M/F 5.5M" as its own distinct Item with its own Bin balance).
	If cut_length matches the base item's own stock_uom, no variant is
	needed. Otherwise, look for "<base_rm_item> <length>" (the exact naming
	convention already used for every such item in this system, e.g.
	"AP 9152 M/F 5.8M") and use it instead - falling back to the base item
	only if no such variant exists, so an unmapped length degrades to the
	old (imperfect but non-fatal) behaviour rather than throwing.
	"""
	if not base_rm_item or not cut_length:
		return base_rm_item
	stock_uom = frappe.db.get_value("Item", base_rm_item, "stock_uom")
	if cut_length == stock_uom:
		return base_rm_item
	suffix = cut_length.replace(" Length", "").strip()
	candidate = f"{base_rm_item} {suffix}"
	if frappe.db.exists("Item", candidate):
		return candidate
	return base_rm_item


def before_save(doc, method=None):
	"""Per batch row: resolve this row's Powder Coat BOM, then derive the
	reference powder figures from it plus the item's own Catalogue Weight /
	Powder Consumption % (see Item.custom_powder_consumption_percent).

	Mirrors apil_custom/extrusion_log.py's before_save - one document can
	now cover several batches in one shift instead of just one, the same
	shape change Extrusion Log already went through.
	"""
	for row in doc.entries:
		if row.item:
			row.bom = frappe.db.get_value(
				"BOM", {"item": row.item, "is_active": 1, "is_default": 1, "docstatus": 1}, "name"
			)
			item_values = frappe.db.get_value(
				"Item", row.item, ["custom_catalogue_weight", "custom_powder_consumption_percent"], as_dict=True
			)
			row.catalogue_weight = item_values.custom_catalogue_weight if item_values else 0
			row.consumption_percent = item_values.custom_powder_consumption_percent if item_values else 0
		else:
			row.bom = None
			row.catalogue_weight = 0
			row.consumption_percent = 0

		row.calculated_powder_consumption = round(
			flt(row.catalogue_weight) * (flt(row.consumption_percent) / 100) * flt(row.pieces), 4
		)
		# The one field that's both auto-calculated AND freely editable: pre-fill
		# it from the calculated figure, but never overwrite a value the
		# operator has already entered or adjusted by hand.
		if not row.actual_powder_consumption:
			row.actual_powder_consumption = row.calculated_powder_consumption

		# Gas consumption tracking is disabled for now: several sites have
		# "Industrial Gas" set up as a non-stock Item, which makes ERPNext
		# reject any Stock Entry that tries to move it. Rather than require
		# every site to fix that Item master data before the Powder Coat
		# workflow is usable, gas is left out of both the calculation and
		# the Stock Entry entirely until re-enabled - same as before this
		# document was reshaped to hold several batches.
		row.rm_item = None
		bom_paint_item = None
		if row.bom:
			bom_items = frappe.get_all(
				"BOM Item", filters={"parent": row.bom}, fields=["item_code"], order_by="idx asc"
			)
			if bom_items:
				row.rm_item = _resolve_rm_item(bom_items[0].item_code, row.cut_length)
				for bom_item in bom_items[1:]:
					if bom_item.item_code != "Industrial Gas":
						bom_paint_item = bom_item.item_code

		# Free-entry field: default from the BOM's paint row for convenience,
		# but never overwrite a choice the operator already made - different
		# orders often coat the same profile in a different real RAL colour
		# than whatever the BOM happens to carry.
		if not row.powder_item:
			row.powder_item = bom_paint_item

		if row.rm_item and doc.source_warehouse:
			row.available_stock = frappe.db.get_value(
				"Bin", {"item_code": row.rm_item, "warehouse": doc.source_warehouse}, "actual_qty"
			) or 0

	# Actual Total Consumption override: an operator can enter one measured
	# shift total per colour instead of editing each batch row's Actual
	# Powder Consumption by hand. Where a colour is listed, its total
	# replaces whatever is on each matching row, distributed by the same
	# Catalogue Weight x Pieces share rule used for Extra Wastage below. A
	# colour not listed here is untouched - each row keeps its own value.
	consumption_actual_by_item = {c.item: flt(c.actual_total_qty) for c in doc.actual_consumption if c.item}

	if consumption_actual_by_item:
		consumption_basis_by_item = {}
		for row in doc.entries:
			if row.powder_item in consumption_actual_by_item:
				consumption_basis_by_item[row.powder_item] = consumption_basis_by_item.get(row.powder_item, 0) + (
					flt(row.catalogue_weight) * flt(row.pieces)
				)

		for row in doc.entries:
			if row.powder_item not in consumption_actual_by_item:
				continue
			total_actual = consumption_actual_by_item[row.powder_item]
			basis_total = consumption_basis_by_item.get(row.powder_item, 0)
			row_basis = flt(row.catalogue_weight) * flt(row.pieces)
			if total_actual and basis_total:
				row.actual_powder_consumption = round((row_basis / basis_total) * total_actual, 4)

		distributed_totals = {}
		for row in doc.entries:
			if row.powder_item in consumption_actual_by_item:
				distributed_totals[row.powder_item] = distributed_totals.get(row.powder_item, 0) + flt(
					row.actual_powder_consumption
				)
		for c in doc.actual_consumption:
			if c.item in distributed_totals:
				c.distributed_qty = round(distributed_totals[c.item], 4)


def before_submit(doc, method=None):
	"""Block submit if there are no batch rows, any row is missing a
	resolved BOM/M-F item/Powder item, a warehouse is unset, or the
	aggregate M-F need across all rows exceeds what's really in the
	warehouse. Mirrors apil_custom/extrusion_log.py's before_submit - one
	aggregate check across all rows in this single document is enough,
	the same reasoning that applies on the Extrusion side.
	"""
	if not doc.entries:
		frappe.throw("Add at least one batch before submitting.")

	batch_colours = {row.powder_item for row in doc.entries if row.powder_item}
	for c in doc.actual_consumption:
		if c.item and c.item not in batch_colours:
			frappe.throw(
				"Actual Total Consumption row for {0}: no Batch row uses this Powder/Paint Item, so this "
				"{1} Kg cannot be distributed anywhere. Fix the colour or remove this row before submitting.".format(
					c.item, c.actual_total_qty
				)
			)

	missing = []
	if not doc.source_warehouse:
		missing.append("M/F Source Warehouse")
	if not doc.target_warehouse:
		missing.append("P/C Output Warehouse")
	if not doc.consumables_warehouse:
		missing.append("Paint Warehouse")
	if missing:
		frappe.throw("Set the following before submitting: {0}.".format(", ".join(missing)))

	rm_needed = {}

	for row in doc.entries:
		if not row.bom:
			frappe.throw("Batch {0}: no active BOM found for {1}. Cannot validate or create stock movement.".format(
				row.idx, row.item
			))
		if not row.rm_item:
			frappe.throw("Batch {0}: could not resolve the M/F item from BOM {1}.".format(row.idx, row.bom))
		if not row.powder_item:
			frappe.throw("Batch {0}: pick the Powder/Paint Item actually used for this batch before submitting.".format(
				row.idx
			))

		conversion_factor = 1
		if row.cut_length:
			stock_uom = frappe.db.get_value("Item", row.rm_item, "stock_uom")
			if row.cut_length != stock_uom:
				conversion_factor = frappe.db.get_value(
					"UOM Conversion Detail", {"parent": row.rm_item, "uom": row.cut_length}, "conversion_factor"
				) or 1

		key = (row.rm_item, doc.source_warehouse)
		rm_needed[key] = rm_needed.get(key, 0) + flt(row.pieces) * flt(conversion_factor)

	for (rm_item, warehouse), needed in rm_needed.items():
		available_qty = frappe.db.get_value("Bin", {"item_code": rm_item, "warehouse": warehouse}, "actual_qty") or 0
		if flt(needed) > flt(available_qty):
			frappe.throw(
				"Insufficient {0} stock in {1}: available {2}, this document needs {3} across its batches. "
				"Please arrange more stock before submitting.".format(rm_item, warehouse, available_qty, needed),
				title="Stock Not Sufficient",
			)


def on_submit(doc, method=None):
	"""Create one Stock Entry per distinct (item, cut length, powder item)
	group of batches in this document - grouped by powder item as well as
	item/length: an operator can coat the same profile in two different
	real RAL colours within one shift (see each batch row's own Powder/
	Paint Item field), and those must never be merged into a single Stock
	Entry line sharing one paint total - each colour gets its own entry.

	Each Stock Entry consumes that group's M/F piece count and paint
	consumption (the sum of the group's batches' own Actual Powder
	Consumption), and produces the P/C finished item - auto-costed the
	Manufacture way. Mirrors apil_custom/extrusion_log.py's on_submit.

	All created Stock Entries are left as Drafts - a supervisor reviews and
	submits each by hand.
	"""
	groups = {}
	for row in doc.entries:
		groups.setdefault((row.item, row.cut_length, row.powder_item), []).append(row)

	created = []

	for (item, cut_length, powder_item), rows in groups.items():
		se = _build_group_stock_entry(doc, item, cut_length, powder_item, rows)
		se.insert(ignore_permissions=True)
		created.append((item, se))

		for row in rows:
			frappe.db.set_value("Powder Coat Log Entry", row.name, "stock_entry", se.name)

	frappe.msgprint(
		"Created {0} draft Stock Entry(s) - one per item/colour group, each including its powder/paint "
		"consumption. Please review and submit each one manually.".format(len(created)),
		title="Stock Entries Created",
		indicator="blue",
	)


def before_cancel(doc, method=None):
	"""Cancel every still-submitted Stock Entry this document created, and
	clear each row's own stock_entry link - reuses the same cascade-cancel
	pattern Extrusion Log uses, so cancelling this document fully undoes
	its stock movement instead of blocking on link-integrity.

	Clear the link FIRST, then cancel: a Stock Entry can't be cancelled
	while this row's stock_entry field still points at it.
	"""
	for row in doc.entries:
		if not row.stock_entry:
			continue
		se_name = row.stock_entry
		row.stock_entry = None
		frappe.db.set_value("Powder Coat Log Entry", row.name, "stock_entry", None)
		se = frappe.get_doc("Stock Entry", se_name)
		if se.docstatus == 1:
			se.cancel()


def _build_group_stock_entry(doc, item, cut_length, powder_item, rows):
	# rows[0].rm_item, not the BOM's own item, since before_save() already
	# resolved it to the correct length-variant stock item when this
	# group's cut_length differs from the standard - every row in this
	# group shares the same `item` (part of the grouping key) and therefore
	# the same BOM, so they all resolve to the same rm_item too.
	mf_item = rows[0].rm_item

	pieces_total = sum(flt(r.pieces) for r in rows)
	paint_total = round(sum(flt(r.actual_powder_consumption) for r in rows), 4)

	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = "Manufacture"
	se.company = doc.company
	se.posting_date = doc.date
	se.set_posting_time = 1
	se.custom_extrusion_shift = doc.shift
	se.custom_extrusion_consolidated = 1
	se.custom_powder_coat_log = doc.name
	se.remarks = "Auto-created from Powder Coat Log {0} (Shift {1}, {2}) for item {3} ({4})".format(
		doc.name, doc.shift, doc.date, item, cut_length
	)

	se.append("items", {
		"item_code": mf_item,
		"qty": pieces_total,
		"uom": cut_length,
		"s_warehouse": doc.source_warehouse,
	})

	if powder_item and paint_total > 0:
		se.append("items", {
			"item_code": powder_item,
			"qty": paint_total,
			"uom": "Kg",
			"s_warehouse": doc.consumables_warehouse,
		})

	# No manual rate here - Manufacture type auto-costs the finished item
	# from the raw materials consumed; this entry always has exactly one
	# finished item since each (item, cut length, powder item) group gets
	# its own Stock Entry by construction.
	se.append("items", {
		"item_code": item,
		"qty": pieces_total,
		"uom": cut_length,
		"t_warehouse": doc.target_warehouse,
		"is_finished_item": 1,
	})

	return se


@frappe.whitelist()
def query_powder_items(doctype, txt, searchfield, start, page_len, filters):
	"""Link-query for a batch row's Powder/Paint Item field: only offer real
	powder/paint items (named "RAL ..." in this catalog), not the furnace
	chemicals and filters that share the same generic 'Consumables' item
	group - see public/js/powder_coat_log.js.
	"""
	return frappe.db.sql(
		"""
		select name from `tabItem`
		where item_code like 'RAL%%'
		and disabled = 0
		and name like %(txt)s
		order by name
		limit %(start)s, %(page_len)s
		""",
		{"txt": "%{0}%".format(txt or ""), "start": start, "page_len": page_len},
	)


@frappe.whitelist()
def get_powder_coat_rm_availability(item_code, warehouse):
	"""Live stock check called from the Powder Coat Log form (see
	public/js/powder_coat_log.js) as a batch row's item/the document's
	warehouse are picked - mirrors
	apil_custom.extrusion_log.get_extrusion_rm_availability.
	"""
	result = {"rm_item": None, "gas_item": None, "available_qty": 0, "bom": None}

	if item_code:
		bom_name = frappe.db.get_value(
			"BOM", {"item": item_code, "is_active": 1, "is_default": 1, "docstatus": 1}, "name"
		)
		result["bom"] = bom_name
		if bom_name:
			bom_items = frappe.get_all(
				"BOM Item", filters={"parent": bom_name}, fields=["item_code"], order_by="idx asc"
			)
			if bom_items:
				result["rm_item"] = bom_items[0].item_code
				for bom_item in bom_items[1:]:
					if bom_item.item_code == "Industrial Gas":
						result["gas_item"] = bom_item.item_code

	if result["rm_item"] and warehouse:
		result["available_qty"] = frappe.db.get_value(
			"Bin", {"item_code": result["rm_item"], "warehouse": warehouse}, "actual_qty"
		) or 0

	return result
