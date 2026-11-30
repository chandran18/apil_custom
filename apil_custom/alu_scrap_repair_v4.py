"""
ALU extrusion valuation repair V4.

Initial implementation:
- ALU site restriction
- Reuses V2 candidate selection and rate checks
- Prepares consolidated repair groups
- Refuses to mutate production data until validation is completed

No stock or GL mutations are performed by this version.
"""

import frappe

from apil_custom import alu_scrap_repair_v2 as v2

SITE = "erp.aluproductindustries.com"
COMPANY = "Alu Products Industries Ltd"
SCRAP_ITEM = "Al-Scrap"
SCRAP_WAREHOUSE = "Furnace - Ap"


def prepare():
    v2._site()

    if frappe.local.site != SITE:
        raise RuntimeError("Wrong site")

    tracker = v2._read()

    pending = []
    incorrect = []
    correct = []

    for row in v2._candidates():
        voucher = row.voucher

        if tracker.get(voucher, {}).get("status") != "pending":
            continue

        billet, scrap, qty, flag, reason = v2._rates(voucher)

        if billet is None or scrap is None:
            raise RuntimeError(
                f"Cannot classify {voucher}: {reason}"
            )

        pending.append(voucher)

        if abs(billet - scrap) <= 0.01:
            correct.append(voucher)
        else:
            incorrect.append(voucher)

    print("ALU V4 PREPARATION")
    print("==============================")
    print("Site:", frappe.local.site)
    print("Company:", COMPANY)
    print("Scrap warehouse:", SCRAP_WAREHOUSE)
    print("Pending:", len(pending))
    print("Incorrect valuations:", len(incorrect))
    print("Matching valuations:", len(correct))
    print("First incorrect:", incorrect[0] if incorrect else None)

    return {
        "site": SITE,
        "pending": len(pending),
        "incorrect": len(incorrect),
        "matching": len(correct),
    }


def run():
    raise RuntimeError(
        "V4 consolidated stock/GL mutation is not yet validated. "
        "Do not run an untested production-wide valuation repair."
    )
