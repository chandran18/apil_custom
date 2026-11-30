app_name = "apil_custom"
app_title = "Weight Based Sales Pricing"
app_publisher = "Alu Products Industries Ltd"
app_description = "Custom app for weight-based sales pricing (Actual Weight / Catalogue Weight billing) for Alu Products Industries Ltd"
app_email = "admin@example.com"
app_license = "mit"

# Fixtures: ship the weight-pricing custom fields as part of this app
# (exported via `bench --site f.com export-fixtures`) instead of leaving
# them as bare database rows.
fixtures = [
	{
		"doctype": "Custom Field",
		"filters": [
			[
				"name", "in", [
					"Item-custom_catalogue_weight",
					"Customer-custom_weight_basis",
					"Sales Order Item-custom_catalogue_weight",
					"Sales Order Item-custom_actual_weight",
					"Sales Order Item-custom_weight_used",
					"Sales Order Item-custom_rate_per_kg",
					"Sales Invoice Item-custom_catalogue_weight",
					"Sales Invoice Item-custom_actual_weight",
					"Sales Invoice Item-custom_weight_used",
					"Sales Invoice Item-custom_rate_per_kg",
					"Contact-is_billing_contact",
					"Sales Order Item-custom_qty_in_pcs",
					"Sales Invoice Item-custom_qty_in_pcs",
					"Purchase Order Item-custom_qty_in_pcs",
					"Purchase Invoice Item-custom_qty_in_pcs",
					"Purchase Receipt Item-custom_qty_in_pcs",
					"Stock Entry Detail-custom_qty_in_pcs",
					"Stock Ledger Entry-custom_qty_in_pcs",
					"Stock Entry-custom_extrusion_shift",
					"Stock Entry-custom_extrusion_consolidated",
					"Stock Entry Detail-custom_auto_consolidated",
					"Stock Entry Detail-custom_extrusion_is_scrap",
					"Item-custom_powder_consumption_percent",
					"Item-custom_pc_category",
					"Customer-discount_prices",
					"Sales Order Item-custom_base_rate_per_kg",
					"Sales Order Item-custom_discount_percent_applied",
					"Sales Invoice Item-custom_base_rate_per_kg",
					"Sales Invoice Item-custom_discount_percent_applied",
				]
			]
		]
	},
	{
		"doctype": "Property Setter",
		"filters": [
			[
				"doc_type", "in", ["Sales Order Item", "Sales Invoice Item"]
			],
			[
				"field_name", "in", ["rate", "custom_rate_per_kg", "custom_weight_used", "amount"]
			]
		]
	},
	{
		# The 4 custom letterhead-style print formats (Quotation, Sales Order,
		# Delivery Note, Sales Invoice) built for Alu Products Industries Ltd,
		# plus the default_print_format Property Setters that make each one
		# the default when printing. Without this, both live only as bare
		# database rows and would be lost on a restore from an older backup.
		"doctype": "Print Format",
		"filters": [
			[
				"name", "in", [
					"APIL Sales Quotation",
					"APIL Sales Order",
					"APIL Delivery Note",
					"APIL Sales Invoice",
				]
			]
		]
	},
	{
		"doctype": "Property Setter",
		"filters": [
			[
				"doc_type", "in", ["Quotation", "Sales Order", "Delivery Note", "Sales Invoice"]
			],
			[
				"property", "=", "default_print_format"
			]
		]
	},
]
# Extrusion Log, Extrusion Log Billet Charge, Shift Production Log,
# Shift Production Log Entry, Shift Production Log Stock Entry,
# Powder Coat Log, APIL Settings and Customer
# Discount Price are NOT fixtures - they are native app doctypes (custom=0)
# with their own json + controller files under
# weight_based_sales_pricing/doctype/. The Extrusion/Shift ones were
# converted via the convert_custom_doctypes_to_app_doctypes patch; the
# Powder Coat ones were created directly as app doctypes from the start.
#
# The APIL Mobile Approver role, its Custom DocPerm rows, and the mobile
# device/notification/approval code have all moved to the separate
# apil_mobile app (which depends on this one) - see that app's hooks.py.
# The v1_1/v1_2/v1_3/v1_4/v1_5 mobile-approver patches under patches/ stay
# here as historical migration history for sites that already ran them;
# they are not re-run and nothing new depends on them.

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "apil_custom",
# 		"logo": "/assets/apil_custom/logo.png",
# 		"title": "Weight Based Sales Pricing",
# 		"route": "/apil_custom",
# 		"has_permission": "apil_custom.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/apil_custom/css/apil_custom.css"
# app_include_js = "/assets/apil_custom/js/apil_custom.js"

# include js, css files in header of web template
# web_include_css = "/assets/apil_custom/css/apil_custom.css"
# web_include_js = "/assets/apil_custom/js/apil_custom.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "apil_custom/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"Quotation": [
		"public/js/weight_pricing.js",
		"public/js/customer_price_list.js",
	],
	"Sales Order": [
		"public/js/weight_pricing.js",
		"public/js/customer_price_list.js",
	],
	"Sales Invoice": [
		"public/js/weight_pricing.js",
		"public/js/customer_price_list.js",
	],
	"Extrusion Log": "public/js/extrusion_log.js",
	"Stock Entry": "public/js/stock_entry_list.js",
	"Shift Production Log": "public/js/shift_production_log.js",
	"Powder Coat Log": "public/js/powder_coat_log.js",
}
doctype_list_js = {
	"Extrusion Log": "public/js/extrusion_log_list.js",
	"Stock Entry": "public/js/stock_entry_list.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "apil_custom/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "apil_custom.utils.jinja_methods",
# 	"filters": "apil_custom.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "apil_custom.install.before_install"
# after_install = "apil_custom.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "apil_custom.uninstall.before_uninstall"
# after_uninstall = "apil_custom.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "apil_custom.utils.before_app_install"
# after_app_install = "apil_custom.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "apil_custom.utils.before_app_uninstall"
# after_app_uninstall = "apil_custom.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "apil_custom.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {
	"Stock Entry": "apil_custom.overrides.stock_entry.CustomStockEntry",
	"BOM": "apil_custom.overrides.bom.CustomBOM",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Quotation": {
		"validate": "apil_custom.weight_pricing.sales.set_weight_and_amount",
	},
	"Sales Order": {
		"validate": "apil_custom.weight_pricing.sales.set_weight_and_amount",
	},
	"Sales Invoice": {
		"validate": "apil_custom.weight_pricing.sales.set_weight_and_amount",
	},
	"Extrusion Log": {
		"validate": "apil_custom.extrusion_log.before_save",
		"before_submit": "apil_custom.extrusion_log.before_submit",
		"on_submit": "apil_custom.extrusion_log.on_submit",
		"before_cancel": "apil_custom.extrusion_log.before_cancel",
	},
	"Shift Production Log": {
		"validate": "apil_custom.shift_production_log.before_save",
		"before_submit": "apil_custom.shift_production_log.before_submit",
		"on_submit": "apil_custom.shift_production_log.on_submit",
		"before_cancel": "apil_custom.shift_production_log.before_cancel",
	},
	"Powder Coat Log": {
		"before_insert": "apil_custom.powder_coat_log.enable_round_workflow_on_insert",
		"validate": "apil_custom.powder_coat_log.before_save",
		"before_submit": "apil_custom.powder_coat_log.before_submit",
		"on_submit": "apil_custom.powder_coat_log.on_submit",
		"before_cancel": "apil_custom.powder_coat_log.before_cancel",
	},
	"Stock Ledger Entry": {
		"validate": "apil_custom.overrides.stock_ledger.set_qty_in_pcs",
	},
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"apil_custom.tasks.all"
# 	],
# 	"daily": [
# 		"apil_custom.tasks.daily"
# 	],
# 	"hourly": [
# 		"apil_custom.tasks.hourly"
# 	],
# 	"weekly": [
# 		"apil_custom.tasks.weekly"
# 	],
# 	"monthly": [
# 		"apil_custom.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "apil_custom.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "apil_custom.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "apil_custom.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["apil_custom.utils.before_request"]
# after_request = ["apil_custom.utils.after_request"]

# Job Events
# ----------
# before_job = ["apil_custom.utils.before_job"]
# after_job = ["apil_custom.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"apil_custom.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []



# ============================================================
# Customer GPS Location Protection
# ============================================================

doc_events = globals().get("doc_events", {})

doc_events.setdefault("Customer", {})
doc_events["Customer"]["validate"] = (
    "apil_custom.customer_protection.customer."
    "prevent_gps_location_change"
)


# ============================================================
# Crystal - Bulk Payment Unreconciliation
# ============================================================

doctype_list_js = globals().get("doctype_list_js", {})

doctype_list_js["Payment Entry"] = (
    "public/js/payment_entry_bulk_unreconcile.js"
)

# === JAMIC POWDER EXACT CAPITALIZATION HOOK START ===

_powder_cap_submit = (
    "apil_custom.overrides.stock_entry."
    "apply_powder_coat_capitalization"
)

_powder_cap_cancel = (
    "apil_custom.overrides.stock_entry."
    "cancel_powder_coat_capitalization"
)

if "doc_events" not in globals():
    doc_events = {}

if "Stock Entry" not in doc_events:
    doc_events["Stock Entry"] = {}

_stock_entry_events = doc_events[
    "Stock Entry"
]

if not isinstance(
    _stock_entry_events,
    dict,
):
    raise RuntimeError(
        "Unexpected Stock Entry doc_events structure."
    )


def _jamic_add_stock_event(
    event,
    hook,
):
    existing = _stock_entry_events.get(
        event
    )

    if not existing:
        _stock_entry_events[event] = hook
        return

    if isinstance(existing, str):
        if existing != hook:
            _stock_entry_events[event] = [
                existing,
                hook,
            ]
        return

    if isinstance(
        existing,
        (list, tuple),
    ):
        if hook not in existing:
            _stock_entry_events[event] = (
                list(existing)
                + [hook]
            )
        return

    raise RuntimeError(
        "Unexpected Stock Entry "
        f"{event} hook structure."
    )


import frappe

if getattr(frappe.local, "site", None) in {
    "alu.localhost",
    "erp.aluproductindustries.com",
}:
    _jamic_add_stock_event(
        "on_submit",
        _powder_cap_submit,
    )

    _jamic_add_stock_event(
        "before_cancel",
        _powder_cap_cancel,
    )


# === JAMIC POWDER EXACT CAPITALIZATION HOOK END ===


# APIL_CATALOGUE_WEIGHT_CUSTOMER_V1
_apil_customer_events = doc_events.setdefault("Customer", {})
for _apil_event in ("before_validate", "validate"):
    _apil_handlers = _apil_customer_events.get(_apil_event, [])
    if isinstance(_apil_handlers, str):
        _apil_handlers = [_apil_handlers]
    else:
        _apil_handlers = list(_apil_handlers)
    _apil_handler = "apil_custom.catalogue_weight_customer_rule.enforce"
    if _apil_handler not in _apil_handlers:
        _apil_handlers.append(_apil_handler)
    _apil_customer_events[_apil_event] = _apil_handlers


# APIL_DISCOUNT_CATEGORY_DUPLICATE_GUARD_V1
_apil_discount_cat_handlers = _apil_customer_events.get("validate", [])
if isinstance(_apil_discount_cat_handlers, str):
    _apil_discount_cat_handlers = [_apil_discount_cat_handlers]
else:
    _apil_discount_cat_handlers = list(_apil_discount_cat_handlers)
_apil_discount_cat_handler = (
    "apil_custom.weight_pricing.sales.validate_discount_price_categories"
)
if _apil_discount_cat_handler not in _apil_discount_cat_handlers:
    _apil_discount_cat_handlers.append(_apil_discount_cat_handler)
_apil_customer_events["validate"] = _apil_discount_cat_handlers


# APIL_POWDER_LINK_LIFECYCLE_V1
_apil_powder_events = doc_events.setdefault("Powder Coat Log", {})
_apil_old_cancel = "apil_custom.powder_coat_log.before_cancel"
_apil_new_cancel = "apil_custom.powder_link_lifecycle.before_cancel_log"
_apil_cancel_handlers = _apil_powder_events.get("before_cancel", [])
if isinstance(_apil_cancel_handlers, str):
    _apil_cancel_handlers = [_apil_cancel_handlers]
else:
    _apil_cancel_handlers = list(_apil_cancel_handlers)

if _apil_old_cancel not in _apil_cancel_handlers:
    raise RuntimeError("Expected Powder Coat cancellation hook not found.")

_apil_powder_events["before_cancel"] = [
    _apil_new_cancel if handler == _apil_old_cancel else handler
    for handler in _apil_cancel_handlers
]


def _apil_add_powder_lifecycle_hook(doctype, event, handler):
    events = doc_events.setdefault(doctype, {})
    existing = events.get(event, [])
    if isinstance(existing, str):
        existing = [existing]
    else:
        existing = list(existing)
    if handler not in existing:
        # Check the parent log before existing capitalization hooks run.
        events[event] = [handler] + existing


_apil_add_powder_lifecycle_hook(
    "Stock Entry", "before_cancel",
    "apil_custom.powder_link_lifecycle.prepare_stock_entry",
)
_apil_add_powder_lifecycle_hook(
    "Stock Entry", "on_trash",
    "apil_custom.powder_link_lifecycle.prepare_stock_entry",
)
_apil_add_powder_lifecycle_hook(
    "Powder Coat Log", "on_trash",
    "apil_custom.powder_link_lifecycle.before_delete_log",
)


# APIL_EXTRUSION_SCRAP_REQUIRED_V1
_apil_scrap_events = doc_events.setdefault("Extrusion Log", {})
for _apil_scrap_event in ("before_validate", "validate", "before_submit"):
    _apil_scrap_handlers = _apil_scrap_events.get(_apil_scrap_event, [])
    if isinstance(_apil_scrap_handlers, str):
        _apil_scrap_handlers = [_apil_scrap_handlers]
    else:
        _apil_scrap_handlers = list(_apil_scrap_handlers)
    _apil_scrap_handler = "apil_custom.extrusion_scrap_required.enforce"
    if _apil_scrap_handler not in _apil_scrap_handlers:
        _apil_scrap_handlers.insert(0, _apil_scrap_handler)
    _apil_scrap_events[_apil_scrap_event] = _apil_scrap_handlers


# APIL_EXTRUSION_MF_ONLY_V1
# Restrict ALU Extrusion Log submissions to M/F finished goods.
_apil_mf_events = doc_events.setdefault("Extrusion Log", {})
_apil_mf_handlers = _apil_mf_events.get("before_submit", [])

if isinstance(_apil_mf_handlers, str):
    _apil_mf_handlers = [_apil_mf_handlers]
else:
    _apil_mf_handlers = list(_apil_mf_handlers)

_apil_mf_handler = (
    "apil_custom.extrusion_item_validation.validate_extrusion_items"
)

if _apil_mf_handler not in _apil_mf_handlers:
    _apil_mf_handlers.insert(0, _apil_mf_handler)

_apil_mf_events["before_submit"] = _apil_mf_handlers


# ALU EXTRUSION LIFECYCLE HOOKS

doc_events["Extrusion Log"]["before_cancel"] = (
    "apil_custom.extrusion_link_lifecycle.before_cancel_log"
)

doc_events["Extrusion Log"]["on_trash"] = (
    "apil_custom.extrusion_link_lifecycle.before_delete_log"
)

for _event in ("before_cancel", "on_trash"):
    _handlers = doc_events.setdefault(
        "Stock Entry", {}
    ).setdefault(_event, [])

    if isinstance(_handlers, str):
        _handlers = [_handlers]
    else:
        _handlers = list(_handlers)

    _handler = (
        "apil_custom.extrusion_link_lifecycle.prepare_stock_entry"
    )

    if _handler not in _handlers:
        _handlers.append(_handler)

    doc_events["Stock Entry"][_event] = _handlers


# APIL_POWDER_CAPITALIZATION_CANCEL_ORDER_V3
_apil_cap_handler = (
    "apil_custom.overrides.stock_entry."
    "cancel_powder_coat_capitalization"
)

_apil_cap_events = doc_events.setdefault("Stock Entry", {})

_apil_before = _apil_cap_events.get("before_cancel", [])
if isinstance(_apil_before, str):
    _apil_before = [_apil_before]
else:
    _apil_before = list(_apil_before)

_apil_cap_events["before_cancel"] = [
    h for h in _apil_before if h != _apil_cap_handler
]

_apil_after = _apil_cap_events.get("on_cancel", [])
if isinstance(_apil_after, str):
    _apil_after = [_apil_after]
else:
    _apil_after = list(_apil_after)

if _apil_cap_handler not in _apil_after:
    _apil_after.append(_apil_cap_handler)

_apil_cap_events["on_cancel"] = _apil_after

# Avoid ERPNext's repeated Cost of Goods Sold Account in Items Table alert
# on auto-created Manufacture Stock Entries.
_difference_account_handler = (
    "apil_custom.overrides.stock_entry.normalize_difference_accounts"
)
_difference_account_events = doc_events.setdefault("Stock Entry", {})
_difference_account_before = _difference_account_events.get("before_validate", [])
if isinstance(_difference_account_before, str):
    _difference_account_before = [_difference_account_before]
else:
    _difference_account_before = list(_difference_account_before)
if _difference_account_handler not in _difference_account_before:
    _difference_account_before.append(_difference_account_handler)
_difference_account_events["before_validate"] = _difference_account_before


# APIL_CUSTOMER_PRICE_LIST_BY_CURRENCY_V1
_apil_currency_price_list_handler = (
    "apil_custom.customer_price_list.set_selling_price_list"
)

for _apil_sales_doctype in ("Quotation", "Sales Order", "Sales Invoice"):
    _apil_sales_events = doc_events.setdefault(_apil_sales_doctype, {})
    _apil_sales_before = _apil_sales_events.get("before_validate", [])
    if isinstance(_apil_sales_before, str):
        _apil_sales_before = [_apil_sales_before]
    else:
        _apil_sales_before = list(_apil_sales_before)
    if _apil_currency_price_list_handler not in _apil_sales_before:
        _apil_sales_before.append(_apil_currency_price_list_handler)
    _apil_sales_events["before_validate"] = _apil_sales_before

