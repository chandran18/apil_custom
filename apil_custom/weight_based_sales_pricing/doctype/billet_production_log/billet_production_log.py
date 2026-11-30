import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


DEFAULTS = {
    "billet_item": "Al-Billets",
    "billet_bom": "BOM-Al-Billets-006",
    "furnace_warehouse": "Furnace - Ap",
    "consumables_warehouse": "Stores - Ap",
    "billet_target_warehouse": "Extrusion Mill Finish - Ap",
    "byproduct_warehouse": "Furnace - Ap",
}


BYPRODUCT_RATE = 5.0


# Display order deliberately follows the existing ALU
# Manufacture Stock Entry style.
STANDARD_ROWS = [
    {
        "item_code": "Dross",
        "movement_type": "By-product",
        "warehouse_type": "byproduct",
        "include_in_metal_balance": 0,
    },
    {
        "item_code": "Iron",
        "movement_type": "By-product",
        "warehouse_type": "byproduct",
        "include_in_metal_balance": 0,
    },
    {
        "item_code": "chips",
        "movement_type": "By-product",
        "warehouse_type": "byproduct",
        "include_in_metal_balance": 0,
    },

    {
        "item_code": "Al-Scrap",
        "movement_type": "Consume",
        "warehouse_type": "furnace",
        "include_in_metal_balance": 1,
    },
    {
        "item_code": "AL- Ingots",
        "movement_type": "Consume",
        "warehouse_type": "furnace",
        "include_in_metal_balance": 1,
    },

    {
        "item_code": "LM/6",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 1,
    },
    {
        "item_code": "K- Master Alloy Si 14%",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 1,
    },
    {
        "item_code": "MG",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 1,
    },
    {
        "item_code": "SI",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 1,
    },

    {
        "item_code": "HFO",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 0,
    },
    {
        "item_code": "CF-11",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 0,
    },
    {
        "item_code": "CF-05",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 0,
    },
    {
        "item_code": "GR Tablets",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 0,
    },
    {
        "item_code": "TI/BO",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 0,
    },
    {
        "item_code": "F-Filter",
        "movement_type": "Consume",
        "warehouse_type": "stores",
        "include_in_metal_balance": 0,
    },

    {
        "item_code": "Al-Billets",
        "movement_type": "Finished Output",
        "warehouse_type": "billet_output",
        "include_in_metal_balance": 0,
    },
]


STANDARD_BY_ITEM = {
    row["item_code"]: row
    for row in STANDARD_ROWS
}



# ALU_BILLET_STOCKED_ALLOY_V1
def _alu_billet_material_code(item_code):
    if (
        getattr(frappe.local, "site", None)
        == "erp.aluproductindustries.com"
        and item_code == "TI/BO"
    ):
        return "K-Master Alloy Tib"
    return item_code


def _alu_billet_standard_rows():
    return [
        dict(spec, item_code=_alu_billet_material_code(spec["item_code"]))
        for spec in STANDARD_ROWS
    ]


def _alu_billet_standard_spec(item_code):
    for spec in _alu_billet_standard_rows():
        if spec["item_code"] == item_code:
            return spec
    return STANDARD_BY_ITEM.get(item_code)

def _setting(fieldname, fallback):
    try:
        meta = frappe.get_meta("APIL Settings")

        if meta.has_field(fieldname):
            value = frappe.db.get_single_value(
                "APIL Settings",
                fieldname,
            )

            if value:
                return value

    except Exception:
        pass

    return fallback


def get_defaults():
    return {
        "billet_item": _setting(
            "default_billet_item",
            DEFAULTS["billet_item"],
        ),
        "billet_bom": _setting(
            "default_billet_bom",
            DEFAULTS["billet_bom"],
        ),
        "furnace_warehouse": _setting(
            "default_billet_furnace_warehouse",
            DEFAULTS["furnace_warehouse"],
        ),
        "consumables_warehouse": _setting(
            "default_billet_consumables_warehouse",
            DEFAULTS["consumables_warehouse"],
        ),
        "billet_target_warehouse": _setting(
            "default_billet_target_warehouse",
            DEFAULTS["billet_target_warehouse"],
        ),
        "byproduct_warehouse": _setting(
            "default_billet_byproduct_warehouse",
            DEFAULTS["byproduct_warehouse"],
        ),
    }


def _default_company():
    return (
        frappe.defaults.get_user_default("Company")
        or frappe.db.get_single_value(
            "Global Defaults",
            "default_company",
        )
        or "Alu Products Industries Ltd"
    )


def _resolve_bom(item_code, preferred=None):
    if preferred and frappe.db.exists(
        "BOM",
        preferred,
    ):
        bom = frappe.db.get_value(
            "BOM",
            preferred,
            [
                "name",
                "item",
                "is_active",
                "docstatus",
            ],
            as_dict=True,
        )

        if (
            bom
            and bom.item == item_code
            and bom.docstatus == 1
            and bom.is_active
        ):
            return bom.name

    return frappe.db.get_value(
        "BOM",
        {
            "item": item_code,
            "docstatus": 1,
            "is_active": 1,
            "is_default": 1,
        },
        "name",
    )


def _bom_material_map(bom):
    result = {}

    if not bom:
        return result

    for row in frappe.get_all(
        "BOM Item",
        filters={
            "parent": bom,
        },
        fields=[
            "item_code",
            "qty",
            "uom",
            "stock_qty",
            "stock_uom",
        ],
        order_by="idx asc",
    ):
        result[_alu_billet_material_code(row.item_code)] = {
            "qty": flt(
                row.stock_qty
                or row.qty
            ),
            "uom": (
                row.stock_uom
                or row.uom
            ),
        }

    return result


def _item_info(item_code):
    item = frappe.db.get_value(
        "Item",
        item_code,
        [
            "item_name",
            "stock_uom",
            "disabled",
        ],
        as_dict=True,
    )

    if not item:
        frappe.throw(
            _("Item {0} does not exist.").format(
                item_code
            )
        )

    if item.disabled:
        frappe.throw(
            _("Item {0} is disabled.").format(
                item_code
            )
        )

    return item


def _bin_info(item_code, warehouse):
    if not item_code or not warehouse:
        return {
            "actual_qty": 0,
            "valuation_rate": 0,
        }

    row = frappe.db.get_value(
        "Bin",
        {
            "item_code": item_code,
            "warehouse": warehouse,
        },
        [
            "actual_qty",
            "valuation_rate",
        ],
        as_dict=True,
    )

    if not row:
        return {
            "actual_qty": 0,
            "valuation_rate": 0,
        }

    return {
        "actual_qty": flt(
            row.actual_qty
        ),
        "valuation_rate": flt(
            row.valuation_rate
        ),
    }


def _warehouse_pair(
    spec,
    furnace_warehouse,
    consumables_warehouse,
    billet_target_warehouse,
    byproduct_warehouse,
):
    movement = spec["movement_type"]
    warehouse_type = spec["warehouse_type"]

    source = None
    target = None

    if movement == "Consume":
        if warehouse_type == "furnace":
            source = furnace_warehouse
        else:
            source = consumables_warehouse

    elif movement == "By-product":
        target = byproduct_warehouse

    elif movement == "Finished Output":
        target = billet_target_warehouse

    return source, target


def _row_payload(
    spec,
    bom_map,
    furnace_warehouse,
    consumables_warehouse,
    billet_target_warehouse,
    byproduct_warehouse,
):
    item_code = spec["item_code"]

    item = _item_info(
        item_code
    )

    source, target = _warehouse_pair(
        spec,
        furnace_warehouse,
        consumables_warehouse,
        billet_target_warehouse,
        byproduct_warehouse,
    )

    bin_data = _bin_info(
        item_code,
        source or target,
    )

    bom_row = (
        bom_map.get(item_code)
        or {}
    )

    if spec["movement_type"] == "By-product":
        basic_rate = BYPRODUCT_RATE

    elif spec["movement_type"] == "Consume":
        basic_rate = flt(
            bin_data["valuation_rate"]
        )

    else:
        basic_rate = 0

    return {
        "source_warehouse": source,
        "target_warehouse": target,
        "item_code": item_code,
        "item_name": item.item_name,
        "actual_qty": 0,
        "qty_in_pcs": 0,
        "basic_rate": basic_rate,
        "movement_type": spec["movement_type"],
        "include_in_metal_balance":
            spec["include_in_metal_balance"],
        "uom": item.stock_uom,
        "bom_reference_qty": flt(
            bom_row.get("qty")
        ),
        "available_stock": flt(
            bin_data["actual_qty"]
        ),
    }


@frappe.whitelist()
def get_billet_form_defaults(
    billet_item=None,
    bom=None,
    company=None,
    furnace_warehouse=None,
    consumables_warehouse=None,
    billet_target_warehouse=None,
    byproduct_warehouse=None,
):
    defaults = get_defaults()

    company = (
        company
        or _default_company()
    )

    billet_item = (
        billet_item
        or defaults["billet_item"]
    )

    furnace_warehouse = (
        furnace_warehouse
        or defaults["furnace_warehouse"]
    )

    consumables_warehouse = (
        consumables_warehouse
        or defaults["consumables_warehouse"]
    )

    billet_target_warehouse = (
        billet_target_warehouse
        or defaults["billet_target_warehouse"]
    )

    byproduct_warehouse = (
        byproduct_warehouse
        or defaults["byproduct_warehouse"]
    )

    bom = _resolve_bom(
        billet_item,
        bom or defaults["billet_bom"],
    )

    bom_map = _bom_material_map(
        bom
    )

    rows = []

    for spec in _alu_billet_standard_rows():
        rows.append(
            _row_payload(
                spec,
                bom_map,
                furnace_warehouse,
                consumables_warehouse,
                billet_target_warehouse,
                byproduct_warehouse,
            )
        )

    return {
        "company": company,
        "billet_item": billet_item,
        "bom": bom,
        "furnace_warehouse":
            furnace_warehouse,
        "consumables_warehouse":
            consumables_warehouse,
        "billet_target_warehouse":
            billet_target_warehouse,
        "byproduct_warehouse":
            byproduct_warehouse,
        "materials": rows,
    }


@frappe.whitelist()
def get_material_row_defaults(
    item_code,
    company=None,
    furnace_warehouse=None,
    consumables_warehouse=None,
    billet_target_warehouse=None,
    byproduct_warehouse=None,
    bom=None,
):
    defaults = get_defaults()

    furnace_warehouse = (
        furnace_warehouse
        or defaults["furnace_warehouse"]
    )

    consumables_warehouse = (
        consumables_warehouse
        or defaults["consumables_warehouse"]
    )

    billet_target_warehouse = (
        billet_target_warehouse
        or defaults["billet_target_warehouse"]
    )

    byproduct_warehouse = (
        byproduct_warehouse
        or defaults["byproduct_warehouse"]
    )

    spec = _alu_billet_standard_spec(
        item_code
    )

    if not spec:
        frappe.throw(
            _(
                "Item {0} is not configured as a standard Billet Production item."
            ).format(
                item_code
            )
        )

    bom_map = _bom_material_map(
        bom
    )

    return _row_payload(
        spec,
        bom_map,
        furnace_warehouse,
        consumables_warehouse,
        billet_target_warehouse,
        byproduct_warehouse,
    )


def ensure_billet_settings():
    defaults = {
        "default_billet_item":
            DEFAULTS["billet_item"],

        "default_billet_bom":
            DEFAULTS["billet_bom"],

        "default_billet_furnace_warehouse":
            DEFAULTS["furnace_warehouse"],

        "default_billet_consumables_warehouse":
            DEFAULTS["consumables_warehouse"],

        "default_billet_target_warehouse":
            DEFAULTS["billet_target_warehouse"],

        "default_billet_byproduct_warehouse":
            DEFAULTS["byproduct_warehouse"],
    }

    meta = frappe.get_meta(
        "APIL Settings"
    )

    saved = {}

    for fieldname, value in defaults.items():

        if not meta.has_field(
            fieldname
        ):
            continue

        current = (
            frappe.db.get_single_value(
                "APIL Settings",
                fieldname,
            )
        )

        if not current:
            frappe.db.set_single_value(
                "APIL Settings",
                fieldname,
                value,
            )

            current = value

        saved[fieldname] = current

    frappe.db.commit()

    return saved


class BilletProductionLog(Document):

    def validate(self):
        self._set_defaults()

        if not self.materials:
            self._load_standard_rows()

        self._sync_rows()
        self._calculate_interface()
        self._validate_values()

    def before_submit(self):
        self._set_defaults()
        self._sync_rows()
        self._calculate_interface()
        self._validate_values()

        if flt(
            self.billet_output_kg
        ) <= 0:
            frappe.throw(
                _(
                    "Enter the Al-Billets output quantity before submitting."
                )
            )

        if not any(
            row.movement_type == "Consume"
            and flt(row.actual_qty) > 0
            for row in self.materials
        ):
            frappe.throw(
                _(
                    "Enter at least one consumed material quantity."
                )
            )

        if flt(
            self.burning_loss_kg
        ) < -0.01:
            frappe.throw(
                _(
                    "Output exceeds metal input by {0} Kg. "
                    "Check the billet and by-product quantities."
                ).format(
                    abs(
                        round(
                            flt(
                                self.burning_loss_kg
                            ),
                            4,
                        )
                    )
                ),
                title=_(
                    "Invalid Process Balance"
                ),
            )

        shortages = (
            self._stock_shortages()
        )

        if shortages:
            frappe.msgprint(
                "<b>Stock availability warning</b><br><br>"
                + "<br>".join(
                    shortages
                )
                + "<br><br>The Manufacture Stock Entry will remain Draft.",
                title=_(
                    "Material Stock Warning"
                ),
                indicator="orange",
            )

    def on_submit(self):
        if self.stock_entry:
            frappe.throw(
                _(
                    "Stock Entry {0} is already linked."
                ).format(
                    self.stock_entry
                )
            )

        stock_entry = (
            self._build_stock_entry()
        )

        stock_entry.insert(
            ignore_permissions=True
        )

        self.stock_entry = (
            stock_entry.name
        )

        frappe.db.set_value(
            self.doctype,
            self.name,
            "stock_entry",
            stock_entry.name,
            update_modified=False,
        )

        frappe.msgprint(
            _(
                "Draft Manufacture Stock Entry <b>{0}</b> created."
            ).format(
                stock_entry.name
            ),
            title=_(
                "Manufacture Stock Entry Created"
            ),
            indicator="blue",
        )

    def before_cancel(self):
        if not self.stock_entry:
            return

        stock_entry_name = (
            self.stock_entry
        )

        self.stock_entry = None

        frappe.db.set_value(
            self.doctype,
            self.name,
            "stock_entry",
            None,
            update_modified=False,
        )

        if not frappe.db.exists(
            "Stock Entry",
            stock_entry_name,
        ):
            return

        stock_entry = frappe.get_doc(
            "Stock Entry",
            stock_entry_name,
        )

        if stock_entry.docstatus == 1:
            stock_entry.cancel()

        elif stock_entry.docstatus == 0:
            frappe.delete_doc(
                "Stock Entry",
                stock_entry_name,
                ignore_permissions=True,
            )

    def _set_defaults(self):
        defaults = get_defaults()

        if not self.company:
            self.company = (
                _default_company()
            )

        if not self.billet_item:
            self.billet_item = (
                defaults["billet_item"]
            )

        if not self.furnace_warehouse:
            self.furnace_warehouse = (
                defaults[
                    "furnace_warehouse"
                ]
            )

        if not self.consumables_warehouse:
            self.consumables_warehouse = (
                defaults[
                    "consumables_warehouse"
                ]
            )

        if not self.billet_target_warehouse:
            self.billet_target_warehouse = (
                defaults[
                    "billet_target_warehouse"
                ]
            )

        if not self.byproduct_warehouse:
            self.byproduct_warehouse = (
                defaults[
                    "byproduct_warehouse"
                ]
            )

        self.bom = _resolve_bom(
            self.billet_item,
            (
                self.bom
                or defaults["billet_bom"]
            ),
        )

        if not self.bom:
            frappe.throw(
                _(
                    "No active submitted BOM found for {0}."
                ).format(
                    self.billet_item
                )
            )

        self.stock_entry_type_display = (
            "Manufacture"
        )

    def _load_standard_rows(self):
        payload = (
            get_billet_form_defaults(
                billet_item=
                    self.billet_item,

                bom=self.bom,

                company=self.company,

                furnace_warehouse=
                    self.furnace_warehouse,

                consumables_warehouse=
                    self.consumables_warehouse,

                billet_target_warehouse=
                    self.billet_target_warehouse,

                byproduct_warehouse=
                    self.byproduct_warehouse,
            )
        )

        for row in payload[
            "materials"
        ]:
            self.append(
                "materials",
                row,
            )

    def _sync_rows(self):

        if (
            getattr(frappe.local, "site", None)
            == "erp.aluproductindustries.com"
            and self.company == "Alu Products Industries Ltd"
            and self.docstatus == 0
        ):
            old_rows = [
                r for r in self.materials if r.item_code == "TI/BO"
            ]
            new_rows = [
                r for r in self.materials
                if r.item_code == "K-Master Alloy Tib"
            ]
            if old_rows and (new_rows or len(old_rows) != 1):
                frappe.throw(
                    "Both alloy codes or duplicate TI/BO rows exist. "
                    "Review the material quantities before saving."
                )
            for material in old_rows:
                material.item_code = "K-Master Alloy Tib"

        bom_map = _bom_material_map(
            self.bom
        )

        for row in self.materials:

            spec = _alu_billet_standard_spec(
                row.item_code
            )

            if not spec:
                continue

            item = _item_info(
                row.item_code
            )

            row.item_name = (
                item.item_name
            )

            row.uom = (
                item.stock_uom
            )

            row.movement_type = (
                spec["movement_type"]
            )

            row.include_in_metal_balance = (
                spec[
                    "include_in_metal_balance"
                ]
            )

            source, target = (
                _warehouse_pair(
                    spec,
                    self.furnace_warehouse,
                    self.consumables_warehouse,
                    self.billet_target_warehouse,
                    self.byproduct_warehouse,
                )
            )

            row.source_warehouse = source
            row.target_warehouse = target

            bom_row = (
                bom_map.get(
                    row.item_code
                )
                or {}
            )

            row.bom_reference_qty = (
                flt(
                    bom_row.get(
                        "qty"
                    )
                )
            )

            bin_data = _bin_info(
                row.item_code,
                source or target,
            )

            row.available_stock = (
                flt(
                    bin_data[
                        "actual_qty"
                    ]
                )
            )

            if (
                row.movement_type
                == "By-product"
            ):
                row.basic_rate = (
                    BYPRODUCT_RATE
                )

            elif (
                row.movement_type
                == "Consume"
            ):
                row.basic_rate = flt(
                    bin_data[
                        "valuation_rate"
                    ]
                )

    def _calculate_interface(self):

        metal_input = 0
        byproduct_qty = 0
        outgoing_value = 0
        byproduct_value = 0

        billet_row = None

        for row in self.materials:

            qty = flt(
                row.actual_qty
            )

            rate = flt(
                row.basic_rate
            )

            if (
                row.movement_type
                == "Consume"
            ):
                outgoing_value += (
                    qty * rate
                )

                if (
                    row.include_in_metal_balance
                ):
                    metal_input += qty

            elif (
                row.movement_type
                == "By-product"
            ):
                byproduct_qty += qty

                byproduct_value += (
                    qty * rate
                )

            elif (
                row.movement_type
                == "Finished Output"
            ):
                billet_row = row

        billet_output = (
            flt(
                billet_row.actual_qty
            )
            if billet_row
            else 0
        )

        billet_pcs = (
            flt(
                billet_row.qty_in_pcs
            )
            if billet_row
            else 0
        )

        accounted_output = (
            billet_output
            + byproduct_qty
        )

        process_loss_qty = (
            metal_input
            - accounted_output
        )

        process_loss_percentage = (
            (
                process_loss_qty
                / billet_output
            )
            * 100
            if billet_output > 0
            else 0
        )

        recovery = (
            (
                billet_output
                / metal_input
            )
            * 100
            if metal_input > 0
            else 0
        )

        billet_value = max(
            outgoing_value
            - byproduct_value,
            0,
        )

        billet_rate = (
            billet_value
            / billet_output
            if billet_output > 0
            else 0
        )

        if billet_row:
            billet_row.basic_rate = (
                round(
                    billet_rate,
                    9,
                )
            )

        incoming_value = (
            byproduct_value
            + billet_value
        )

        self.billet_output_kg = (
            round(
                billet_output,
                4,
            )
        )

        self.billet_pcs = (
            billet_pcs
        )

        self.metal_input_kg = (
            round(
                metal_input,
                4,
            )
        )

        self.total_accounted_output_kg = (
            round(
                accounted_output,
                4,
            )
        )

        self.burning_loss_kg = (
            round(
                process_loss_qty,
                6,
            )
        )

        self.process_loss_percentage = (
            round(
                process_loss_percentage,
                6,
            )
        )

        self.recovery_percent = (
            round(
                recovery,
                2,
            )
        )

        self.total_outgoing_value = (
            round(
                outgoing_value,
                4,
            )
        )

        self.total_incoming_value = (
            round(
                incoming_value,
                4,
            )
        )

        self.value_difference = (
            round(
                incoming_value
                - outgoing_value,
                4,
            )
        )

    def _validate_values(self):
        for row in self.materials:

            if flt(
                row.actual_qty
            ) < 0:
                frappe.throw(
                    _(
                        "Row {0} ({1}): Qty cannot be negative."
                    ).format(
                        row.idx,
                        row.item_code,
                    )
                )

            if flt(
                row.qty_in_pcs
            ) < 0:
                frappe.throw(
                    _(
                        "Row {0} ({1}): Qty in Pcs cannot be negative."
                    ).format(
                        row.idx,
                        row.item_code,
                    )
                )

    def _stock_shortages(self):
        shortages = []

        for row in self.materials:

            if (
                row.movement_type
                != "Consume"
            ):
                continue

            qty = flt(
                row.actual_qty
            )

            if qty <= 0:
                continue

            available = flt(
                _bin_info(
                    row.item_code,
                    row.source_warehouse,
                )[
                    "actual_qty"
                ]
            )

            if qty > available:
                shortages.append(
                    "{0}: needs {1}, available {2} in {3}".format(
                        row.item_code,
                        round(
                            qty,
                            4,
                        ),
                        round(
                            available,
                            4,
                        ),
                        row.source_warehouse,
                    )
                )

        return shortages

    def _build_stock_entry(self):

        stock_entry = frappe.new_doc(
            "Stock Entry"
        )

        stock_entry.stock_entry_type = (
            "Manufacture"
        )

        stock_entry.company = (
            self.company
        )

        stock_entry.posting_date = (
            self.date
        )

        stock_entry.set_posting_time = 1

        stock_entry.bom_no = (
            self.bom
        )

        stock_entry.from_bom = 1
        stock_entry.use_multi_level_bom = 0

        stock_entry.fg_completed_qty = (
            flt(
                self.billet_output_kg
            )
        )

        if (
            self.cast_no
            and stock_entry.meta.has_field(
                "custom_tally_voucher_no"
            )
        ):
            stock_entry.custom_tally_voucher_no = (
                self.cast_no
            )

        if stock_entry.meta.has_field(
            "process_loss_qty"
        ):
            stock_entry.process_loss_qty = max(
                flt(
                    self.burning_loss_kg
                ),
                0,
            )

        if stock_entry.meta.has_field(
            "process_loss_percentage"
        ):
            stock_entry.process_loss_percentage = max(
                flt(
                    self.process_loss_percentage
                ),
                0,
            )

        stock_entry.remarks = (
            "Auto-created from Billet Production Log "
            "{0}. Tally/Cast {1}. "
            "Process Loss {2} Kg."
        ).format(
            self.name,
            self.cast_no or "",
            round(
                flt(
                    self.burning_loss_kg
                ),
                4,
            ),
        )

        # -----------------------------------------------
        # By-products first
        # -----------------------------------------------

        for row in self.materials:

            if (
                row.movement_type
                != "By-product"
                or flt(
                    row.actual_qty
                ) <= 0
            ):
                continue

            detail = stock_entry.append(
                "items",
                {
                    "item_code":
                        row.item_code,

                    "qty":
                        flt(
                            row.actual_qty
                        ),

                    "uom":
                        row.uom,

                    "t_warehouse":
                        row.target_warehouse,

                    "is_scrap_item":
                        1,

                    "basic_rate":
                        BYPRODUCT_RATE,

                    "valuation_rate":
                        BYPRODUCT_RATE,

                    "basic_amount":
                        flt(
                            row.actual_qty
                        )
                        * BYPRODUCT_RATE,

                    "amount":
                        flt(
                            row.actual_qty
                        )
                        * BYPRODUCT_RATE,
                },
            )

            if detail.meta.has_field(
                "set_basic_rate_manually"
            ):
                detail.set_basic_rate_manually = 1

        # -----------------------------------------------
        # Consumed materials
        # -----------------------------------------------

        for row in self.materials:

            if (
                row.movement_type
                != "Consume"
                or flt(
                    row.actual_qty
                ) <= 0
            ):
                continue

            stock_entry.append(
                "items",
                {
                    "item_code":
                        row.item_code,

                    "qty":
                        flt(
                            row.actual_qty
                        ),

                    "uom":
                        row.uom,

                    "s_warehouse":
                        row.source_warehouse,
                },
            )

        # -----------------------------------------------
        # Finished billet output LAST
        # -----------------------------------------------

        billet_row = next(
            (
                row
                for row in self.materials
                if (
                    row.movement_type
                    == "Finished Output"
                )
            ),
            None,
        )

        if not billet_row:
            frappe.throw(
                _(
                    "Al-Billets output row is missing."
                )
            )

        stock_entry.append(
            "items",
            {
                "item_code":
                    billet_row.item_code,

                "qty":
                    flt(
                        billet_row.actual_qty
                    ),

                "uom":
                    billet_row.uom,

                "t_warehouse":
                    billet_row.target_warehouse,

                "is_finished_item":
                    1,

                "custom_qty_in_pcs":
                    flt(
                        billet_row.qty_in_pcs
                    ),
            },
        )

        return stock_entry


@frappe.whitelist()
def normalize_draft_interface():
    """
    Convert existing draft Billet Production Logs into the
    Manufacture-style grid while preserving entered quantities.
    """

    updated = []

    drafts = frappe.get_all(
        "Billet Production Log",
        filters={
            "docstatus": 0,
        },
        pluck="name",
    )

    for name in drafts:

        doc = frappe.get_doc(
            "Billet Production Log",
            name,
        )

        existing = {}

        for row in doc.materials:

            existing[
                _alu_billet_material_code(row.item_code)
            ] = {
                "actual_qty":
                    flt(
                        row.actual_qty
                    ),

                "qty_in_pcs":
                    flt(
                        row.get(
                            "qty_in_pcs"
                        )
                    ),

                "remarks":
                    row.remarks,
            }

        # Preserve old parent billet output fields.
        existing.setdefault(
            "Al-Billets",
            {
                "actual_qty":
                    flt(
                        doc.billet_output_kg
                    ),

                "qty_in_pcs":
                    flt(
                        doc.billet_pcs
                    ),

                "remarks":
                    None,
            },
        )

        doc.set(
            "materials",
            [],
        )

        doc._set_defaults()

        bom_map = _bom_material_map(
            doc.bom
        )

        for spec in _alu_billet_standard_rows():

            payload = _row_payload(
                spec,
                bom_map,
                doc.furnace_warehouse,
                doc.consumables_warehouse,
                doc.billet_target_warehouse,
                doc.byproduct_warehouse,
            )

            old = existing.get(
                spec["item_code"],
                {},
            )

            payload[
                "actual_qty"
            ] = flt(
                old.get(
                    "actual_qty"
                )
            )

            payload[
                "qty_in_pcs"
            ] = flt(
                old.get(
                    "qty_in_pcs"
                )
            )

            payload[
                "remarks"
            ] = old.get(
                "remarks"
            )

            doc.append(
                "materials",
                payload,
            )

        doc.save(
            ignore_permissions=True
        )

        updated.append(
            doc.name
        )

    frappe.db.commit()

    return updated
