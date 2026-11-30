import frappe
from frappe import _

GPS_FIELD = "custom_gps_location"


def prevent_gps_location_change(doc, method=None):
    """
    GPS Location can be entered once.
    Once a non-empty value has been saved, it cannot be changed or cleared.
    """

    # New customer: allow initial entry
    if doc.is_new():
        return

    old_doc = doc.get_doc_before_save()

    if not old_doc:
        return

    old_value = old_doc.get(GPS_FIELD)
    new_value = doc.get(GPS_FIELD)

    old_value = (old_value or "").strip()
    new_value = (new_value or "").strip()

    # No GPS was stored before: allow first entry
    if not old_value:
        return

    # GPS already exists: it must never change
    if new_value != old_value:
        frappe.throw(
            _(
                "GPS Location has already been recorded for this customer "
                "and cannot be changed or deleted."
            ),
            title=_("GPS Location Locked")
        )
