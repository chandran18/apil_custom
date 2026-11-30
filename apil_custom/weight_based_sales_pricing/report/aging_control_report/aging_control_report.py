import frappe
from frappe import _
from frappe.utils import cint


GO_LIVE_DATE = "2026-10-06"


def execute(filters=None):
    columns = [
        {
            "label": _("Extrusion Log"),
            "fieldname": "extrusion_log",
            "fieldtype": "Link",
            "options": "Extrusion Log",
            "width": 190,
        },
        {
            "label": _("Date"),
            "fieldname": "date",
            "fieldtype": "Date",
            "width": 95,
        },
        {
            "label": _("Shift"),
            "fieldname": "shift",
            "fieldtype": "Data",
            "width": 70,
        },
        {
            "label": _("Item"),
            "fieldname": "item",
            "fieldtype": "Link",
            "options": "Item",
            "width": 210,
        },
        {
            "label": _("Produced"),
            "fieldname": "produced",
            "fieldtype": "Int",
            "width": 90,
        },
        {
            "label": _("Loading"),
            "fieldname": "loading",
            "fieldtype": "Int",
            "width": 90,
        },
        {
            "label": _("In Aging"),
            "fieldname": "in_progress",
            "fieldtype": "Int",
            "width": 90,
        },
        {
            "label": _("Completed"),
            "fieldname": "completed",
            "fieldtype": "Int",
            "width": 95,
        },
        {
            "label": _("Still Pending"),
            "fieldname": "pending",
            "fieldtype": "Int",
            "width": 105,
        },
        {
            "label": _("Status"),
            "fieldname": "aging_status",
            "fieldtype": "Data",
            "width": 150,
        },
    ]

    sources = frappe.db.sql(
        """
        SELECT
            el.name AS extrusion_log,
            el.date,
            el.shift,
            fg.name AS fg_row,
            fg.sec_no AS item,
            IFNULL(fg.ok_pcs, 0) AS produced

        FROM `tabExtrusion Log FG Item` fg

        INNER JOIN `tabExtrusion Log` el
            ON el.name = fg.parent
           AND fg.parenttype = 'Extrusion Log'

        WHERE el.docstatus = 1
          AND el.date >= %(go_live_date)s
          AND IFNULL(fg.ok_pcs, 0) > 0

        ORDER BY
            el.date DESC,
            el.modified DESC,
            fg.idx ASC
        """,
        {
            "go_live_date": GO_LIVE_DATE,
        },
        as_dict=True,
    )

    allocations = frappe.db.sql(
        """
        SELECT
            ali.source_extrusion_fg_row,

            SUM(
                CASE
                    WHEN al.status = 'Loading'
                    AND al.docstatus < 2
                    THEN IFNULL(
                        ali.loaded_pieces,
                        0
                    )
                    ELSE 0
                END
            ) AS loading,

            SUM(
                CASE
                    WHEN al.status =
                        'Aging In Progress'
                    AND al.docstatus < 2
                    THEN IFNULL(
                        ali.loaded_pieces,
                        0
                    )
                    ELSE 0
                END
            ) AS in_progress,

            SUM(
                CASE
                    WHEN al.status = 'Completed'
                    AND al.docstatus < 2
                    THEN IFNULL(
                        ali.loaded_pieces,
                        0
                    )
                    ELSE 0
                END
            ) AS completed

        FROM `tabAging Log Item` ali

        INNER JOIN `tabAging Log` al
            ON al.name = ali.parent

        WHERE IFNULL(
            ali.source_extrusion_fg_row,
            ''
        ) != ''

        GROUP BY
            ali.source_extrusion_fg_row
        """,
        as_dict=True,
    )

    allocation_map = {
        row.source_extrusion_fg_row:
            row

        for row in allocations
    }

    data = []

    for source in sources:
        allocation = allocation_map.get(
            source.fg_row
        )

        loading = cint(
            allocation.loading
            if allocation
            else 0
        )

        in_progress = cint(
            allocation.in_progress
            if allocation
            else 0
        )

        completed = cint(
            allocation.completed
            if allocation
            else 0
        )

        produced = cint(
            source.produced
        )

        pending = max(
            0,
            produced
            - loading
            - in_progress
            - completed,
        )

        if pending:
            status = "Pending Aging"
        elif loading:
            status = "Loading / Accumulating"
        elif in_progress:
            status = "Aging In Progress"
        else:
            status = "Aging Completed"

        data.append(
            {
                "extrusion_log":
                    source.extrusion_log,

                "date":
                    source.date,

                "shift":
                    source.shift,

                "item":
                    source.item,

                "produced":
                    produced,

                "loading":
                    loading,

                "in_progress":
                    in_progress,

                "completed":
                    completed,

                "pending":
                    pending,

                "aging_status":
                    status,
            }
        )

    return columns, data
