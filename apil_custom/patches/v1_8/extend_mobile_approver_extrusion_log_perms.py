import frappe

ROLE = "APIL Mobile Approver"

# Extrusion Log previously only granted this role read+report (added in
# v1_2, purely for report access) - submitting was never the approval
# action, Shift Production Log's submit was (that's where Stock Entry
# creation used to happen, and it already granted this role the full set
# below). Now that submitting Extrusion Log itself creates the Stock
# Entries, it needs the same permission level Shift Production Log always
# had for this role.
PERMS = {"submit": 1, "write": 1, "cancel": 1, "print": 1, "share": 1, "select": 1}


def execute():
	name = frappe.db.get_value("Custom DocPerm", {"parent": "Extrusion Log", "role": ROLE})
	if not name:
		return
	frappe.db.set_value("Custom DocPerm", name, PERMS)
	frappe.clear_cache(doctype="Extrusion Log")
