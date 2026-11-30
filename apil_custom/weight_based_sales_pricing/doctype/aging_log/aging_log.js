// APIL_PENDING_AGING_V1
(() => {
    const method = "apil_custom.weight_based_sales_pricing.doctype.aging_log.aging_log.get_pending_extrusion";
    const key = row => JSON.stringify([row.item, row.cut_length || ""]);

    function total(frm) {
        const count = (frm.doc.items || []).reduce((n, row) => n + flt(row.aged_pieces), 0);
        frm.set_value("total_aged_pieces", count);
    }

    async function refreshPending(frm) {
        if (frm.doc.docstatus !== 0 || frm.__pending_aging_fetch) return;
        frm.__pending_aging_fetch = true;
        const documentName = frm.doc.name;
        const snapshot = JSON.stringify(frm.doc.items || []);
        try {
            const result = await frappe.call({method, args: {name: frm.is_new() ? null : frm.doc.name}});
            if (frm.doc.name !== documentName || frm.doc.docstatus !== 0 ||
                JSON.stringify(frm.doc.items || []) !== snapshot) {
                frappe.show_alert({message: __("Items changed while loading. Refresh Pending again."), indicator: "orange"});
                return;
            }
            const data = result.message || {};
            const previous = new Map((frm.doc.items || []).map(row => [key(row), row]));
            const rows = data.rows || [];
            const present = new Set(rows.map(key));
            for (const old of previous.values()) {
                if (flt(old.aged_pieces) > 0 && !present.has(key(old))) {
                    rows.push({item: old.item, cut_length: old.cut_length,
                               pending_pieces: 0, aged_pieces: old.aged_pieces});
                }
            }
            frm.clear_table("items");
            for (const value of rows) {
                const old = previous.get(key(value));
                const row = frm.add_child("items");
                row.item = value.item;
                row.cut_length = value.cut_length || "";
                row.pending_pieces = value.pending_pieces;
                row.aged_pieces = old ? old.aged_pieces : 0;
            }
            frm.refresh_field("items");
            total(frm);
            frm.dashboard.set_headline_alert(
                __("Pending: {0} pieces still in stock. Enter quantities aged in this round below. Already-issued and baseline output is excluded.",
                    [data.total_pending_pieces || 0]), "blue");
            if (!rows.length) frappe.show_alert({message: __("No new extrusion pieces are pending."), indicator: "green"});
        } finally {
            frm.__pending_aging_fetch = false;
        }
    }

    frappe.ui.form.on("Aging Log", {
        refresh(frm) {
            const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
            if (grid) {
                grid.cannot_add_rows = true;
                grid.cannot_delete_rows = true;
            }
            if (frm.doc.docstatus === 0) {
                frm.add_custom_button(__("Refresh Pending"), () => refreshPending(frm));
                if (frm.is_new() && !(frm.doc.items || []).length && !frm.__pending_aging_loaded) {
                    frm.__pending_aging_loaded = true;
                    refreshPending(frm).catch(error => {
                        frm.__pending_aging_loaded = false;
                        console.error(error);
                        frappe.msgprint(__("Pending items could not be loaded. Use Refresh Pending to retry."));
                    });
                }
            }
            if (frm.doc.docstatus === 1) {
                frm.dashboard.set_headline_alert(__("This round is completed. Its quantities are excluded from future pending rounds."), "green");
            }
        },
        validate(frm) {
            for (const row of frm.doc.items || []) {
                const qty = Number(row.aged_pieces || 0);
                if (!Number.isFinite(qty) || qty < 0 || !Number.isInteger(qty)) {
                    frappe.throw(__("Row {0}: quantity aged must be a non-negative whole number.", [row.idx]));
                }
                if (qty > flt(row.pending_pieces)) {
                    frappe.throw(__("Row {0}: quantity aged exceeds pending pieces. Refresh Pending and check the count.", [row.idx]));
                }
            }
        }
    });
    frappe.ui.form.on("Aging Pending Item", {aged_pieces(frm) {total(frm);}});
})();
