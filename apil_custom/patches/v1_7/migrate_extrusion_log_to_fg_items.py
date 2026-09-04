import frappe

# The old flat fields that used to live directly on Extrusion Log, now
# moved onto the "Extrusion Log FG Item" child table. Schema sync never
# drops a physical DB column just because a DocField was removed from the
# doctype JSON (frappe/database/schema.py's alter() is additive-only), so
# these columns are still sitting on `tabExtrusion Log` with all their old
# values intact - they're just no longer in `meta.fields`, which means
# frappe.get_doc()/the Desk form can no longer see them. Reading them here
# via raw SQL (which doesn't go through meta) is what makes that data
# reachable again, as one pre-filled FG row per historical document.
OLD_FLAT_FIELDS = [
	"die_no", "sec_no", "cavity", "batch_no_ref", "die_in", "die_out", "die_running_time",
	"is_trial_run", "total_input", "cut_length", "ok_pcs", "per_pc_weight", "output",
	"rec_percent", "output_per_hr", "remarks", "bom", "rm_item", "available_stock",
	"stock_entry", "included_in_shift_log",
]


def execute():
	if not frappe.db.table_exists("Extrusion Log FG Item"):
		return

	columns = ", ".join("el.`{0}`".format(f) for f in OLD_FLAT_FIELDS)
	rows = frappe.db.sql(
		"""
		select el.name, el.docstatus, {columns}
		from `tabExtrusion Log` el
		where not exists (
			select 1 from `tabExtrusion Log FG Item` fg where fg.parent = el.name
		)
		""".format(columns=columns),
		as_dict=True,
	)

	for row in rows:
		fg_name = frappe.generate_hash(length=10)
		values = {
			"name": fg_name,
			"owner": "Administrator",
			"creation": frappe.utils.now(),
			"modified": frappe.utils.now(),
			"modified_by": "Administrator",
			"docstatus": row.docstatus,
			"idx": 1,
			"parent": row.name,
			"parenttype": "Extrusion Log",
			"parentfield": "fg_items",
		}
		for f in OLD_FLAT_FIELDS:
			values[f] = row.get(f)

		columns_sql = ", ".join("`{0}`".format(k) for k in values.keys())
		placeholders = ", ".join(["%s"] * len(values))
		frappe.db.sql(
			"insert into `tabExtrusion Log FG Item` ({0}) values ({1})".format(columns_sql, placeholders),
			list(values.values()),
		)

	# Every historical billet implicitly belonged to "the one FG row" -
	# which, by construction above, is always FG row #1.
	frappe.db.sql("update `tabExtrusion Log Billet Charge` set fg_row_idx = 1 where fg_row_idx is null")

	frappe.db.commit()
	frappe.clear_cache(doctype="Extrusion Log")
