import frappe


SITES = {"erp.aluproductindustries.com", "alu.localhost"}
COMPANY = "Alu Products Industries Ltd"


def enabled(doc):
    return (
        frappe.local.site in SITES
        and doc.get("company") == COMPANY
    )


def linked_entries(log):
    names = {
        row.stock_entry
        for row in log.get("fg_items") or []
        if row.get("stock_entry")
    }

    names.update(
        frappe.get_all(
            "Stock Entry",
            filters={"custom_extrusion_log": log.name},
            pluck="name",
            limit_page_length=0,
        )
    )

    result = []

    for name in sorted(names):
        entry = frappe.get_doc("Stock Entry", name)

        if entry.company != log.company:
            frappe.throw(
                "Company mismatch for Stock Entry " + name
            )

        if entry.get("custom_extrusion_log") not in (
            None, "", log.name
        ):
            frappe.throw(
                "Conflicting Extrusion Log on Stock Entry " + name
            )

        result.append(entry)

    return result


def clear_rows(log, names):
    changed = False

    for row in log.get("fg_items") or []:
        if row.get("stock_entry") in names:
            frappe.db.set_value(
                "Extrusion Log FG Item",
                row.name,
                "stock_entry",
                None,
                update_modified=False,
            )
            row.stock_entry = None
            changed = True

    if changed:
        frappe.clear_document_cache(log.doctype, log.name)


def before_cancel_log(doc, method=None):
    if not enabled(doc):
        from apil_custom.extrusion_log import before_cancel
        return before_cancel(doc, method)

    entries = linked_entries(doc)

    entries.sort(
        key=lambda entry: (
            str(entry.posting_date),
            str(entry.posting_time),
            entry.name,
        ),
        reverse=True,
    )

    for entry in entries:
        if entry.docstatus == 1:
            entry.check_permission("cancel")

    clear_rows(doc, {entry.name for entry in entries})

    active = set(
        getattr(frappe.local, "apil_extrusion_cancelling", set())
    )
    active.add(doc.name)
    frappe.local.apil_extrusion_cancelling = active

    try:
        for entry in entries:
            if entry.docstatus == 1:
                entry.cancel()
    finally:
        active.discard(doc.name)
        frappe.local.apil_extrusion_cancelling = active


def linked_logs(entry):
    names = set()

    if entry.get("custom_extrusion_log"):
        names.add(entry.custom_extrusion_log)

    names.update(
        frappe.get_all(
            "Extrusion Log FG Item",
            filters={
                "parenttype": "Extrusion Log",
                "parentfield": "fg_items",
                "stock_entry": entry.name,
            },
            pluck="parent",
            limit_page_length=0,
        )
    )

    result = []

    for name in sorted(names):
        log = frappe.get_doc("Extrusion Log", name)

        if log.company != entry.company:
            frappe.throw(
                "Company mismatch for Extrusion Log " + name
            )

        result.append(log)

    return result


def prepare_stock_entry(doc, method=None):
    if not enabled(doc):
        return

    logs = linked_logs(doc)

    active = getattr(
        frappe.local,
        "apil_extrusion_cancelling",
        set(),
    )

    for log in logs:
        if log.docstatus == 1 and log.name not in active:
            frappe.throw(
                "Cancel Extrusion Log {0} first, then cancel "
                "or delete Stock Entry {1}.".format(
                    log.name, doc.name
                )
            )

    if method == "on_trash":
        for log in logs:
            if log.docstatus == 1:
                frappe.throw(
                    "Cannot delete Stock Entry {0} while "
                    "Extrusion Log {1} is submitted.".format(
                        doc.name, log.name
                    )
                )

    for log in logs:
        if log.name not in active:
            clear_rows(log, {doc.name})


def before_delete_log(doc, method=None):
    if not enabled(doc):
        return

    if doc.docstatus == 1:
        frappe.throw(
            "Cancel this Extrusion Log before deleting it."
        )

    entries = linked_entries(doc)

    for entry in entries:
        if entry.docstatus == 1:
            frappe.throw(
                "Cancel submitted Stock Entry {0} before "
                "deleting Extrusion Log {1}.".format(
                    entry.name, doc.name
                )
            )

        entry.check_permission("write")

    for entry in entries:
        if entry.get("custom_extrusion_log") == doc.name:
            frappe.db.set_value(
                "Stock Entry",
                entry.name,
                "custom_extrusion_log",
                None,
                update_modified=False,
            )
            frappe.clear_document_cache(
                "Stock Entry", entry.name
            )
