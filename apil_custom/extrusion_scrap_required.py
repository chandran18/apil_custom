
import frappe

def enforce(doc, method=None):
    if frappe.local.site != "erp.aluproductindustries.com":
        return
    if doc.docstatus != 2:
        doc.value_scrap_at_raw_material_rate = 1
