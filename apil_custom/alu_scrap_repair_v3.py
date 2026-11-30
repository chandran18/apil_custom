"""V3 extrusion valuation repair preparation.

Read-only planning and eligibility checks.
Does not modify Stock Ledger Entries, Stock Entries, or GL Entries.
"""

import frappe
from apil_custom import alu_scrap_repair_v2 as v2


def plan():
    v2._site()

    candidates = v2._candidates()
    tracker = v2._read()

    pending = []
    resolved = []
    review = []

    for row in candidates:
        voucher = row.voucher
        state = tracker.get(voucher, {}).get("status", "not_audited")

        if state == "pending":
            pending.append(voucher)
        elif state in v2.DONE:
            resolved.append(voucher)
        else:
            review.append((voucher, state))

    print("V3 REPAIR PLAN")
    print("==============================")
    print("Eligible transactions:", len(candidates))
    print("Resolved:", len(resolved))
    print("Pending:", len(pending))
    print("Require review:", len(review))

    if pending:
        print("First pending:", pending[0])
        print("Last pending:", pending[-1])

    if review:
        print("Review examples:", review[:10])

    return {
        "eligible": len(candidates),
        "resolved": len(resolved),
        "pending": len(pending),
        "review": len(review),
    }


def repair_one(voucher=None):
    """Run one standard ERPNext transaction valuation repost.

    This does not recreate stock ledgers. It is a controlled diagnostic
    for whether existing SLEs can be repaired through standard reposting.
    """
    from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost

    v2._site()

    if not voucher:
        raise ValueError("Specify an eligible pending voucher")

    tracker = v2._read()
    if voucher not in tracker or tracker[voucher]["status"] != "pending":
        raise ValueError("Voucher is not pending in V2 tracker")

    doc = frappe.get_doc("Stock Entry", voucher)

    if (
        doc.docstatus != 1
        or doc.company != v2.COMPANY
        or not doc._is_extrusion_manufacture()
    ):
        raise ValueError("Voucher failed eligibility checks")

    existing = v2._reposts(voucher)
    if existing:
        raise RuntimeError("Existing repost requires review: " + str(existing))

    before = v2._rates(voucher)

    print("VOUCHER:", voucher)
    print("BEFORE:", before, flush=True)

    # Existing scrap SLEs have recalculate_rate=0.
    # A normal repost cannot be assumed to repair them.
    # Do not create a repost until that prerequisite is addressed.
    if not before[3]:
        print(
            "BLOCKED: Existing Al-Scrap SLE lacks recalculate_rate=1. "
            "Standard repost alone cannot be relied on to repair it.",
            flush=True,
        )
        return {"voucher": voucher, "status": "blocked", "reason": before[4]}

    raise RuntimeError(
        "No production repost launched: consolidated stock/GL "
        "dependency handling has not been validated."
    )


def classify():
    """Read-only classification of pending manufacturing transactions."""
    v2._site()

    tracker = v2._read()
    candidates = v2._candidates()

    correct_rate = []
    incorrect_rate = []
    errors = []

    for row in candidates:
        voucher = row.voucher

        if tracker.get(voucher, {}).get("status") != "pending":
            continue

        try:
            billet, scrap, qty, flag, reason = v2._rates(voucher)

            if billet is None or scrap is None:
                errors.append((voucher, reason))
            elif abs(billet - scrap) <= 0.01:
                correct_rate.append(voucher)
            else:
                incorrect_rate.append(voucher)

        except Exception as exc:
            errors.append((voucher, str(exc)))

    print("V3 CLASSIFICATION")
    print("==============================")
    print("Rates already correct:", len(correct_rate))
    print("Rates incorrect:", len(incorrect_rate))
    print("Errors:", len(errors))
    print("Incorrect examples:", incorrect_rate[:10])
    print("Error examples:", errors[:10])

    return {
        "correct_rate": len(correct_rate),
        "incorrect_rate": len(incorrect_rate),
        "errors": len(errors),
    }


def repair_matching_rates(limit=155):
    """Repair missing scrap recalculation flags where rates already match."""
    import time

    v2._site()
    limit = int(limit)

    if not 1 <= limit <= 155:
        raise ValueError("limit must be between 1 and 155")

    repaired = 0

    with v2._lock():
        data = v2._read()

        if not data:
            raise RuntimeError("V2 tracker missing")

        active = frappe.db.sql("""
            SELECT name
            FROM `tabRepost Item Valuation`
            WHERE status IN ('Queued', 'In Progress')
            LIMIT 1
        """, as_dict=True)

        if active:
            raise RuntimeError("Active valuation repost detected; stop")

        for row in v2._candidates():
            if repaired >= limit:
                break

            voucher = row.voucher

            if data.get(voucher, {}).get("status") != "pending":
                continue

            try:
                doc = frappe.get_doc("Stock Entry", voucher)

                if (
                    doc.docstatus != 1
                    or doc.company != v2.COMPANY
                    or not doc._is_extrusion_manufacture()
                ):
                    raise RuntimeError("Eligibility check failed")

                billet, scrap, qty, flag, reason = v2._rates(voucher)

                if billet is None or scrap is None:
                    raise RuntimeError(reason)

                if abs(billet - scrap) > 0.01:
                    continue

                if flag:
                    continue

                if v2._reposts(voucher):
                    raise RuntimeError("Existing repost requires review")

                rows = frappe.db.sql("""
                    SELECT name
                    FROM `tabStock Ledger Entry`
                    WHERE voucher_type = 'Stock Entry'
                      AND voucher_no = %s
                      AND item_code = 'Al-Scrap'
                      AND actual_qty > 0
                      AND is_cancelled = 0
                """, voucher, as_dict=True)

                if len(rows) != 1:
                    raise RuntimeError(
                        "Expected exactly one active Al-Scrap receipt"
                    )

                # Only change the recalculation flag.
                frappe.db.set_value(
                    "Stock Ledger Entry",
                    rows[0].name,
                    "recalculate_rate",
                    1,
                    update_modified=False,
                )

                billet2, scrap2, qty2, flag2, reason2 = v2._rates(voucher)

                if reason2:
                    raise RuntimeError(
                        "Post-update verification failed: " + reason2
                    )

                if abs(billet2 - billet) > 0.000001:
                    raise RuntimeError("Billet rate unexpectedly changed")

                if abs(scrap2 - scrap) > 0.000001:
                    raise RuntimeError("Scrap rate unexpectedly changed")

                frappe.db.commit()

                v2._update(
                    data,
                    voucher,
                    status="already_correct",
                    billet_fifo_rate=billet2,
                    scrap_incoming_rate=scrap2,
                    scrap_qty=qty2,
                    reason="",
                )

                repaired += 1

                print(
                    "REPAIRED",
                    repaired,
                    voucher,
                    "rate",
                    scrap2,
                    flush=True,
                )

            except Exception as exc:
                frappe.db.rollback()
                print(
                    "STOP FAILURE:",
                    voucher,
                    repr(exc),
                    flush=True,
                )
                raise

    print("TOTAL FLAG REPAIRS:", repaired, flush=True)
    return repaired
