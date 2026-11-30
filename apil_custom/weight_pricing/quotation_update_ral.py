
import math
import frappe
from frappe.utils import flt
from apil_custom.weight_pricing.sales import _compute_weight_pricing


@frappe.whitelist()
def update_items(name, modified, rows):
    from erpnext.controllers.accounts_controller import update_child_qty_rate

    if frappe.local.site != "erp.aluproductindustries.com":
        frappe.throw("This update is only enabled on the ALU site.")

    # Lock the document and reject changes made from an outdated form.
    doc = frappe.get_doc("Quotation", name, for_update=True)
    doc.check_permission("write")
    if doc.docstatus != 1 or doc.quotation_to != "Customer":
        frappe.throw("A submitted Customer quotation is required.")
    if doc.company != "Alu Products Industries Ltd":
        frappe.throw("This quotation is outside the ALU company.")
    if str(doc.modified) != str(modified):
        frappe.throw("The quotation changed. Reload it and try again.")

    incoming = frappe.parse_json(rows)
    if not isinstance(incoming, list) or not incoming:
        frappe.throw("At least one item is required.")

    existing = {row.name: row for row in doc.items}
    original_names = set(existing)
    seen = set()
    updates = []
    calculations = []
    fields = (
        "custom_catalogue_weight", "custom_weight_used",
        "custom_rate_per_kg", "custom_base_rate_per_kg",
        "custom_discount_percent_applied"
    )

    for position, data in enumerate(incoming, 1):
        if not isinstance(data, dict):
            frappe.throw("Invalid item data.")

        rowname = data.get("docname")
        item_code = data.get("item_code")
        qty = flt(data.get("qty"))
        rate_kg = flt(data.get("custom_rate_per_kg"))
        standard_rate = flt(data.get("rate"))

        if not item_code or not math.isfinite(qty) or qty <= 0:
            frappe.throw(f"Row {position}: enter an item and positive quantity.")
        if not math.isfinite(rate_kg) or rate_kg < 0:
            frappe.throw(f"Row {position}: invalid Rate/kg.")
        if not math.isfinite(standard_rate) or standard_rate < 0:
            frappe.throw(f"Row {position}: invalid unit rate.")

        old = None
        if rowname:
            if rowname not in existing or rowname in seen:
                frappe.throw("Invalid or duplicate quotation item.")
            seen.add(rowname)
            old = existing[rowname]
            if old.item_code != item_code:
                frappe.throw(
                    "To replace an existing item, remove its row and add a new row."
                )


        ral = str(data.get(
            "custom_ral",
            old.get("custom_ral") if old else ""
        ) or "").strip()

        if "P/C" in item_code and not ral:
            frappe.throw(f"Row {position}: please select RAL for {item_code}.")
        if ral:
            item_name = frappe.db.get_value("Item", ral, "item_name") or ral
            if not str(item_name).upper().startswith("RAL"):
                frappe.throw(f"Row {position}: invalid RAL selection.")

        result = _compute_weight_pricing(
            item_code, doc.party_name, qty, rate_kg,
            force_catalogue_weight=True
        )
        if result and not result["rate_per_kg"]:
            frappe.throw(f"Row {position}: enter Rate/kg or configure APIL Settings.")

        uom = old.uom if old else frappe.db.get_value("Item", item_code, "stock_uom")
        conversion = old.conversion_factor if old else 1

        updates.append({
            "docname": rowname,
            "item_code": item_code,
            "qty": qty,
            "uom": uom,
            "conversion_factor": conversion,
            "rate": result["adjusted_rate"] if result else standard_rate
        })
        calculations.append((rowname, item_code, qty, result, ral))

    # Native permissions, workflow, ordered quantity/rate and total checks.
    # No commit here: the complete request remains one transaction.
    frappe.db.savepoint("apil_quotation_update")
    try:
        update_child_qty_rate(
            parent_doctype="Quotation",
            trans_items=frappe.as_json(updates),
            parent_doctype_name=name,
            child_docname="items"
        )

        updated = frappe.get_doc("Quotation", name)
        by_name = {row.name: row for row in updated.items}
        added = iter([
            row for row in updated.items if row.name not in original_names
        ])

        for rowname, item_code, qty, result, ral in calculations:
            row = by_name.get(rowname) if rowname else next(added, None)
            if row is None or row.item_code != item_code or flt(row.qty) != qty:
                frappe.throw("Updated item mapping did not match; changes cancelled.")

            row.set("custom_ral", ral)

            if result:
                # The equivalent unit rate was already checked and saved
                # by ERPNext. Now persist its matching custom pricing fields.
                expected_rate = flt(
                    result["adjusted_rate"], row.precision("rate") or 2
                )
                if flt(row.rate) != expected_rate:
                    frappe.throw("Saved rate differs from calculated pricing.")

                values = (
                    result["catalogue_weight"], result["weight_used"],
                    result["rate_per_kg"], result["base_rate_per_kg"],
                    result["discount_percent_applied"]
                )
                for fieldname, value in zip(fields, values):
                    row.set(fieldname, value)

        updated.flags.ignore_validate_update_after_submit = True
        updated.save()
        return {"name": updated.name, "total": updated.total}
    except Exception:
        frappe.db.rollback(save_point="apil_quotation_update")
        raise
