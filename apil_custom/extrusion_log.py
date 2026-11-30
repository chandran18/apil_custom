import frappe
from frappe.utils import cint, flt, time_diff_in_seconds


def _notify_pending_approval(doc, created_count):
	"""Push a mobile notification if the optional apil_mobile app is
	installed; a no-op otherwise. apil_custom must work standalone (mobile
	approval is a separate, optional layer some sites don't install), so
	this can never be a hard import - the notification is a nice-to-have,
	never something that should block a shift's Stock Entries from being
	created.
	"""
	if "apil_mobile" not in frappe.get_installed_apps():
		return

	from apil_mobile.mobile_notifications import send_push_to_role

	send_push_to_role(
		"APIL Mobile Approver",
		title="Stock Entries pending approval",
		body="{0} Stock Entry(s) for {1} (Shift {2}, {3}) need review.".format(
			created_count, doc.name, doc.shift, doc.date
		),
		data={"doctype": "Extrusion Log", "name": doc.name},
	)


def before_save(doc, method=None):
	"""Per finished-goods row: Total Input (from this doc's Billet Charges
	rows whose FG Row # points at this row), Die Running Time, Rec%,
	Output/Hr, and the linked BOM lookup - one full "Extrusion Log" worth of
	calculation per row, since a document can now cover several Die
	runs/finished items in one shift instead of just one.
	"""
	billets_by_row = {}
	for b in doc.billet_charges:
		if not b.fg_row_idx:
			frappe.throw(
				"Billet Charge row {0} has no FG Row # set - say which finished-goods row this billet was charged for.".format(
					b.idx
				)
			)
		if cint(b.fg_row_idx) < 1 or cint(b.fg_row_idx) > len(doc.fg_items):
			frappe.throw(
				"Billet Charge row {0}: FG Row # {1} doesn't match any finished-goods row (there are {2}).".format(
					b.idx, b.fg_row_idx, len(doc.fg_items)
				)
			)
		billets_by_row.setdefault(cint(b.fg_row_idx), []).append(b)

	for row in doc.fg_items:
		row_billets = billets_by_row.get(row.idx, [])
		total_input = sum(flt(b.billet_weight) for b in row_billets)
		row.total_input = total_input

		if row.die_in and row.die_out:
			diff = time_diff_in_seconds(row.die_out, row.die_in)
			if diff < 0:
				diff += 24 * 3600
			row.die_running_time = diff

		if row.output and total_input:
			if row.output > total_input:
				frappe.throw(
					"FG row {0} ({1}): Output ({2} kg) cannot exceed Total Input ({3} kg). Please check the entered figures.".format(
						row.idx, row.sec_no, row.output, total_input
					)
				)
			row.rec_percent = round((row.output / total_input) * 100, 2)
		else:
			row.rec_percent = 0

		if not row.scrap_qty:
			# only fill in the default while it's untouched - once someone
			# has entered an actual measured scrap weight, leave it alone
			# on later saves instead of silently overwriting it back
			row.scrap_qty = round(total_input - flt(row.output), 4)

		if row.output and row.die_running_time:
			hours = row.die_running_time / 3600.0
			row.output_per_hr = round(row.output / hours, 2) if hours > 0 else 0
		else:
			row.output_per_hr = 0

		if row.sec_no:
			row.bom = frappe.db.get_value(
				"BOM", {"item": row.sec_no, "is_active": 1, "is_default": 1, "docstatus": 1}, "name"
			)

	# keep the display-only "which item is this billet for" copy in sync,
	# same convenience the sec_no fetch used to give when it lived on the
	# document itself
	sec_no_by_row = {row.idx: row.sec_no for row in doc.fg_items}
	for b in doc.billet_charges:
		b.fg_row_sec_no = sec_no_by_row.get(cint(b.fg_row_idx))


def before_submit(doc, method=None):
	"""Block submit if there are no finished-goods rows, any row is missing
	a resolved BOM, or the warehouse doesn't have enough of the aggregate
	raw material needed to cover every row's Total Input.

	One aggregate check across all rows in this single document is enough -
	unlike the old Extrusion Log + Shift Production Log split (where several
	logs drafted in the same shift each individually passed a per-log check
	against stock none of them had deducted yet), the whole batch is now one
	document, so there's nothing left needing a second consolidation-time
	check.
	"""
	if not doc.fg_items:
		frappe.throw("Add at least one finished-goods row before submitting.")

	rm_needed = {}
	bom_cache = {}

	for row in doc.fg_items:
		if not row.bom:
			frappe.throw("FG row {0}: no active BOM found for {1}. Cannot validate or create stock movement.".format(
				row.idx, row.sec_no
			))

		expected_scrap = flt(row.total_input) - flt(row.output)
		if flt(row.scrap_qty) > expected_scrap + 0.0001:
			frappe.throw(
				"FG row {0} ({1}): Scrap (Kg) of {2} cannot exceed Total Input - Output ({3} kg). "
				"Correct the Scrap (Kg) value before submitting.".format(
					row.idx, row.sec_no, row.scrap_qty, expected_scrap
				),
				title="Invalid Scrap Quantity",
			)

		if row.bom not in bom_cache:
			bom_cache[row.bom] = frappe.get_doc("BOM", row.bom).items[0].item_code
		rm_item = bom_cache[row.bom]

		key = (rm_item, doc.source_warehouse)
		rm_needed[key] = rm_needed.get(key, 0) + flt(row.total_input)

	for (rm_item, warehouse), needed in rm_needed.items():
		available_qty = frappe.db.get_value("Bin", {"item_code": rm_item, "warehouse": warehouse}, "actual_qty") or 0
		if flt(needed) > flt(available_qty):
			frappe.throw(
				"Insufficient {0} stock in {1}: available {2} kg, this document needs {3} kg across its finished-goods rows. "
				"Please arrange more stock (Material Receipt / additional casting) before submitting.".format(
					rm_item, warehouse, available_qty, needed
				),
				title="Stock Not Sufficient",
			)


def on_submit(doc, method=None):
	"""Create one Stock Entry per finished-goods row (Manufacture type,
	auto-costed from that row's BOM) - deliberately one per row, not grouped
	by (item, cut length), so every row has a direct 1:1 Stock Entry to
	review. Scrap comes straight from that row's own Scrap (Kg) - the real
	Total Input minus Output for that specific Die run (or a supervisor's
	manually-entered override), not a proportional guess anymore. Gas
	Consumed is still a document-level total, split across rows in
	proportion to each one's share of Total Input (see
	_build_fg_row_stock_entry for why proportional-by-input is the right
	split there).

	All created Stock Entries are left as Drafts - a supervisor reviews and
	submits each by hand.
	"""
	total_input_all = sum(flt(row.total_input) for row in doc.fg_items)
	created = []

	for row in doc.fg_items:
		share = (flt(row.total_input) / total_input_all) if total_input_all else 0
		scrap_share = flt(row.scrap_qty)
		gas_share = flt(doc.gas_consumed) * share

		se = _build_fg_row_stock_entry(doc, row, scrap_share, gas_share)
		se.insert(ignore_permissions=True)

		if doc.value_scrap_at_raw_material_rate:
			_value_scrap_at_raw_material_rate(se)

		created.append((row, se))

		frappe.db.set_value("Extrusion Log FG Item", row.name, "stock_entry", se.name)

	_notify_pending_approval(doc, len(created))

	frappe.msgprint(
		"Created {0} draft Stock Entry(s) - one per finished-goods row, each including its share "
		"of this document's scrap and gas. Please review and submit each one manually.".format(len(created)),
		title="Stock Entries Created",
		indicator="blue",
	)


def before_cancel(doc, method=None):
	"""Cancel every still-submitted Stock Entry this document created, and
	clear each row's own stock_entry link - reuses the same cascade-cancel
	pattern Shift Production Log used, so cancelling this document fully
	undoes its stock movement instead of blocking on link-integrity.

	Clear the link FIRST, then cancel: a Stock Entry can't be cancelled
	while this row's stock_entry field still points at it (Stock Entry's
	own cancel() runs the same back-link check on itself, against the DB -
	so the DB copy has to be cleared immediately, via frappe.db.set_value,
	not just queued as part of this document's own save). The in-memory
	row is cleared too, in the same statement - before_cancel runs before
	this document's own update_children() call, which would otherwise
	overwrite that direct DB write straight back to the stale value still
	sitting in doc.fg_items.
	"""
	for row in doc.fg_items:
		if not row.stock_entry:
			continue
		se_name = row.stock_entry
		row.stock_entry = None
		frappe.db.set_value("Extrusion Log FG Item", row.name, "stock_entry", None)
		se = frappe.get_doc("Stock Entry", se_name)
		if se.docstatus == 1:
			se.cancel()


def _build_fg_row_stock_entry(doc, row, scrap_share, gas_share):
	bom_doc = frappe.get_doc("BOM", row.bom)
	rm_item = bom_doc.items[0].item_code

	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = "Manufacture"
	se.company = doc.company
	se.posting_date = doc.date
	se.set_posting_time = 1
	se.custom_extrusion_shift = doc.shift
	se.custom_extrusion_consolidated = 1
	se.custom_extrusion_log = doc.name
	# Link the BOM this row was actually resolved against - traceability
	# back to the recipe, same as every other Manufacture entry in this
	# app. from_bom/use_multi_level_bom/fg_completed_qty only control the
	# one-time "Get Items" auto-fill button (see apil_custom's other
	# Manufacture-entry builders for the same reasoning) - they don't
	# affect the items already built below, so it's safe to set them here
	# purely so BOM No actually shows and reports link correctly.
	se.bom_no = row.bom
	se.from_bom = 1
	se.use_multi_level_bom = 0
	se.fg_completed_qty = row.ok_pcs
	se.remarks = "Auto-created from Extrusion Log {0} (Shift {1}, {2}), FG row {3}: item {4} ({5})".format(
		doc.name, doc.shift, doc.date, row.idx, row.sec_no, row.cut_length
	)

	se.append("items", {
		"item_code": rm_item,
		"qty": row.total_input,
		"uom": "Kg",
		"s_warehouse": doc.source_warehouse,
	})

	if gas_share and gas_share > 0:
		# Gas is a consumable stocked alongside chemicals/profiles in
		# target_warehouse (Stores), not in source_warehouse (Finished
		# Goods, where billets live) - consumed FROM target_warehouse
		# (s_warehouse), never received into it. Preserves the exact
		# mechanic the old Shift Production Log code used.
		se.append("items", {
			"item_code": doc.gas_item,
			"qty": gas_share,
			"uom": "Kg",
			"s_warehouse": doc.target_warehouse,
		})

	# No manual rate here - Manufacture type auto-costs the finished item
	# from the raw material consumed (get_basic_rate_for_manufactured_item),
	# the correct, real production cost, since this entry has exactly one
	# finished item (Manufacture's one-finished-item-per-entry rule is
	# satisfied by construction - each row gets its own Stock Entry).
	#
	# uom = the row's own cut_length, not a hardcoded standard length - a
	# special-order length (e.g. 5.5M instead of 6.4M) must use the item's
	# matching alternate UOM (set up on the Item's UOM table with the
	# correct conversion factor back to the stock UOM) so the piece count
	# here is never mislabeled as standard-length output.
	se.append("items", {
		"item_code": row.sec_no,
		"qty": row.ok_pcs,
		"uom": row.cut_length,
		"t_warehouse": doc.target_warehouse,
		"is_finished_item": 1,
		"custom_qty_in_pcs": row.ok_pcs,
	})

	if scrap_share and scrap_share > 0:
		# No rate here by default - dross/scrap has no established value at
		# the time of manufacture (it's only worth something when actually
		# sold, at whatever the market pays then). Leave rate/amount at 0
		# rather than asserting a made-up figure; whoever sells the scrap
		# fills in the real rate on that transaction. If this document has
		# "Value Scrap At Raw Material Rate" ticked, _value_scrap_at_raw_material_rate
		# overrides this with the row's own resolved raw material rate right
		# after insert, once that rate actually exists.
		se.append("items", {
			"item_code": doc.scrap_item,
			"qty": scrap_share,
			"uom": "Kg",
			"t_warehouse": doc.scrap_warehouse,
			"is_scrap_item": 1,
		})

	return se


def _value_scrap_at_raw_material_rate(se):
	"""Set the scrap row's rate to match the raw material row's rate on this
	same Stock Entry. Has to run after se.insert(), not while building the
	document - the raw material row's basic_rate isn't known yet at that
	point (it's an outgoing/consumption row, so ERPNext always resolves its
	rate from the warehouse's own valuation during insert, unconditionally
	overwriting anything set beforehand - see set_rate_for_outgoing_items).
	Re-saves the (still-Draft) Stock Entry so the new scrap rate sticks.
	"""
	rm_row = next((d for d in se.items if d.s_warehouse and not d.is_finished_item and not d.is_scrap_item), None)
	scrap_row = next((d for d in se.items if d.is_scrap_item), None)
	if not rm_row or not scrap_row or not rm_row.basic_rate:
		return

	scrap_row.basic_rate = rm_row.basic_rate
	scrap_row.basic_amount = flt(scrap_row.qty) * rm_row.basic_rate
	scrap_row.set_basic_rate_manually = 1
	se.save(ignore_permissions=True)


@frappe.whitelist()
def get_extrusion_rm_availability(item_code, warehouse):
	"""Live stock check called from the Extrusion Log form (see
	public/js/extrusion_log.js) as an FG row's item/the document's warehouse
	are picked, so the operator sees available billet stock before
	submitting.
	"""
	result = {"rm_item": None, "available_qty": 0, "bom": None}

	if item_code:
		bom_name = frappe.db.get_value(
			"BOM", {"item": item_code, "is_active": 1, "is_default": 1, "docstatus": 1}, "name"
		)
		result["bom"] = bom_name
		if bom_name:
			bom_items = frappe.get_all(
				"BOM Item", filters={"parent": bom_name}, fields=["item_code"], order_by="idx asc", limit_page_length=1
			)
			if bom_items:
				result["rm_item"] = bom_items[0].item_code

	if result["rm_item"] and warehouse:
		result["available_qty"] = frappe.db.get_value(
			"Bin", {"item_code": result["rm_item"], "warehouse": warehouse}, "actual_qty"
		) or 0

	return result


@frappe.whitelist()
def query_item_uoms(doctype, txt, searchfield, start, page_len, filters):
	"""Link-query for an FG row's C/L (cut_length) field: only offer UOMs
	that are actually set up as alternates on that row's item (its Stock
	UOM, plus any special-order lengths added to the item's own UOM table) -
	see public/js/extrusion_log.js.
	"""
	item_code = (filters or {}).get("item_code")
	if not item_code:
		return []

	return frappe.db.sql(
		"""
		select uom.name
		from `tabUOM Conversion Detail` ucd
		inner join `tabUOM` uom on uom.name = ucd.uom
		where ucd.parent = %(item_code)s
		and uom.name like %(txt)s
		order by uom.name
		limit %(start)s, %(page_len)s
		""",
		{"item_code": item_code, "txt": "%{0}%".format(txt or ""), "start": start, "page_len": page_len},
	)

@frappe.whitelist()
def query_extrusion_fg_items(doctype, txt, searchfield, start, page_len, filters):
	"""Link-query for the Extrusion Log FG row's Sec No (Item) field.

	Only Mill Finish (M/F) items can be extruded. Powder Coated (P/C) items
	are deliberately left out of this picker so an operator cannot select
	one from the dropdown. Mirrors validate_extrusion_items(), which
	enforces the same rule server-side at submit.
	"""
	import re

	is_mill_finish = re.compile(
		r"(?<![A-Za-z0-9])M/F(?![A-Za-z0-9])",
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

	names = [name for name in rows if is_mill_finish.search(name or "")]
	start = int(start or 0)
	page_len = int(page_len or 20)
	return [[name] for name in names[start : start + page_len]]
