import frappe
from frappe import _


def execute(filters=None):
    filters = filters or {}

    columns = [
        {
            "label": _("Aging Log"),
            "fieldname": "aging_log",
            "fieldtype": "Link",
            "options": "Aging Log",
            "width": 155,
        },
        {
            "label": _("Load #"),
            "fieldname": "load_event",
            "fieldtype": "Int",
            "width": 70,
        },
        {
            "label": _("Counted At"),
            "fieldname": "loaded_at",
            "fieldtype": "Datetime",
            "width": 155,
        },
        {
            "label": _("Counted By"),
            "fieldname": "loaded_by",
            "fieldtype": "Link",
            "options": "User",
            "width": 170,
        },
        {
            "label": _("Extrusion Log"),
            "fieldname": "extrusion_log",
            "fieldtype": "Link",
            "options": "Extrusion Log",
            "width": 190,
        },
        {
            "label": _("Item"),
            "fieldname": "item",
            "fieldtype": "Link",
            "options": "Item",
            "width": 210,
        },
        {
            "label": _("Length"),
            "fieldname": "cut_length",
            "fieldtype": "Data",
            "width": 110,
        },
        {
            "label": _("Pieces"),
            "fieldname": "pieces",
            "fieldtype": "Int",
            "width": 80,
        },
        {
            "label": _("Weight"),
            "fieldname": "weight",
            "fieldtype": "Float",
            "width": 100,
        },
    ]

    conditions = []
    values = {}

    if filters.get("aging_log"):
        conditions.append(
            "al.name = %(aging_log)s"
        )

        values["aging_log"] = (
            filters["aging_log"]
        )

    where_clause = ""

    if conditions:
        where_clause = (
            " WHERE "
            + " AND ".join(conditions)
        )

    data = frappe.db.sql(
        """
        SELECT
            al.name AS aging_log,
            ali.load_event,
            ali.loaded_at,
            ali.loaded_by,
            ali.source_extrusion_log
                AS extrusion_log,
            ali.item,
            ali.cut_length,
            ali.loaded_pieces AS pieces,
            ali.total_weight AS weight

        FROM `tabAging Log Item` ali

        INNER JOIN `tabAging Log` al
            ON al.name = ali.parent

        {where_clause}

        ORDER BY
            ali.loaded_at DESC,
            al.name DESC,
            ali.load_event DESC,
            ali.idx ASC
        """.format(
            where_clause=where_clause
        ),
        values,
        as_dict=True,
    )

    return columns, data
