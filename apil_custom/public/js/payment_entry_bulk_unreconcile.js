(function () {
    const CRYSTAL_HOST = "erp.crystalwatertanks.co.ke";

    // Crystal only.
    if (window.location.hostname !== CRYSTAL_HOST) {
        return;
    }

    frappe.listview_settings["Payment Entry"] =
        frappe.listview_settings["Payment Entry"] || {};

    const existing_onload =
        frappe.listview_settings["Payment Entry"].onload;

    frappe.listview_settings["Payment Entry"].onload = function (listview) {
        if (existing_onload) {
            existing_onload(listview);
        }

        listview.page.add_actions_menu_item(
            __("Bulk Unreconcile"),
            async function () {
                const selected = listview.get_checked_items();

                if (!selected || !selected.length) {
                    frappe.msgprint({
                        title: __("Nothing Selected"),
                        message: __(
                            "Select one or more submitted Payment Entries first."
                        ),
                        indicator: "orange"
                    });
                    return;
                }

                const payment_entries = selected.map((row) => row.name);

                frappe.call({
                    method:
                        "apil_custom.api.bulk_unreconcile.preview",
                    args: {
                        payment_entries: payment_entries
                    },
                    freeze: true,
                    freeze_message: __("Checking reconciled allocations..."),
                    callback: function (r) {
                        if (!r.message) {
                            return;
                        }

                        const data = r.message;

                        const ready = (data.rows || []).filter(
                            (row) => row.status === "Ready"
                        );

                        if (!ready.length) {
                            frappe.msgprint({
                                title: __("Nothing to Unreconcile"),
                                message:
                                    __(
                                        "None of the selected Payment Entries currently have reconciled allocations."
                                    ),
                                indicator: "orange"
                            });
                            return;
                        }

                        let preview_rows = ready
                            .slice(0, 20)
                            .map((row) => {
                                return `
                                    <tr>
                                        <td>
                                            <strong>
                                                ${frappe.utils.escape_html(
                                                    row.payment_entry || ""
                                                )}
                                            </strong>
                                        </td>
                                        <td>
                                            ${frappe.utils.escape_html(
                                                row.party || ""
                                            )}
                                        </td>
                                        <td class="text-right">
                                            ${row.allocation_count || 0}
                                        </td>
                                        <td class="text-right">
                                            ${format_currency(
                                                row.allocated_amount || 0
                                            )}
                                        </td>
                                    </tr>
                                `;
                            })
                            .join("");

                        let extra = "";

                        if (ready.length > 20) {
                            extra = `
                                <p class="text-muted">
                                    ${__(
                                        "Plus {0} additional Payment Entries.",
                                        [ready.length - 20]
                                    )}
                                </p>
                            `;
                        }

                        const message = `
                            <div style="margin-bottom: 12px;">
                                <strong>
                                    ${__(
                                        "You are about to unreconcile {0} Payment Entries.",
                                        [ready.length]
                                    )}
                                </strong>
                            </div>

                            <div style="
                                padding: 10px 12px;
                                background: var(--yellow-50);
                                border-radius: 6px;
                                margin-bottom: 12px;
                            ">
                                ${__(
                                    "All current invoice/order allocations attached to the selected Payment Entries will be removed."
                                )}
                            </div>

                            <table class="table table-bordered table-sm">
                                <thead>
                                    <tr>
                                        <th>${__("Payment Entry")}</th>
                                        <th>${__("Party")}</th>
                                        <th class="text-right">
                                            ${__("Allocations")}
                                        </th>
                                        <th class="text-right">
                                            ${__("Allocated Amount")}
                                        </th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${preview_rows}
                                </tbody>
                            </table>

                            ${extra}

                            <p>
                                <strong>${__("Total allocations")}:</strong>
                                ${data.total_allocations || 0}
                            </p>

                            <p>
                                ${__(
                                    "ERPNext will create standard Unreconcile Payment documents. The Payment Entries themselves will remain submitted."
                                )}
                            </p>
                        `;

                        frappe.confirm(
                            message,
                            function () {
                                run_bulk_unreconcile(
                                    listview,
                                    payment_entries
                                );
                            },
                            function () {
                                // User cancelled.
                            }
                        );
                    }
                });
            }
        );
    };


    function run_bulk_unreconcile(listview, payment_entries) {
        frappe.call({
            method:
                "apil_custom.api.bulk_unreconcile.bulk_unreconcile",
            args: {
                payment_entries: payment_entries
            },
            freeze: true,
            freeze_message: __(
                "Unreconciling selected Payment Entries..."
            ),
            callback: function (r) {
                if (!r.message) {
                    return;
                }

                const data = r.message;

                let html = `
                    <div class="row">
                        <div class="col-sm-4">
                            <div style="
                                padding:12px;
                                border:1px solid var(--border-color);
                                border-radius:6px;
                            ">
                                <strong>${__("Successful")}</strong>
                                <div style="font-size:22px;">
                                    ${data.success_count || 0}
                                </div>
                            </div>
                        </div>

                        <div class="col-sm-4">
                            <div style="
                                padding:12px;
                                border:1px solid var(--border-color);
                                border-radius:6px;
                            ">
                                <strong>${__("Skipped")}</strong>
                                <div style="font-size:22px;">
                                    ${data.skipped_count || 0}
                                </div>
                            </div>
                        </div>

                        <div class="col-sm-4">
                            <div style="
                                padding:12px;
                                border:1px solid var(--border-color);
                                border-radius:6px;
                            ">
                                <strong>${__("Failed")}</strong>
                                <div style="font-size:22px;">
                                    ${data.failed_count || 0}
                                </div>
                            </div>
                        </div>
                    </div>
                `;

                if (data.success && data.success.length) {
                    html += `
                        <hr>
                        <h5>${__("Successfully Unreconciled")}</h5>
                        <table class="table table-bordered table-sm">
                            <thead>
                                <tr>
                                    <th>${__("Payment Entry")}</th>
                                    <th>${__("Unreconcile Document")}</th>
                                    <th>${__("Allocations")}</th>
                                </tr>
                            </thead>
                            <tbody>
                    `;

                    data.success.forEach((row) => {
                        html += `
                            <tr>
                                <td>
                                    ${frappe.utils.escape_html(
                                        row.payment_entry
                                    )}
                                </td>
                                <td>
                                    ${frappe.utils.escape_html(
                                        row.unreconcile_document
                                    )}
                                </td>
                                <td>
                                    ${row.allocation_count || 0}
                                </td>
                            </tr>
                        `;
                    });

                    html += `
                            </tbody>
                        </table>
                    `;
                }

                if (data.skipped && data.skipped.length) {
                    html += `
                        <hr>
                        <h5>${__("Skipped")}</h5>
                    `;

                    data.skipped.forEach((row) => {
                        html += `
                            <p>
                                <strong>
                                    ${frappe.utils.escape_html(
                                        row.payment_entry
                                    )}
                                </strong>
                                —
                                ${frappe.utils.escape_html(
                                    row.reason || ""
                                )}
                            </p>
                        `;
                    });
                }

                if (data.failed && data.failed.length) {
                    html += `
                        <hr>
                        <h5>${__("Failed")}</h5>
                    `;

                    data.failed.forEach((row) => {
                        html += `
                            <p>
                                <strong>
                                    ${frappe.utils.escape_html(
                                        row.payment_entry
                                    )}
                                </strong>
                                —
                                ${frappe.utils.escape_html(
                                    row.reason || ""
                                )}
                            </p>
                        `;
                    });
                }

                frappe.msgprint({
                    title: __("Bulk Unreconcile Complete"),
                    message: html,
                    wide: true,
                    indicator:
                        data.failed_count > 0 ? "orange" : "green"
                });

                listview.refresh();
            }
        });
    }
})();
