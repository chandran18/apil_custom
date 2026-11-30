
import frappe

SITES = {"erp.aluproductindustries.com", "alu.localhost"}
COMPANY = "Alu Products Industries Ltd"
TABLES = ("entries", "round_batches")


def enabled(doc):
    return (
        frappe.local.site in SITES
        and doc.get("company") == COMPANY
    )


def linked_entries(log):
    names = {
        row.stock_entry
        for table in TABLES
        for row in log.get(table) or []
        if row.get("stock_entry")
    }
    names.update(frappe.get_all(
        "Stock Entry",
        filters={"custom_powder_coat_log": log.name},
        pluck="name",
        limit_page_length=0,
    ))
    result = []
    for name in sorted(names):
        entry = frappe.get_doc("Stock Entry", name)
        if entry.company != log.company:
            frappe.throw("Company mismatch for Stock Entry " + name)
        if entry.get("custom_powder_coat_log") not in (None, "", log.name):
            frappe.throw("Conflicting Powder Coat Log on " + name)
        result.append(entry)
    return result


def clear_rows(log, names):
    changed = False
    for table in TABLES:
        for row in log.get(table) or []:
            if row.get("stock_entry") in names:
                frappe.db.set_value(
                    row.doctype, row.name, "stock_entry", None,
                    update_modified=False,
                )
                row.stock_entry = None
                changed = True
    if changed:
        frappe.clear_document_cache(log.doctype, log.name)


def before_cancel_log(doc, method=None):
    if not enabled(doc):
        from apil_custom.powder_coat_log import before_cancel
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

    # Validate permissions before changing any links.
    for entry in entries:
        if entry.docstatus == 1:
            entry.check_permission("cancel")

    # Clear ALL duplicates and snapshot links before cancelling ANY entry.
    clear_rows(doc, {entry.name for entry in entries})

    active = getattr(frappe.local, "apil_powder_cancelling", set())
    active = set(active)
    active.add(doc.name)
    frappe.local.apil_powder_cancelling = active

    try:
        for entry in entries:
            if entry.docstatus == 1:
                entry.cancel()
    finally:
        active.remove(doc.name)
        frappe.local.apil_powder_cancelling = active


def linked_logs(entry):
    names = set()
    if entry.get("custom_powder_coat_log"):
        names.add(entry.custom_powder_coat_log)

    for child, parentfield in (
        ("Powder Coat Log Entry", "entries"),
        ("Powder Coat Round Batch", "round_batches"),
    ):
        names.update(frappe.get_all(
            child,
            filters={
                "parenttype": "Powder Coat Log",
                "parentfield": parentfield,
                "stock_entry": entry.name,
            },
            pluck="parent",
            limit_page_length=0,
        ))

    logs = []
    for name in sorted(names):
        log = frappe.get_doc("Powder Coat Log", name)
        if log.company != entry.company:
            frappe.throw("Company mismatch for Powder Coat Log " + name)
        logs.append(log)
    return logs


def prepare_stock_entry(doc, method=None):
    if not enabled(doc):
        return

    logs = linked_logs(doc)
    for log in logs:
        active = getattr(frappe.local, "apil_powder_cancelling", set())
        if log.docstatus == 1 and log.name not in active:
            frappe.throw(
                "Cancel Powder Coat Log {0} first, then cancel or delete "
                "Stock Entry {1}.".format(log.name, doc.name)
            )
        if log.name not in active:
            log.check_permission("write")

    if method == "on_trash":
        reconciliation = doc.get(
            "custom_powder_capitalization_reconciliation"
        )
        if reconciliation:
            status = frappe.db.get_value(
                "Stock Reconciliation", reconciliation, "docstatus"
            )
            if status is None or status == 1:
                frappe.throw(
                    "Review capitalization reconciliation {0} before "
                    "deleting this Stock Entry.".format(reconciliation)
                )

    for log in logs:
        active = getattr(frappe.local, "apil_powder_cancelling", set())
        if log.name not in active:
            clear_rows(log, {doc.name})


def before_delete_log(doc, method=None):
    if not enabled(doc):
        return
    if doc.docstatus == 1:
        frappe.throw("Cancel this Powder Coat Log before deleting it.")

    entries = linked_entries(doc)
    for entry in entries:
        if entry.docstatus == 1:
            frappe.throw(
                "Cancel submitted Stock Entry {0} before deleting "
                "this Powder Coat Log.".format(entry.name)
            )
        entry.check_permission("write")

    # Retain the entries, removing only their link to this deleted log.
    for entry in entries:
        if entry.get("custom_powder_coat_log") == doc.name:
            frappe.db.set_value(
                "Stock Entry", entry.name,
                "custom_powder_coat_log", None,
            )
            frappe.clear_document_cache("Stock Entry", entry.name)
