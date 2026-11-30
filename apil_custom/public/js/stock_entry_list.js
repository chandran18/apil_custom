// Totals row for Manufacture Stock Entries generated from an Extrusion Log.
// The list-view buttons below stay as they were; this form handler only adds
// the qty/value totals operators asked for on the Items grid.
frappe.ui.form.on("Stock Entry", {
	refresh: function (frm) {
		if (frm.doc.custom_extrusion_log) {
			install_stock_entry_totals(frm);
		}
	},
});

function install_stock_entry_totals(frm) {
	const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
	if (!grid || grid._custom_totals_installed) return;
	grid._custom_totals_installed = true;

	const original_refresh = grid.refresh;
	grid.refresh = function () {
		const result = original_refresh.apply(this, arguments);
		setTimeout(function () { render_stock_entry_totals(frm, grid); }, 0);
		return result;
	};
	render_stock_entry_totals(frm, grid);
}

function render_stock_entry_totals(frm, grid) {
	const $body = $(grid.wrapper).find(".grid-body").first();
	if (!$body.length) return;
	$body.find(".custom-grid-totals-row").remove();

	const fields = ["qty", "transfer_qty", "basic_amount", "amount"];
	const totals = {};
	fields.forEach(function (f) { totals[f] = 0; });
	(frm.doc.items || []).forEach(function (row) {
		fields.forEach(function (f) { totals[f] += flt(row[f]); });
	});

	// Clone a real row so the totals stay aligned with Frappe's grid columns.
	const $template = $body.find(".rows .grid-row").first();
	if (!$template.length) return;
	const $row = $template.clone();
	$row.removeAttr("data-name data-idx");
	$row.removeClass("selected");
	$row.addClass("custom-grid-totals-row");
	$row.css({ "pointer-events": "none", "font-weight": "600" });
	$row.find(".data-row").first().css({
		"background-color": "#f5f7fa",
		"border-top": "1px solid #d1d8dd",
	});

	$row.find(".data-row .col").each(function () {
		const $col = $(this);
		$col.empty();
		if ($col.hasClass("row-index")) {
			$col.html("<span>" + __("Total") + "</span>");
			return;
		}
		const fieldname = $col.attr("data-fieldname");
		if (!Object.prototype.hasOwnProperty.call(totals, fieldname)) return;
		const df = grid.fields_map[fieldname] || {};
		const precision = df.precision || 2;
		const text = format_number(flt(totals[fieldname], precision), null, precision);
		$col.addClass("text-right").text(text);
	});

	$body.append($row);
}

frappe.listview_settings["Stock Entry"] = {
	onload: function (listview) {
		// Crystal does not have the Alu manufacturing back-link fields.
		// Showing these buttons there would add filters on missing fields.
		if (
			!frappe.meta.get_docfield("Stock Entry", "custom_extrusion_log")
			|| !frappe.meta.get_docfield("Stock Entry", "custom_powder_coat_log")
		) {
			return;
		}

		function show_only(filters) {
			listview.filter_area.clear();
			if (filters.length) {
				listview.filter_area.add(filters);
			}
		}

		listview.page.add_inner_button(__("Extrusion"), function () {
			show_only([[listview.doctype, "custom_extrusion_log", "is", "set"]]);
		}, __("Segment"));

		listview.page.add_inner_button(__("Powder Coat"), function () {
			show_only([[listview.doctype, "custom_powder_coat_log", "is", "set"]]);
		}, __("Segment"));

		listview.page.add_inner_button(__("Billet / Other"), function () {
			show_only([
				[listview.doctype, "custom_extrusion_log", "is", "not set"],
				[listview.doctype, "custom_powder_coat_log", "is", "not set"],
			]);
		}, __("Segment"));

		listview.page.add_inner_button(__("All"), function () {
			show_only([]);
		}, __("Segment"));
	},
};
