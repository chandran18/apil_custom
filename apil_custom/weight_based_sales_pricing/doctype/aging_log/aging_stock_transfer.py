"""APIL_AGING_TRANSFER_V1: native warehouse transfers and verified gas capitalisation."""
import json
from datetime import timedelta

import erpnext
import frappe
from frappe.utils import flt, now_datetime
from .aging_transfer_plan import gas_cost, plan_transfer

SITE = 'erp.aluproductindustries.com'
COMPANY = 'Alu Products Industries Ltd'


def verify_warehouse(name):
    values = frappe.db.get_value('Warehouse', name, ['company', 'is_group', 'disabled'], as_dict=True)
    if not values or values.company != COMPANY or values.is_group or values.disabled:
        frappe.throw('Select an active ALU leaf warehouse: ' + str(name))


def validate_gas(doc):
    try:
        total = gas_cost(doc.get('custom_gas_consumed'), doc.get('custom_gas_rate'), doc.precision('custom_total_gas_cost') or 2)
    except ValueError as exc:
        frappe.throw(str(exc))
    doc.custom_total_gas_cost = float(total)
    if total:
        item = doc.get('custom_gas_item')
        details = frappe.db.get_value('Item', item, ['is_stock_item', 'stock_uom', 'disabled'], as_dict=True) if item else None
        if not details or details.disabled or details.is_stock_item or details.stock_uom != 'Kg':
            frappe.throw('Use an active non-stock gas item in Kg. This process capitalises its already-booked expense; it does not deduct gas inventory.')
        account = doc.get('custom_gas_expense_account')
        values = frappe.db.get_value('Account', account, ['company', 'root_type', 'is_group', 'disabled'], as_dict=True) if account else None
        if not values or values.company != COMPANY or values.root_type != 'Expense' or values.is_group or values.disabled:
            frappe.throw('Select the ALU expense account on which this gas purchase was already booked.')
        if not erpnext.is_perpetual_inventory_enabled(COMPANY):
            frappe.throw('Perpetual Inventory must be enabled to capitalise gas through stock valuation.')
        center = doc.get('custom_aging_cost_center') or frappe.get_cached_value('Company', COMPANY, 'cost_center')
        values = frappe.db.get_value('Cost Center', center, ['company', 'is_group', 'disabled'], as_dict=True) if center else None
        if not values or values.company != COMPANY or values.is_group or values.disabled:
            frappe.throw('Select an active ALU cost center for ageing gas capitalisation.')
        doc.custom_aging_cost_center = center


def verify_stock(rows, warehouse, posting_date, posting_time):
    from erpnext.stock.utils import get_stock_balance
    for row in sorted(rows, key=lambda r: (r['item_code'], r['stock_uom'])):
        balances = frappe.db.sql('''SELECT actual_qty FROM `tabBin`
            WHERE item_code = %s AND warehouse = %s FOR UPDATE''', (row['item_code'], warehouse))
        current = flt(balances[0][0]) if balances else 0
        historical = flt(get_stock_balance(row['item_code'], warehouse, posting_date, posting_time))
        required = float(row['qty'])
        if min(current, historical) + 0.0000001 < required:
            frappe.throw('Insufficient stock for ' + row['item_code'] + ' in ' + warehouse + '. Required ' + str(required) + '; current stock ' + str(current) + '. No ageing transfer was completed.')


def source_valuation_rate(item_code, warehouse, qty, posting_date=None, posting_time=None):
    """Use the FIFO rate ERPNext will consume from the source warehouse."""
    from erpnext.stock.utils import get_incoming_rate
    if not qty:
        return None
    args = frappe._dict({
        'item_code': item_code, 'warehouse': warehouse,
        'posting_date': posting_date, 'posting_time': str(posting_time or '00:00:00'),
        'qty': -flt(qty), 'voucher_type': 'Stock Entry', 'voucher_no': 'AGING-RATE-PREVIEW',
        'company': COMPANY, 'allow_zero_valuation': 0,
    })
    return flt(get_incoming_rate(args, raise_error_if_no_rate=False)) or None


def source_outgoing_rate(item_code, warehouse, qty, posting_date=None, posting_time=None):
    """First FIFO layer ERPNext will consume, used to pin the outgoing ledger rate."""
    from erpnext.stock.stock_ledger import get_previous_sle
    if not qty:
        return None
    args = frappe._dict({
        'item_code': item_code, 'warehouse': warehouse,
        'posting_date': posting_date, 'posting_time': str(posting_time or '00:00:00'),
        'qty': -flt(qty), 'voucher_type': 'Stock Entry', 'voucher_no': 'AGING-RATE-PREVIEW',
        'company': COMPANY, 'allow_zero_valuation': 0,
    })
    previous = get_previous_sle(args)
    queue = json.loads(previous.get('stock_queue') or '[]') if previous else []
    for layer in queue:
        if flt(layer[0]) > 0 and flt(layer[1]) > 0:
            return flt(layer[1])
    return None


def make_transfer(doc, rows, source_wh, target_wh, posting_time, cost=0, staging=False):
    verify_stock(rows, source_wh, doc.round_date, posting_time)
    entry = frappe.new_doc('Stock Entry')
    entry.stock_entry_type = 'Material Transfer'
    entry.purpose = 'Material Transfer'
    entry.company = COMPANY
    entry.set_posting_time = 1
    entry.posting_date = doc.round_date
    entry.posting_time = posting_time
    entry.custom_aging_round = doc.name
    entry.remarks = ('Ageing staging transfer from legacy extrusion destination. ' if staging else 'Ageing completion transfer. ') + 'Auto-created from Aging Log ' + doc.name
    has_pieces = frappe.get_meta('Stock Entry Detail').has_field('custom_qty_in_pcs')
    source_rates = []
    for row in rows:
        source_rates.append((
            source_valuation_rate(row['item_code'], source_wh, row['qty'], doc.round_date, posting_time),
            source_outgoing_rate(row['item_code'], source_wh, row['qty'], doc.round_date, posting_time),
        ))
        detail = {'item_code': row['item_code'], 'qty': float(row['qty']),
                  'uom': row['stock_uom'], 'stock_uom': row['stock_uom'],
                  'conversion_factor': 1, 's_warehouse': source_wh, 't_warehouse': target_wh}
        if has_pieces:
            detail['custom_qty_in_pcs'] = float(row['pieces'])
        if doc.get('custom_aging_cost_center'):
            detail['cost_center'] = doc.custom_aging_cost_center
        entry.append('items', detail)
    if cost:
        entry.append('additional_costs', {
            'expense_account': doc.custom_gas_expense_account,
            'description': 'Ageing gas: ' + str(doc.custom_gas_consumed) + ' Kg x ' + str(doc.custom_gas_rate) + ' per Kg. Aging Log ' + doc.name,
            'amount': cost
        })
    # Normal permissions, rate derivation, tax/freeze checks and posting hooks apply.
    # Never use ignore_permissions, invent valuation rates, or commit this transaction.
    entry.insert()
    outgoing_rates = {}
    for detail, planned, rates in zip(entry.items, rows, source_rates):
        if abs(flt(detail.transfer_qty) - float(planned['qty'])) > 0.000001:
            frappe.throw('Quantity cannot be represented at the configured precision for ' + detail.item_code + '.')
        outgoing_rates[detail.name] = rates[1]

    original_calc = entry.calculate_rate_and_amount

    def calculate_rate_and_amount(reset_outgoing_rate=True, raise_error_if_no_rate=True):
        original_calc(reset_outgoing_rate, raise_error_if_no_rate)
        for detail, rates in zip(entry.items, source_rates):
            rate = rates[0]
            if rate is None:
                continue
            # ERPNext resets outgoing rates from stale item/warehouse rates. Carry the
            # FIFO value consumed across instead; gas cost stays as distributed.
            detail.basic_rate = rate
            extra = flt(detail.additional_cost) / flt(detail.transfer_qty) if flt(detail.transfer_qty) else 0
            detail.valuation_rate = rate + extra
            frappe.db.set_value('Stock Entry Detail', detail.name,
                                {'basic_rate': rate, 'valuation_rate': detail.valuation_rate},
                                update_modified=False)

    original_get_sl_entries = entry.get_sl_entries

    def get_sl_entries(d, args, _original=original_get_sl_entries, _rates=outgoing_rates):
        sl = _original(d, args)
        if d.s_warehouse and flt(sl.get('actual_qty')) < 0 and _rates.get(d.name):
            sl['outgoing_rate'] = _rates[d.name]
        return sl

    entry.calculate_rate_and_amount = calculate_rate_and_amount
    entry.get_sl_entries = get_sl_entries
    entry.submit()
    # Fail the entire submission if additional costs do not enter both ledgers.
    sles = frappe.get_all('Stock Ledger Entry', filters={
        'voucher_type': 'Stock Entry', 'voucher_no': entry.name, 'is_cancelled': 0
    }, fields=['item_code', 'actual_qty', 'stock_value_difference'])
    if not sles:
        frappe.throw('The ageing transfer produced no active stock ledger entries.')
    net_qty = {}
    for sle in sles:
        net_qty[sle.item_code] = net_qty.get(sle.item_code, 0) + flt(sle.actual_qty)
    if any(abs(value) > 0.000001 for value in net_qty.values()):
        frappe.throw('Ageing transfer did not preserve item stock quantities. Submission cancelled.')
    if abs(sum(flt(sle.stock_value_difference) for sle in sles) - cost) > 0.02:
        frappe.throw('Ageing stock valuation did not increase by exactly the intended gas cost. Submission cancelled.')
    if cost:
        gl = frappe.get_all('GL Entry', filters={
            'voucher_type': 'Stock Entry', 'voucher_no': entry.name, 'is_cancelled': 0
        }, fields=['account', 'debit', 'credit'])
        expense_net = sum(flt(r.debit) - flt(r.credit) for r in gl if r.account == doc.custom_gas_expense_account)
        if not gl or abs(expense_net + cost) > 0.02:
            frappe.throw('The gas expense offset does not match the capitalised gas cost. Submission cancelled.')
        if abs(sum(flt(r.debit) - flt(r.credit) for r in gl)) > 0.02:
            frappe.throw('Ageing accounting entries are not balanced. Submission cancelled.')
    return entry


def on_submit(doc, method=None):
    if frappe.local.site != SITE or doc.company != COMPANY:
        frappe.throw('Ageing transfers are configured only for the ALU site and company.')
    validate_gas(doc)
    source_wh = doc.get('custom_aging_warehouse') or 'Aging Warehouse - Ap'
    target_wh = doc.get('custom_finished_warehouse') or 'Finished Goods - Ap'
    verify_warehouse(source_wh)
    verify_warehouse(target_wh)
    if source_wh == target_wh:
        frappe.throw('Ageing and Finished Goods warehouses must be different.')
    existing = frappe.get_all('Stock Entry', filters={'custom_aging_round': doc.name, 'docstatus': ['<', 2]}, fields=['name'])
    if existing or doc.get('custom_aging_stock_entry') or doc.get('custom_staging_stock_entry'):
        frappe.throw('This round already has stock-transfer links. Review them before submitting again.')

    evidence = {}
    for allocation in doc.allocations:
        name = allocation.source_stock_entry
        if not name:
            frappe.throw('No manufacture Stock Entry is linked to ' + allocation.item + '. Submit its extrusion manufacture first.')
        source = frappe.get_doc('Stock Entry', name, for_update=True)
        if source.company != COMPANY or source.purpose != 'Manufacture' or source.docstatus != 1:
            frappe.throw('Source ' + name + ' must be a submitted ALU Manufacture Stock Entry.')
        matching = [r for r in source.items if r.item_code == allocation.item and r.t_warehouse and not r.s_warehouse and not r.is_scrap_item]
        if len(matching) != 1:
            frappe.throw('Source ' + name + ' must have exactly one matching output row for ' + allocation.item + '.')
        output = matching[0]
        fg_rows = frappe.db.sql('''
            SELECT fg.name, fg.cut_length, IFNULL(fg.ok_pcs, 0) AS pieces
            FROM `tabExtrusion Log FG Item` fg
            INNER JOIN `tabExtrusion Log` el ON el.name = fg.parent AND fg.parenttype = 'Extrusion Log'
            WHERE fg.stock_entry = %s AND fg.sec_no = %s AND el.docstatus = 1 AND el.company = %s
            ORDER BY fg.name FOR UPDATE''', (name, allocation.item, COMPANY), as_dict=True)
        produced = sum(flt(r.pieces) for r in fg_rows)
        if not any(r.name == allocation.source_extrusion_fg_row for r in fg_rows):
            frappe.throw('The source allocation no longer belongs to ' + name + '.')
        for row in fg_rows:
            if (row.cut_length or '') != (allocation.cut_length or ''):
                frappe.throw('The source manufacture combines cut lengths; its conversion needs review.')
        item = frappe.db.get_value('Item', allocation.item,
            ['stock_uom', 'has_serial_no', 'has_batch_no', 'is_stock_item', 'disabled'], as_dict=True)
        if not item or item.disabled or not item.is_stock_item or item.has_serial_no or item.has_batch_no:
            frappe.throw('Automatic ageing requires active, non-serialised, non-batched stock items: ' + allocation.item)
        if item.stock_uom != output.stock_uom:
            frappe.throw('Stock UOM changed since manufacture for ' + allocation.item + '.')
        evidence[allocation.source_extrusion_fg_row] = {
            'docstatus': source.docstatus, 'item': allocation.item,
            'warehouse': output.t_warehouse, 'stock_uom': item.stock_uom,
            'produced_pieces': produced, 'stock_qty': output.transfer_qty
        }
    try:
        rows, staging_rows, staged_pieces = plan_transfer([r.as_dict() for r in doc.allocations], evidence, source_wh, target_wh)
    except ValueError as exc:
        frappe.throw(str(exc))
    if not rows:
        frappe.throw('No item quantities are available to transfer.')

    timestamp = now_datetime()
    if staging_rows:
        staged = make_transfer(doc, staging_rows, target_wh, source_wh, timestamp.time(), staging=True)
        doc.db_set('custom_staging_stock_entry', staged.name, update_modified=False)
    # Set strictly later posting time for the completion entry.
    # Avoid a midnight wrap which would otherwise use the wrong round date.
    completion_time = (timestamp + timedelta(microseconds=1)).time()
    if completion_time < timestamp.time():
        frappe.throw('Posting time crossed midnight. Retry the ageing submission.')
    entry = make_transfer(doc, rows, source_wh, target_wh, completion_time, cost=flt(doc.custom_total_gas_cost))
    doc.db_set('custom_aging_stock_entry', entry.name, update_modified=False)
    doc.db_set('custom_already_finished_pieces', staged_pieces, update_modified=False)
    frappe.msgprint('Finished Goods transfer posted: ' + entry.name + '. Capitalised gas cost: ' + str(doc.custom_total_gas_cost))


def before_cancel_transfer(doc):
    if frappe.local.site != SITE or doc.company != COMPANY:
        frappe.throw('Wrong site or company for ageing transfer cancellation.')
    names = [doc.get('custom_aging_stock_entry'), doc.get('custom_staging_stock_entry')]
    entries = []
    for name in names:
        if not name:
            continue
        entry = frappe.get_doc('Stock Entry', name, for_update=True)
        if entry.get('custom_aging_round') != doc.name or entry.company != doc.company or entry.purpose != 'Material Transfer':
            frappe.throw('A linked transfer does not belong to this ageing round.')
        entries.append(entry)
    # Remove incoming back-links before cancelling the generated Stock Entries,
    # exactly as extrusion's native cancel cascade does. Failures roll back links too.
    doc.db_set({'custom_aging_stock_entry': None, 'custom_staging_stock_entry': None}, update_modified=False)
    for entry in entries:
        if entry.docstatus == 1:
            entry.cancel()
        elif entry.docstatus == 0:
            frappe.throw('A linked transfer is Draft; review it before cancelling this round.')
