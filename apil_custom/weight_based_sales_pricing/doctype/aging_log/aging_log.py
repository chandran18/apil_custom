"""APIL_PENDING_AGING_V1: one document per physical aging round."""
import hashlib
import json
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime, today
from .aging_balance import allocate, pending

SITE = "erp.aluproductindustries.com"
COMPANY = "Alu Products Industries Ltd"


def baseline_path():
    return Path(frappe.get_site_path("private", "aging_pending_baseline_v1.json"))


def load_baseline():
    path = baseline_path()
    if not path.is_file():
        frappe.throw(_("The Aging starting baseline has not been installed."))
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_site():
    if frappe.local.site != SITE:
        frappe.throw(_("This Aging process is enabled only on the ALU site."))


def sources(lock=False):
    return frappe.db.sql("""
        SELECT fg.name AS source_extrusion_fg_row,
               el.name AS source_extrusion_log,
               fg.stock_entry AS source_stock_entry,
               el.date AS source_date, el.shift AS source_shift,
               fg.sec_no AS item, fg.cut_length,
               IFNULL(fg.ok_pcs, 0) AS produced_pieces,
               IFNULL(i.custom_catalogue_weight, 0) AS weight_per_piece,
               (SELECT sed.t_warehouse
                  FROM `tabStock Entry Detail` sed
                 WHERE sed.parent = fg.stock_entry
                   AND sed.item_code = fg.sec_no
                   AND IFNULL(sed.t_warehouse, '') != ''
                   AND IFNULL(sed.s_warehouse, '') = ''
                   AND IFNULL(sed.is_scrap_item, 0) = 0
                 ORDER BY sed.idx
                 LIMIT 1) AS output_warehouse
        FROM `tabExtrusion Log FG Item` fg
        INNER JOIN `tabExtrusion Log` el ON el.name = fg.parent
             AND fg.parenttype = 'Extrusion Log'
        INNER JOIN `tabItem` i ON i.name = fg.sec_no
        WHERE el.docstatus = 1 AND el.company = %(company)s
             AND IFNULL(fg.ok_pcs, 0) > 0
        ORDER BY el.date, el.creation, fg.idx, fg.name
    """ + (" FOR UPDATE" if lock else ""), {"company": COMPANY}, as_dict=True)


def stock_availability(source_rows, lock=False):
    """Current physical stock for each item in its manufacture output warehouse."""
    result = {}
    for row in source_rows:
        warehouse = row.get("output_warehouse")
        if not warehouse:
            continue
        key = (row["item"], warehouse)
        if key in result:
            continue
        balances = frappe.db.sql(
            "SELECT actual_qty, stock_value FROM `tabBin` WHERE item_code = %s AND warehouse = %s" +
            (" FOR UPDATE" if lock else ""),
            (row["item"], warehouse),
        )
        # Bins without positive stock value have no valid valuation basis; leave them untouched.
        if balances and flt(balances[0][0]) > 0 and flt(balances[0][1]) > 0:
            result[key] = int(flt(balances[0][0]))
        else:
            result[key] = 0
    return result


def allocated(exclude=None, lock=False):
    rows = frappe.db.sql("""
        SELECT ali.source_extrusion_fg_row, ali.loaded_pieces
        FROM `tabAging Log Item` ali
        INNER JOIN `tabAging Log` al ON al.name = ali.parent
        WHERE ali.parenttype = 'Aging Log' AND ali.parentfield = 'allocations'
          AND al.docstatus < 2 AND al.company = %(company)s
          AND (%(exclude)s IS NULL OR al.name != %(exclude)s)
        ORDER BY ali.name
    """ + (" FOR UPDATE" if lock else ""),
        {"company": COMPANY, "exclude": exclude}, as_dict=True)
    result = {}
    for row in rows:
        key = row.source_extrusion_fg_row
        result[key] = result.get(key, 0) + int(row.loaded_pieces or 0)
    return result


def lock_allocation():
    """Hold the site-wide allocation lock until this transaction finishes."""
    if frappe.flags.apil_pending_aging_lock:
        return
    name = "apil-aging-" + hashlib.sha256(SITE.encode()).hexdigest()[:32]
    if frappe.db.sql("SELECT GET_LOCK(%s, 20)", (name,))[0][0] != 1:
        frappe.throw(_("Another aging round is saving. Try again shortly."))
    frappe.flags.apil_pending_aging_lock = True

    def release():
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", (name,))
        frappe.flags.apil_pending_aging_lock = False

    frappe.db.after_commit.add(release)
    frappe.db.after_rollback.add(release)


@frappe.whitelist()
def get_pending_extrusion(name=None):
    ensure_site()
    if not frappe.has_permission("Aging Log", "read"):
        frappe.throw(_("You do not have permission to view Aging Logs."), frappe.PermissionError)
    exclude = None
    if name and frappe.db.exists("Aging Log", name):
        doc = frappe.get_doc("Aging Log", name)
        doc.check_permission("read")
        if doc.docstatus == 0:
            exclude = name
    baseline = load_baseline()
    rows = sources()
    groups = pending(
        rows, baseline["produced_by_source"], allocated(exclude),
        stock_availability(rows),
    )
    return {
        "baseline_at": baseline["baseline_at"],
        "rows": [{"item": g["item"], "cut_length": g["cut_length"],
                  "pending_pieces": g["pending_pieces"], "aged_pieces": 0}
                 for g in groups],
        "total_pending_pieces": sum(g["pending_pieces"] for g in groups)
    }


class AgingLog(Document):
    def validate(self):
        ensure_site()
        if self.company != COMPANY:
            frappe.throw(_("Select Alu Products Industries Ltd."))
        if self.docstatus == 2:
            return
        if not self.is_new():
            old = self.get_doc_before_save()
            if old and old.docstatus == 1:
                frappe.throw(_("Submitted aging rounds cannot be edited. Cancel the round to release its quantities."))
        lock_allocation()
        baseline = load_baseline()
        source_rows = sources(lock=True)
        try:
            selected, plan = allocate(
                source_rows, baseline["produced_by_source"],
                allocated(self.name if not self.is_new() else None, lock=True),
                [row.as_dict() for row in self.items],
                stock_availability(source_rows, lock=True),
            )
        except ValueError as exc:
            frappe.throw(str(exc))
        previous = {}
        for row in self.items:
            previous[(row.item, row.cut_length or "")] = row
        self.set("items", [])
        for values in selected:
            old_row = previous.get((values["item"], values["cut_length"]))
            if old_row and old_row.name:
                values["name"] = old_row.name
            self.append("items", values)
        self.set("allocations", [])
        timestamp = now_datetime()
        for part in plan:
            self.append("allocations", {
                "source_extrusion_log": part["source_extrusion_log"],
                "source_extrusion_fg_row": part["source_extrusion_fg_row"],
                "source_stock_entry": part.get("source_stock_entry"),
                "source_date": part.get("source_date"),
                "source_shift": part.get("source_shift"),
                "item": part["item"], "cut_length": part.get("cut_length"),
                "weight_per_piece": part.get("weight_per_piece") or 0,
                "loaded_pieces": part["loaded_pieces"],
                "available_pieces": part["free_pieces"],
                "loaded_at": timestamp, "loaded_by": frappe.session.user,
                "load_event": 1
            })
        self.total_aged_pieces = sum(row.aged_pieces for row in self.items)
        self.status = "Completed" if self.docstatus == 1 else "Draft"
        self.baseline_at = baseline["baseline_at"]
        self.round_date = self.round_date or today()

    def before_submit(self):
        self.status = "Completed"

    def before_cancel(self):
        ensure_site()
        lock_allocation()

    def on_cancel(self):
        self.db_set("status", "Cancelled")

    def on_trash(self):
        ensure_site()
        lock_allocation()

# APIL_AGING_TRANSFER_V1 -- profile warehouse movement, non-stock gas capitalisation.
from .aging_stock_transfer import (
    on_submit as _apil_aging_transfer_on_submit,
    before_cancel_transfer as _apil_cancel_aging_transfer,
    validate_gas as _apil_validate_aging_gas,
)

_apil_aging_original_validate = AgingLog.validate
_apil_aging_original_before_cancel = AgingLog.before_cancel


def _apil_aging_validate_with_gas(self):
    _apil_aging_original_validate(self)
    _apil_validate_aging_gas(self)


def _apil_aging_before_cancel_with_transfer(self):
    _apil_aging_original_before_cancel(self)
    _apil_cancel_aging_transfer(self)


AgingLog.validate = _apil_aging_validate_with_gas
AgingLog.on_submit = _apil_aging_transfer_on_submit
AgingLog.before_cancel = _apil_aging_before_cancel_with_transfer
