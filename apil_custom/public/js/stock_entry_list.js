frappe.listview_settings["Stock Entry"] = {
	onload: function (listview) {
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
