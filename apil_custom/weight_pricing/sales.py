import frappe
from frappe.utils import cint, flt


APIL_LIVE_SITE = "erp.aluproductindustries.com"


def _get_base_rate_and_discount(item_code, customer):
    """Return APIL base Rate/Kg and customer PC/Non-PC discount."""

    base_rate = (
        frappe.db.get_single_value(
            "APIL Settings",
            "default_rate_per_kg",
        )
        or 0
    )

    category = frappe.db.get_value(
        "Item",
        item_code,
        "custom_pc_category",
    )

    discount_percent = 0

    if customer and category:
        discount_percent = (
            frappe.db.get_value(
                "Customer Discount Price",
                {
                    "parent": customer,
                    "category": category,
                },
                "discount_percent",
            )
            or 0
        )

    return flt(base_rate), flt(discount_percent)


def _get_price_list_rate(item_code, price_list):
    """Read the gross Item Price rate from the selected selling price list."""

    if not item_code or not price_list:
        return 0

    rate = frappe.db.get_value(
        "Item Price",
        {
            "item_code": item_code,
            "price_list": price_list,
        },
        "price_list_rate",
    )
    return flt(rate)


def _get_customer_from_document(doc):
    """Resolve Customer from selling documents."""

    if doc.doctype == "Quotation":
        # APIL catalogue pricing is customer-specific.
        # Lead quotations remain standard ERPNext quotations.
        if doc.get("quotation_to") != "Customer":
            return None

        return doc.get("party_name")

    return doc.get("customer")


def _compute_weight_pricing(
    item_code,
    customer,
    qty,
    rate_per_kg,
    actual_weight=0,
    force_catalogue_weight=False,
    base_rate_override=None,
):
    """Shared APIL Weight x Rate/Kg calculation.

    Items without Catalogue Weight remain standard ERPNext items.
    """

    qty = flt(qty)
    rate_per_kg = flt(rate_per_kg)
    actual_weight = flt(actual_weight)

    catalogue_weight_per_unit = (
        frappe.db.get_value(
            "Item",
            item_code,
            "custom_catalogue_weight",
        )
        or 0
    )

    if not catalogue_weight_per_unit:
        return None

    customer_weight_basis = (
        frappe.db.get_value(
            "Customer",
            customer,
            "custom_weight_basis",
        )
        if customer
        else None
    ) or "Catalogue Weight"

    catalogue_weight = flt(
        flt(catalogue_weight_per_unit) * qty,
        4,
    )

    # ----------------------------------------------------------
    # FINAL APIL RULE
    #
    # QUOTATION:
    #     Catalogue Weight for every Customer.
    #
    # SALES ORDER:
    #     Catalogue Weight for every Customer.
    #
    # SALES INVOICE:
    #     Continue honouring customer's Billing Weight Basis.
    # ----------------------------------------------------------
    if force_catalogue_weight:
        weight_basis = "Catalogue Weight"
        weight_used = catalogue_weight

    else:
        weight_basis = customer_weight_basis

        if weight_basis == "Actual Weight":
            weight_used = actual_weight
        else:
            weight_used = catalogue_weight

    base_rate_per_kg, discount_percent_applied = (
        _get_base_rate_and_discount(
            item_code,
            customer,
        )
    )

    # USD documents derive their base Rate/Kg from the fetched USD
    # Price List rate instead of APIL Settings.default_rate_per_kg.
    # The customer discount and weight basis below remain identical to KES.
    if base_rate_override is not None:
        base_rate_per_kg = flt(base_rate_override)

    # Preserve existing APIL commercial rule:
    #
    # If Rate/Kg is blank:
    #     Base Rate/Kg less customer PC/Non-PC discount.
    #
    # If Rate/Kg has been manually entered:
    #     Preserve that entered Rate/Kg.
    if not rate_per_kg:
        rate_per_kg = flt(
            base_rate_per_kg
            * (
                1
                - discount_percent_applied / 100
            ),
            4,
        )

    # ERPNext itself calculates Amount = Qty x Rate.
    #
    # Convert Weight x Rate/Kg into an equivalent ERPNext
    # per-piece rate so native taxes/totals continue working.
    adjusted_rate = (
        flt(
            weight_used * rate_per_kg / qty,
            4,
        )
        if qty
        else 0
    )

    return {
        "weight_basis": weight_basis,
        "catalogue_weight": catalogue_weight,
        "weight_used": weight_used,
        "rate_per_kg": rate_per_kg,
        "base_rate_per_kg": base_rate_per_kg,
        "discount_percent_applied":
            discount_percent_applied,
        "adjusted_rate": adjusted_rate,
    }


def set_weight_and_amount(doc, method=None):
    """Authoritative save-time APIL selling calculation."""

    customer = _get_customer_from_document(doc)

    # ----------------------------------------------------------
    # QUOTATION
    #
    # Only Customer quotations participate.
    # Lead quotations remain normal ERPNext quotations.
    # ----------------------------------------------------------
    if doc.doctype == "Quotation":
        if frappe.local.site != APIL_LIVE_SITE:
            return

        if not customer:
            return

        # Protect against an incomplete schema.
        meta = frappe.get_meta("Quotation Item")

        required_fields = (
            "custom_catalogue_weight",
            "custom_actual_weight",
            "custom_weight_used",
            "custom_rate_per_kg",
            "custom_base_rate_per_kg",
            "custom_discount_percent_applied",
        )

        if not all(
            meta.has_field(fieldname)
            for fieldname in required_fields
        ):
            return

    if not customer:
        return

    # Existing Sales Invoice configuration gate remains unchanged.
    if (
        doc.doctype == "Sales Invoice"
        and not frappe.db.get_single_value(
            "APIL Settings",
            "enable_weight_based_pricing",
        )
    ):
        return

    # ALL ALU customer Quotations and Sales Orders use
    # Catalogue Weight irrespective of Customer Billing Weight Basis.
    force_catalogue_weight = (
        frappe.local.site == APIL_LIVE_SITE
        and doc.doctype in (
            "Quotation",
            "Sales Order",
        )
    )

    # APIL rule: Rate/Kg on a Customer Quotation is always derived from
    # the base Rate/Kg less the customer's PC/Non-PC discount. Users must
    # not be able to override it, so ignore any value carried in the form
    # (including values sent directly through the API).
    force_derived_rate = (
        frappe.local.site == APIL_LIVE_SITE
        and doc.doctype == "Quotation"
    )

    # USD documents use the dedicated USD Price List as the gross rate,
    # then run through the same APIL weight basis and customer discount
    # pipeline as KES documents.
    usd_document = (
        frappe.local.site == APIL_LIVE_SITE
        and getattr(doc, "currency", None) == "USD"
    )

    changed = False

    for item in doc.items:
        incoming_rate = (
            0
            if force_derived_rate
            else (item.get("custom_rate_per_kg") or 0)
        )

        base_rate_override = None
        if usd_document:
            # Preliminary pass uses the same weight basis as KES:
            # catalogue weight for Quotation/Sales Order and the customer's
            # billing weight basis for Sales Invoice. The fetched USD
            # price-list rate is a gross per-piece amount, so convert it to
            # the implied USD/Kg before applying the customer discount.
            gross_result = _compute_weight_pricing(
                item.item_code,
                customer,
                item.qty,
                0,
                item.get("custom_actual_weight") or 0,
                force_catalogue_weight=force_catalogue_weight,
                base_rate_override=0,
            )
            if gross_result is None:
                continue

            weight_used = flt(gross_result["weight_used"])
            if weight_used and flt(item.qty):
                gross_rate = _get_price_list_rate(
                    item.item_code,
                    getattr(doc, "selling_price_list", None),
                )
                base_rate_override = (
                    gross_rate * flt(item.qty) / weight_used
                )

        result = _compute_weight_pricing(
            item.item_code,
            customer,
            item.qty,
            incoming_rate,
            item.get("custom_actual_weight") or 0,
            force_catalogue_weight=force_catalogue_weight,
            base_rate_override=base_rate_override,
        )

        if result is None:
            continue

        # Actual Weight validation now applies only where the document
        # genuinely uses Actual Weight - currently principally Invoice.
        if (
            result["weight_basis"] == "Actual Weight"
            and not result["weight_used"]
        ):
            frappe.throw(
                "Row #{0} ({1}): {2} is billed on "
                "Actual Weight. Please enter the Actual "
                "Weight (Kg) for this line before saving.".format(
                    item.idx,
                    item.item_code,
                    customer,
                )
            )

        if not result["rate_per_kg"]:
            frappe.throw(
                "Row #{0} ({1}): please enter Rate per Kg, "
                "or configure Default Rate per Kg in "
                "APIL Settings.".format(
                    item.idx,
                    item.item_code,
                )
            )

        item.set(
            "custom_catalogue_weight",
            result["catalogue_weight"],
        )

        item.set(
            "custom_weight_used",
            result["weight_used"],
        )

        item.set(
            "custom_rate_per_kg",
            result["rate_per_kg"],
        )

        item.set(
            "custom_base_rate_per_kg",
            result["base_rate_per_kg"],
        )

        item.set(
            "custom_discount_percent_applied",
            result["discount_percent_applied"],
        )

        item.rate = flt(
            result["adjusted_rate"],
            item.precision("rate"),
        )

        changed = True

    if changed:
        doc.calculate_taxes_and_totals()
        doc.set_total_in_words()


@frappe.whitelist()
def get_weight_amount_preview(
    item_code,
    customer,
    qty,
    rate_per_kg=0,
    actual_weight=0,
    quotation_mode=0,
    sales_order_mode=0,
    gross_rate=0,
    currency=None,
    selling_price_list=None,
):
    """Live UI preview using the authoritative server calculation."""

    quotation_mode = cint(quotation_mode)
    sales_order_mode = cint(sales_order_mode)

    force_catalogue_weight = False

    # ----------------------------------------------------------
    # FINAL ALU UI RULE
    #
    # Every customer Quotation and every Sales Order uses
    # Catalogue Weight.
    # ----------------------------------------------------------
    if (
        frappe.local.site == APIL_LIVE_SITE
        and (
            quotation_mode
            or sales_order_mode
        )
    ):
        force_catalogue_weight = True

    # Quotation custom pricing must never activate on another site.
    if (
        quotation_mode
        and frappe.local.site != APIL_LIVE_SITE
    ):
        return {
            "is_weight_item": False,
            "quotation_pricing": False,
        }

    # Quotation Rate/Kg is system-derived; never echo a client-supplied
    # value back into the form.
    if quotation_mode:
        rate_per_kg = 0

    base_rate_override = None
    if currency == "USD":
        # Always re-read the gross USD price-list rate. Using the row's
        # current rate would apply the discount again on every preview.
        gross_rate = _get_price_list_rate(
            item_code,
            selling_price_list,
        )
        gross_result = _compute_weight_pricing(
            item_code,
            customer,
            qty,
            0,
            actual_weight,
            force_catalogue_weight=force_catalogue_weight,
            base_rate_override=0,
        )
        if (
            gross_rate
            and gross_result
            and flt(gross_result["weight_used"])
            and flt(qty)
        ):
            base_rate_override = (
                flt(gross_rate) * flt(qty)
                / flt(gross_result["weight_used"])
            )

    result = _compute_weight_pricing(
        item_code,
        customer,
        qty,
        rate_per_kg,
        actual_weight,
        force_catalogue_weight=force_catalogue_weight,
        base_rate_override=base_rate_override,
    )

    if result is None:
        return {
            "is_weight_item": False,
            "quotation_pricing":
                bool(quotation_mode),
        }

    return {
        "is_weight_item": True,
        "quotation_pricing":
            bool(quotation_mode),
        "sales_order_pricing":
            bool(sales_order_mode),
        **result,
    }
