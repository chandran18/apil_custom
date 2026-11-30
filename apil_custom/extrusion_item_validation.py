
import re
import frappe
from frappe import _


def validate_extrusion_items(doc, method=None):
    if frappe.local.site != "erp.aluproductindustries.com":
        return

    if not doc.fg_items:
        frappe.throw(
            _("Add at least one finished-goods row before submitting.")
        )

    invalid_items = []

    for row in doc.fg_items:
        item_code = (row.sec_no or "").strip()

        if not item_code:
            invalid_items.append(
                "Row {0}: No finished-goods item selected".format(row.idx)
            )
            continue

        is_mill_finish = bool(
            re.search(
                r"(?<![A-Za-z0-9])M/F(?![A-Za-z0-9])",
                item_code,
                flags=re.IGNORECASE,
            )
        )

        if not is_mill_finish:
            invalid_items.append(
                "Row {0}: {1}".format(
                    row.idx,
                    frappe.utils.escape_html(item_code)
                )
            )

    if invalid_items:
        frappe.throw(
            _(
                "Only Mill Finish (M/F) items can be manufactured "
                "through Extrusion.<br><br>"
                "The following items are not permitted:<br>"
            )
            + "<br>".join(invalid_items)
            + _(
                "<br><br>Please select the corresponding M/F item "
                "before submitting."
            ),
            title=_("Invalid Extrusion Finished Goods"),
        )
