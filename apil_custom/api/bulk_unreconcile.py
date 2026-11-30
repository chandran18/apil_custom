import json

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.unreconcile_payment.unreconcile_payment import (
    get_linked_payments_for_doc,
)


CRYSTAL_SITE = "erp.crystalwatertanks.co.ke"
MAX_BATCH_SIZE = 100


def _check_site():
    """
    This customization is intentionally restricted to Crystal.
    """
    if frappe.local.site != CRYSTAL_SITE:
        frappe.throw(
            _("Bulk Unreconcile is only enabled on the Crystal site.")
        )


def _check_permissions():
    """
    Respect ERPNext's native permissions for Unreconcile Payment.
    """
    if not frappe.has_permission(
        "Unreconcile Payment",
        ptype="create",
    ):
        frappe.throw(
            _("You do not have permission to create Unreconcile Payment documents.")
        )

    if not frappe.has_permission(
        "Unreconcile Payment",
        ptype="submit",
    ):
        frappe.throw(
            _("You do not have permission to submit Unreconcile Payment documents.")
        )


def _parse_payment_entries(payment_entries):
    if isinstance(payment_entries, str):
        payment_entries = json.loads(payment_entries)

    if not isinstance(payment_entries, list):
        frappe.throw(_("Payment Entries must be supplied as a list."))

    # Support either:
    # ["ACC-PAY-2026-00001", ...]
    #
    # or:
    # [{"name": "ACC-PAY-2026-00001"}, ...]
    names = []

    for row in payment_entries:
        if isinstance(row, str):
            name = row
        elif isinstance(row, dict):
            name = row.get("name")
        else:
            name = None

        if name and name not in names:
            names.append(name)

    if not names:
        frappe.throw(_("Please select at least one Payment Entry."))

    if len(names) > MAX_BATCH_SIZE:
        frappe.throw(
            _(
                "A maximum of {0} Payment Entries can be processed at once."
            ).format(MAX_BATCH_SIZE)
        )

    return names


def _get_allocations(payment_entry):
    return get_linked_payments_for_doc(
        company=payment_entry.company,
        doctype="Payment Entry",
        docname=payment_entry.name,
    ) or []


@frappe.whitelist()
def preview(payment_entries):
    """
    Return a preview before the user confirms the bulk operation.
    """
    _check_site()
    _check_permissions()

    names = _parse_payment_entries(payment_entries)

    rows = []
    total_allocations = 0
    total_allocated_amount = 0

    for name in names:
        if not frappe.db.exists("Payment Entry", name):
            rows.append(
                {
                    "payment_entry": name,
                    "status": "Missing",
                    "allocation_count": 0,
                    "allocated_amount": 0,
                }
            )
            continue

        pe = frappe.get_doc("Payment Entry", name)
        pe.check_permission("read")

        if pe.docstatus != 1:
            rows.append(
                {
                    "payment_entry": name,
                    "status": "Not Submitted",
                    "allocation_count": 0,
                    "allocated_amount": 0,
                }
            )
            continue

        allocations = _get_allocations(pe)

        allocation_count = len(allocations)

        allocated_amount = sum(
            flt(row.get("allocated_amount"))
            for row in allocations
        )

        total_allocations += allocation_count
        total_allocated_amount += allocated_amount

        rows.append(
            {
                "payment_entry": pe.name,
                "company": pe.company,
                "party_type": pe.party_type,
                "party": pe.party,
                "posting_date": pe.posting_date,
                "paid_amount": pe.paid_amount,
                "received_amount": pe.received_amount,
                "allocation_count": allocation_count,
                "allocated_amount": allocated_amount,
                "status": (
                    "Ready"
                    if allocation_count
                    else "No Reconciled Allocations"
                ),
            }
        )

    return {
        "selected_count": len(names),
        "total_allocations": total_allocations,
        "total_allocated_amount": total_allocated_amount,
        "rows": rows,
    }


@frappe.whitelist()
def bulk_unreconcile(payment_entries):
    """
    Completely unreconcile the current allocations of each selected
    submitted Payment Entry using ERPNext's native Unreconcile Payment
    document.

    Each Payment Entry is handled independently.

    A failure on one voucher is rolled back to its savepoint and does
    not corrupt or partially process that voucher.
    """
    _check_site()
    _check_permissions()

    names = _parse_payment_entries(payment_entries)

    results = {
        "success": [],
        "skipped": [],
        "failed": [],
    }

    for index, name in enumerate(names, start=1):
        savepoint = f"bulk_unreconcile_{index}"

        frappe.db.savepoint(savepoint)

        try:
            if not frappe.db.exists("Payment Entry", name):
                results["failed"].append(
                    {
                        "payment_entry": name,
                        "reason": "Payment Entry does not exist.",
                    }
                )
                continue

            pe = frappe.get_doc("Payment Entry", name)

            pe.check_permission("read")

            if pe.docstatus != 1:
                results["skipped"].append(
                    {
                        "payment_entry": name,
                        "reason": "Payment Entry is not submitted.",
                    }
                )
                continue

            allocations = _get_allocations(pe)

            if not allocations:
                results["skipped"].append(
                    {
                        "payment_entry": name,
                        "reason": "No reconciled allocations were found.",
                    }
                )
                continue

            unreconcile = frappe.new_doc("Unreconcile Payment")

            unreconcile.company = pe.company
            unreconcile.voucher_type = "Payment Entry"
            unreconcile.voucher_no = pe.name

            # Uses the native ERPNext method shown in your version.
            unreconcile.add_references()

            if not unreconcile.allocations:
                results["skipped"].append(
                    {
                        "payment_entry": name,
                        "reason": "No allocations remained to unreconcile.",
                    }
                )
                continue

            allocation_count = len(unreconcile.allocations)

            references = [
                {
                    "doctype": row.reference_doctype,
                    "name": row.reference_name,
                    "amount": flt(row.allocated_amount),
                }
                for row in unreconcile.allocations
            ]

            unreconcile.insert()
            unreconcile.submit()

            results["success"].append(
                {
                    "payment_entry": pe.name,
                    "unreconcile_document": unreconcile.name,
                    "allocation_count": allocation_count,
                    "references": references,
                }
            )

        except Exception:
            frappe.db.rollback(save_point=savepoint)

            error = frappe.get_traceback()

            frappe.log_error(
                title=f"Bulk Unreconcile Failed: {name}",
                message=error,
            )

            results["failed"].append(
                {
                    "payment_entry": name,
                    "reason": str(frappe.get_last_message() or "Unreconciliation failed."),
                }
            )

    return {
        "processed": len(names),
        "success_count": len(results["success"]),
        "skipped_count": len(results["skipped"]),
        "failed_count": len(results["failed"]),
        **results,
    }
