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
			pass  # JAMIC: RAL is operator-selected; never derive/overwrite from Item or BOM.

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
	# Always reset displayed distributed totals before recalculation so
	# an old value can never survive after a RAL/quantity is changed.
	for c in doc.actual_consumption:
		c.distributed_qty = 0

	consumption_actual_by_item = {
		c.item: flt(c.actual_total_qty)
		for c in doc.actual_consumption
		if c.item
	}

	if consumption_actual_by_item:
		distributed_totals = {}

		for powder_item, total_actual in consumption_actual_by_item.items():
			matching_rows = [
				row
				for row in doc.entries
				if row.powder_item == powder_item
			]

			if not matching_rows:
				continue

			# Distribution basis is the system-calculated powder
			# requirement of each batch:
			#
			# Catalogue Weight
			# x Consumption %
			# x Pieces
			#
			# This is more accurate than Catalogue Weight x Pieces
			# because different P/C items may have different configured
			# powder-consumption percentages.
			basis_total = sum(
				flt(row.calculated_powder_consumption)
				for row in matching_rows
			)

			if total_actual and basis_total:
				allocated_so_far = 0

				for index, row in enumerate(matching_rows):
					is_last = (
						index ==
						len(matching_rows) - 1
					)

					if is_last:
						# Force the last batch to absorb any
						# 4-decimal rounding residue so that
						# allocations equal the measured total
						# exactly.
						qty = round(
							flt(total_actual)
							- allocated_so_far,
							4,
						)

					else:
						qty = round(
							(
								flt(
									row.calculated_powder_consumption
								)
								/ basis_total
							)
							* flt(total_actual),
							4,
						)

						allocated_so_far += qty

					row.actual_powder_consumption = qty

			distributed_totals[powder_item] = round(
				sum(
					flt(row.actual_powder_consumption)
					for row in matching_rows
				),
				4,
			)

		for c in doc.actual_consumption:
			if c.item in distributed_totals:
				c.distributed_qty = (
					distributed_totals[c.item]
				)


def before_submit(doc, method=None):
	"""Block submit if there are no batch rows, any row is missing a
	resolved BOM/M-F item/Powder item, a warehouse is unset, or the
	aggregate M-F need across all rows exceeds what's really in the
	warehouse. Mirrors apil_custom/extrusion_log.py's before_submit - one
	aggregate check across all rows in this single document is enough,
	the same reasoning that applies on the Extrusion side.
	"""
	_materialize_saved_rounds_for_submit(doc)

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

	# Global Stock Settings already permits negative stock. honour it here
	# so a Powder Coat Log cannot be blocked by this local pre-check when
	# the business has explicitly enabled negative stock.
	allow_negative_stock = frappe.db.get_single_value(
		"Stock Settings",
		"allow_negative_stock",
	)

	for (rm_item, warehouse), needed in rm_needed.items():
		available_qty = frappe.db.get_value("Bin", {"item_code": rm_item, "warehouse": warehouse}, "actual_qty") or 0
		if flt(needed) > flt(available_qty) and not allow_negative_stock:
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
			if getattr(row, "round_snapshot_ref", None):
				frappe.db.set_value(
					"Powder Coat Round Batch",
					row.round_snapshot_ref,
					"stock_entry",
					se.name,
				)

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
		if getattr(row, "round_snapshot_ref", None):
			frappe.db.set_value(
				"Powder Coat Round Batch",
				row.round_snapshot_ref,
				"stock_entry",
				None,
			)
		se = frappe.get_doc("Stock Entry", se_name)
		if se.docstatus == 1:
			se.cancel()


def _resolve_powder_valuation_rate(item_code, warehouse):
	"""Resolve a positive issue rate for a Powder/RAL consumable.

	The stock is normally issued from Stores, but some RALs only have a
	Bin valuation elsewhere (e.g. Powder Coating). Prefer the issuing
	warehouse, then any live Bin, then the Item master, then the latest
	positive ledger rate. Never return a negative rate.
	"""
	if not item_code:
		return 0

	rate = flt(
		frappe.db.get_value(
			"Bin",
			{"item_code": item_code, "warehouse": warehouse},
			"valuation_rate",
		)
	) if warehouse else 0

	if rate <= 0:
		bin_row = frappe.db.sql(
			"""select valuation_rate from `tabBin`
			   where item_code=%s and coalesce(valuation_rate, 0) > 0
			   order by modified desc limit 1""",
			(item_code,),
			as_dict=True,
		)
		if bin_row:
			rate = flt(bin_row[0].valuation_rate)

	if rate <= 0:
		rate = flt(
			frappe.db.get_value("Item", item_code, "valuation_rate")
		)

	if rate <= 0:
		ledger_row = frappe.db.sql(
			"""select valuation_rate, incoming_rate
			   from `tabStock Ledger Entry`
			   where item_code=%s
			     and (coalesce(valuation_rate, 0) > 0
			          or coalesce(incoming_rate, 0) > 0)
			   order by posting_date desc, creation desc limit 1""",
			(item_code,),
			as_dict=True,
		)
		if ledger_row:
			rate = flt(
				ledger_row[0].valuation_rate
				or ledger_row[0].incoming_rate
			)

	return max(rate, 0)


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
		powder_rate = _resolve_powder_valuation_rate(
			powder_item,
			doc.consumables_warehouse,
		)
		powder_amount = flt(paint_total) * flt(powder_rate)
		se.append("items", {
			"item_code": powder_item,
			"qty": paint_total,
			"uom": "Kg",
			"s_warehouse": doc.consumables_warehouse,
			"rate": powder_rate,
			"basic_rate": powder_rate,
			"valuation_rate": powder_rate,
			"amount": powder_amount,
			"basic_amount": powder_amount,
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
def query_powder_items(
	doctype,
	txt,
	searchfield,
	start,
	page_len,
	filters,
):
	"""RAL/Powder Item picker used by Powder Coat Log.

	If allowed_rals is supplied by the Actual Total Consumption
	child table, return only RALs actually used by the current
	capture round.
	"""
	if isinstance(filters, str):
		filters = frappe.parse_json(filters)

	filters = filters or {}

	allowed_rals = filters.get(
		"allowed_rals"
	)

	item_filters = [
		["Item", "disabled", "=", 0],
		["Item", "item_code", "like", "RAL%"],
		[
			"Item",
			"name",
			"like",
			"%{0}%".format(txt or ""),
		],
	]

	if allowed_rals is not None:
		if not isinstance(
			allowed_rals,
			(list, tuple),
		):
			allowed_rals = [
				allowed_rals
			]

		item_filters.append(
			[
				"Item",
				"name",
				"in",
				list(allowed_rals),
			]
		)

	names = frappe.get_all(
		"Item",
		filters=item_filters,
		pluck="name",
		order_by="name asc",
		limit_start=int(start or 0),
		limit_page_length=int(
			page_len or 20
		),
	)

	return [
		[name]
		for name in names
	]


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

# === JAMIC POWDER ROUND CAPTURE START ===


def enable_round_workflow_on_insert(doc, method=None):
	"""All newly-created Powder Coat Logs use the round workflow.

	Existing historical documents remain legacy records and are not
	converted or recalculated.
	"""
	doc.round_workflow_enabled = 1



def _copy_common_round_fields(source, target):
	"""Copy only fields that physically exist on the target child DocType."""
	target_meta = frappe.get_meta(target.doctype)

	valid = {
		df.fieldname
		for df in target_meta.fields
		if df.fieldname
	}

	source_values = source.as_dict()

	for fieldname in valid:
		if fieldname == "round_no":
			continue

		if fieldname not in source_values:
			continue

		target.set(
			fieldname,
			source_values.get(fieldname),
		)


@frappe.whitelist()
def save_capture_round(docname):
	"""Freeze the current Powder Coat working rows as one immutable round.

	The current Batches and Actual Total Consumption tables remain the
	operator's working area. When this method runs their fully calculated
	values are copied into hidden historical snapshot tables, a compact
	Rounds History row is created, and the working tables are cleared for
	the next capture round.
	"""
	doc = frappe.get_doc(
		"Powder Coat Log",
		docname,
	)

	doc.check_permission("write")

	# An older Draft created before the round feature can explicitly
	# opt into the new workflow simply by using Save This Round.
	doc.round_workflow_enabled = 1

	if doc.docstatus != 0:
		frappe.throw(
			"Capture rounds can only be added while the Powder Coat Log is Draft."
		)

	if not doc.entries:
		frappe.throw(
			"Add at least one batch before saving this round."
		)

	# IMPORTANT:
	# Resolve the normal Powder Coat Log batch data FIRST.
	#
	# before_save() resolves/refreshes:
	#   - BOM
	#   - catalogue weight
	#   - powder consumption percentage
	#   - calculated powder consumption
	#   - M/F item
	#   - Powder/RAL item
	#
	# RAL validation must happen AFTER this resolution; otherwise a
	# valid operator-selected RAL can be rejected because row.powder_item
	# has not yet been populated/refreshed on the server.
	# === JAMIC ONE RAL PER ROUND START ===
	# Each capture round has exactly ONE RAL.
	#
	# The operator does NOT select RAL against each Batch.
	# Instead:
	#   - Batches contain the P/C items/pieces being loaded.
	#   - Actual Total Consumption contains exactly one RAL.
	#   - That RAL applies to every Batch in this round.
	#   - The measured Kg is distributed across every Batch using
	#     each Batch's calculated powder requirement as the basis.

	round_consumptions = [
		row
		for row in doc.actual_consumption
		if row.item or flt(row.actual_total_qty)
	]

	if len(round_consumptions) != 1:
		frappe.throw(
			"Each Powder Coat capture round must have exactly one "
			"Actual RAL Consumption row. Select one RAL and enter "
			"the measured consumption for this round.",
			title="One RAL Required Per Round",
		)

	round_consumption = round_consumptions[0]

	if not round_consumption.item:
		frappe.throw(
			"Select the RAL / Powder Item used in this round.",
			title="Round RAL Required",
		)

	round_ral = str(
		round_consumption.item
	).strip()

	measured_actual = flt(
		round_consumption.actual_total_qty
	)

	if measured_actual <= 0:
		frappe.throw(
			"Actual RAL Consumption must be greater than zero.",
			title="Actual RAL Consumption Required",
		)

	# The single RAL selected under Actual Total Consumption is the
	# authoritative RAL for ALL Batches in this capture round.
	for row in doc.entries:
		row.powder_item = round_ral

	# Resolve normal batch information:
	# BOM, catalogue weight, consumption percentage, M/F item,
	# calculated powder requirement, stock information, etc.
	before_save(doc)

	# Re-assert the operator-selected round RAL after before_save().
	# This guarantees no BOM/default RAL can override the production RAL.
	for row in doc.entries:
		row.powder_item = round_ral

	# Distribute the measured round consumption according to each
	# Batch's CALCULATED powder requirement.
	#
	#     Batch Actual
	#       =
	#     Batch Calculated Powder
	#       ---------------------
	#     Total Calculated Powder
	#       x
	#     Measured Round RAL Kg
	#
	# The final Batch absorbs any 4-decimal rounding residue so that
	# the distributed total equals the measured quantity exactly.

	basis_total = sum(
		flt(row.calculated_powder_consumption)
		for row in doc.entries
	)

	if basis_total <= 0:
		frappe.throw(
			"Calculated powder consumption for this round is zero. "
			"Check Catalogue Weight and Powder Consumption % on "
			"the Batch items.",
			title="Cannot Distribute RAL Consumption",
		)

	allocated_so_far = 0

	for index, row in enumerate(doc.entries):
		is_last = (
			index == len(doc.entries) - 1
		)

		if is_last:
			qty = round(
				measured_actual
				- allocated_so_far,
				4,
			)

		else:
			qty = round(
				(
					flt(
						row.calculated_powder_consumption
					)
					/ basis_total
				)
				* measured_actual,
				4,
			)

			allocated_so_far += qty

		row.actual_powder_consumption = qty

	round_consumption.distributed_qty = round(
		sum(
			flt(row.actual_powder_consumption)
			for row in doc.entries
		),
		4,
	)

	# Exact-total safety check.
	if round(
		flt(round_consumption.distributed_qty),
		4,
	) != round(measured_actual, 4):
		frappe.throw(
			"RAL distribution failed to reconcile with the "
			"measured consumption.",
			title="RAL Distribution Error",
		)

	# === JAMIC ONE RAL PER ROUND END ===


	round_no = int(
		doc.current_round or 1
	)

	existing_rounds = {
		int(r.round_no or 0)
		for r in doc.round_history
	}

	if round_no in existing_rounds:
		frappe.throw(
			"Round {0} has already been captured.".format(
				round_no
			)
		)

	captured_on = frappe.utils.now_datetime()
	captured_by = frappe.session.user

	total_pieces = sum(
		flt(row.pieces)
		for row in doc.entries
	)

	total_actual_powder = round(
		sum(
			flt(row.actual_powder_consumption)
			for row in doc.entries
		),
		4,
	)

	ral_items = {
		row.powder_item
		for row in doc.entries
		if row.powder_item
	}

	# Freeze every batch exactly as calculated in this round.
	for source in doc.entries:
		target = doc.append(
			"round_batches",
			{
				"round_no": round_no,
			},
		)

		_copy_common_round_fields(
			source,
			target,
		)

	# Freeze every per-RAL measured total and its distributed quantity.
	for source in doc.actual_consumption:
		target = doc.append(
			"round_consumptions",
			{
				"round_no": round_no,
			},
		)

		_copy_common_round_fields(
			source,
			target,
		)

	doc.append(
		"round_history",
		{
			"round_no": round_no,
			"captured_on": captured_on,
			"captured_by": captured_by,
			"note": doc.round_note,
			"batch_count": len(doc.entries),
			"total_pieces": total_pieces,
			"ral_count": len(ral_items),
			"total_actual_powder": total_actual_powder,
		},
	)

	# Working area is now ready for the next production round.
	doc.set(
		"entries",
		[],
	)

	doc.set(
		"actual_consumption",
		[],
	)

	doc.current_round = round_no + 1
	doc.round_note = None

	doc.save(
		ignore_permissions=True,
	)

	return {
		"saved_round": round_no,
		"next_round": round_no + 1,
		"batch_count": len(
			[
				r
				for r in doc.round_batches
				if int(r.round_no or 0) == round_no
			]
		),
		"total_pieces": total_pieces,
		"total_actual_powder": total_actual_powder,
	}


def _materialize_saved_rounds_for_submit(doc):
	"""Rebuild final Powder Coat rows from frozen round snapshots.

	This runs only for the new round-based workflow. Existing historical
	Powder Coat Logs that have no round history retain their original
	behaviour unchanged.
	"""
	# Historical Powder Coat Logs created before round tracking retain
	# their original behaviour. New documents are explicitly flagged
	# round_workflow_enabled during before_insert.
	if not int(getattr(doc, "round_workflow_enabled", 0) or 0):
		return

	if not doc.round_history:
		frappe.throw(
			"Save at least one capture round before submitting this Powder Coat Log. "
			"Enter the round batches and RAL actual consumption, then click Save This Round.",
			title="No Saved Capture Rounds",
		)

	if doc.entries or doc.actual_consumption:
		frappe.throw(
			"The current capture round has not been frozen yet. "
			"Click Save This Round before submitting the Powder Coat Log.",
			title="Save Current Round",
		)

	if not doc.round_batches:
		frappe.throw(
			"No saved Powder Coat rounds were found."
		)

	doc.set(
		"entries",
		[],
	)

	snapshots = sorted(
		doc.round_batches,
		key=lambda row: (
			int(row.round_no or 0),
			int(row.idx or 0),
		),
	)

	for snapshot in snapshots:
		row = doc.append(
			"entries",
			{},
		)

		_copy_common_round_fields(
			snapshot,
			row,
		)

		row.capture_round = snapshot.round_no
		row.round_snapshot_ref = snapshot.name

	# Build an aggregate final display of the measured RAL totals.
	# This does NOT redistribute anything. Each batch already carries the
	# frozen distributed actual quantity from its own capture round.
	consumption_totals = {}

	for snapshot in doc.round_consumptions:
		if not snapshot.item:
			continue

		data = consumption_totals.setdefault(
			snapshot.item,
			{
				"actual_total_qty": 0,
				"distributed_qty": 0,
			},
		)

		data["actual_total_qty"] += flt(
			snapshot.actual_total_qty
		)

		data["distributed_qty"] += flt(
			snapshot.distributed_qty
		)

	doc.set(
		"actual_consumption",
		[],
	)

	for item in sorted(
		consumption_totals
	):
		values = consumption_totals[item]

		doc.append(
			"actual_consumption",
			{
				"item": item,
				"actual_total_qty": round(
					values["actual_total_qty"],
					4,
				),
				"distributed_qty": round(
					values["distributed_qty"],
					4,
				),
			},
		)


@frappe.whitelist()
def get_capture_round_details(docname, round_no):
	"""Return one saved round for future audit/retrieval."""
	doc = frappe.get_doc(
		"Powder Coat Log",
		docname,
	)

	doc.check_permission("read")

	round_no = int(
		round_no
	)

	summary = next(
		(
			r
			for r in doc.round_history
			if int(r.round_no or 0) == round_no
		),
		None,
	)

	if not summary:
		frappe.throw(
			"Round {0} was not found.".format(
				round_no
			)
		)

	batches = []

	for row in doc.round_batches:
		if int(row.round_no or 0) != round_no:
			continue

		batches.append(
			{
				"item": row.item,
				"cut_length": row.cut_length,
				"pieces": row.pieces,
				"powder_item": row.powder_item,
				"catalogue_weight": row.catalogue_weight,
				"calculated_powder_consumption":
					row.calculated_powder_consumption,
				"actual_powder_consumption":
					row.actual_powder_consumption,
				"stock_entry": row.stock_entry,
				"remarks": row.remarks,
			}
		)

	consumptions = []

	for row in doc.round_consumptions:
		if int(row.round_no or 0) != round_no:
			continue

		consumptions.append(
			{
				"item": row.item,
				"actual_total_qty":
					row.actual_total_qty,
				"distributed_qty":
					row.distributed_qty,
			}
		)

	return {
		"summary": {
			"round_no": summary.round_no,
			"captured_on": summary.captured_on,
			"captured_by": summary.captured_by,
			"note": summary.note,
			"batch_count": summary.batch_count,
			"total_pieces": summary.total_pieces,
			"ral_count": summary.ral_count,
			"total_actual_powder":
				summary.total_actual_powder,
		},
		"batches": batches,
		"consumptions": consumptions,
	}

# === JAMIC POWDER ROUND CAPTURE END ===

@frappe.whitelist()
def query_pc_items(doctype, txt, searchfield, start, page_len, filters):
	"""Link-query for the Powder Coat Log batch row's P/C Item field.

	Powder coating produces Powder Coated (P/C) goods only, so Mill Finish
	(M/F) items are deliberately excluded from this picker.
	"""
	import re

	is_powder_coated = re.compile(
		r"(?<![A-Za-z0-9])P/C(?![A-Za-z0-9])",
		flags=re.IGNORECASE,
	)

	rows = frappe.get_all(
		"Item",
		filters=[
			["Item", "disabled", "=", 0],
			["Item", "is_stock_item", "=", 1],
			["Item", "name", "like", "%{0}%".format(txt or "")],
		],
		pluck="name",
		order_by="name asc",
		limit_page_length=5000,
	)

	names = [name for name in rows if is_powder_coated.search(name or "")]
	start = int(start or 0)
	page_len = int(page_len or 20)
	return [[name] for name in names[start : start + page_len]]
