
import frappe

def enforce(doc, method=None):
    if frappe.local.site == "erp.aluproductindustries.com":
        if doc.customer_group == "Catalogue Weight":
            doc.custom_activate_catalogue_pricing = 1
