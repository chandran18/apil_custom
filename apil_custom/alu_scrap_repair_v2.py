#!/usr/bin/env python3
"""Audited, resumable ERPNext v15 extrusion Al-Scrap valuation repair.
Install as apps/apil_custom/apil_custom/alu_scrap_repair_v2.py.
Use bench --site erp.aluproductindustries.com execute apil_custom.alu_scrap_repair_v2.audit
and ...run --kwargs '{"limit":3}' or ...status.

The audit is read-only with respect to ERPNext documents. Tracker is a CSV.
"""
import csv
import fcntl
import json
import os
import time
import traceback
from contextlib import contextmanager
from datetime import datetime

import frappe
from frappe.utils import flt
from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import repost

SITE = 'erp.aluproductindustries.com'
COMPANY = 'Alu Products Industries Ltd'
ROOT = '/home/crystal/frappe-bench/sites/' + SITE + '/private'
TRACKER = ROOT + '/alu_scrap_repair_v2.csv'
LOCK = ROOT + '/alu_scrap_repair_v2.lock'
FIELDS = ('voucher', 'posting_date', 'posting_time', 'status', 'repost_id',
          'billet_fifo_rate', 'scrap_incoming_rate', 'scrap_qty', 'reason',
          'seconds', 'updated_at')
DONE = ('verified', 'already_correct')


def _site():
    if frappe.local.site != SITE:
        raise RuntimeError('Wrong site; production-only utility')


@contextmanager
def _lock():
    os.makedirs(ROOT, exist_ok=True)
    with open(LOCK, 'a+') as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another v2 audit/repair process is already running')
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _candidates():
    return frappe.db.sql('''
        SELECT se.name AS voucher, se.posting_date, se.posting_time
        FROM `tabStock Entry` se
        WHERE se.docstatus=1 AND se.company=%s AND se.purpose='Manufacture'
          AND se.custom_extrusion_consolidated=1
          AND se.remarks LIKE 'Auto-created from Extrusion Log%%'
          AND EXISTS (SELECT 1 FROM `tabStock Entry Detail` sed
                      WHERE sed.parent=se.name AND sed.item_code='Al-Scrap'
                        AND sed.is_scrap_item=1)
        ORDER BY se.posting_date, se.posting_time, se.name
    ''', (COMPANY,), as_dict=True)


def _read():
    if not os.path.exists(TRACKER):
        return {}
    with open(TRACKER, newline='') as fh:
        return {row['voucher']: row for row in csv.DictReader(fh)}


def _save(data):
    tmp = TRACKER + '.tmp'
    with open(tmp, 'w', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(data.values())
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, TRACKER)


def _update(data, voucher, **values):
    data[voucher].update({k: str(v) for k, v in values.items()})
    data[voucher]['updated_at'] = datetime.now().isoformat(timespec='seconds')
    _save(data)


def _rates(voucher):
    """Inspect active SLEs; return rate comparison, never infer from SED basic_amount."""
    rows = frappe.db.sql('''
        SELECT item_code, actual_qty, incoming_rate, stock_value_difference,
               recalculate_rate, voucher_detail_no
        FROM `tabStock Ledger Entry`
        WHERE voucher_type='Stock Entry' AND voucher_no=%s AND is_cancelled=0
    ''', voucher, as_dict=True)
    billet = [r for r in rows if r.item_code == 'Al-Billets' and flt(r.actual_qty) < 0]
    scrap = [r for r in rows if r.item_code == 'Al-Scrap' and flt(r.actual_qty) > 0]
    if not billet or not scrap:
        return None, None, None, False, 'missing active billet issue or scrap receipt SLE'
    billet_qty = -sum(flt(r.actual_qty) for r in billet)
    scrap_qty = sum(flt(r.actual_qty) for r in scrap)
    if billet_qty <= 0 or scrap_qty <= 0:
        return None, None, None, False, 'invalid quantity'
    billet_rate = -sum(flt(r.stock_value_difference) for r in billet) / billet_qty
    scrap_rate = sum(flt(r.incoming_rate) * flt(r.actual_qty) for r in scrap) / scrap_qty
    flag = all(int(r.recalculate_rate or 0) == 1 for r in scrap)
    if abs(billet_rate - scrap_rate) > 0.01:
        reason = 'rate mismatch'
    elif not flag:
        reason = 'missing durable recalculate_rate flag'
    else:
        reason = ''
    return billet_rate, scrap_rate, scrap_qty, flag, reason


def _reposts(voucher):
    return frappe.get_all('Repost Item Valuation',
        filters={'voucher_type': 'Stock Entry', 'voucher_no': voucher},
        fields=['name', 'status', 'recreate_stock_ledgers'],
        order_by='creation desc', limit_page_length=100)


def _summary(data):
    counts = {}
    for row in data.values():
        s = row['status']
        counts[s] = counts.get(s, 0) + 1
    print('TRACKER:', TRACKER)
    print('COUNTS:', json.dumps(counts, sort_keys=True), flush=True)


def audit():
    """Inventory of candidate voucher status; never launches a repost.

    Do not run concurrently with a repost. Re-running preserves verified rows
    and never silently clears a failed/in-progress state.
    """
    _site()
    with _lock():
        candidates = _candidates()
        data = _read()
        for r in candidates:
            if r.voucher not in data:
                data[r.voucher] = {k: '' for k in FIELDS}
                data[r.voucher].update(voucher=r.voucher,
                    posting_date=str(r.posting_date), posting_time=str(r.posting_time),
                    status='pending')
        _save(data)
        print('AUDITING:', len(candidates), 'eligible vouchers', flush=True)
        for i, r in enumerate(candidates, 1):
            v = r.voucher
            old = data[v]['status']
            if old in ('failed', 'in_progress'):
                continue
            try:
                rate, incoming, qty, flag, reason = _rates(v)
                existing = _reposts(v)
                active = [x for x in existing if x.status not in ('Completed', 'Failed', 'Cancelled')]
                if active:
                    _update(data, v, status='review', repost_id=active[0].name,
                            reason='existing active repost: ' + active[0].status)
                elif existing and any(x.status == 'Failed' for x in existing):
                    _update(data, v, status='review', repost_id=existing[0].name,
                            reason='existing failed repost requires review')
                elif not reason:
                    completed = next((x for x in existing if x.status == 'Completed'
                                      and int(x.recreate_stock_ledgers or 0)), None)
                    _update(data, v, status='verified' if completed else 'already_correct',
                            repost_id=completed.name if completed else data[v]['repost_id'],
                            billet_fifo_rate=rate, scrap_incoming_rate=incoming,
                            scrap_qty=qty, reason='')
                elif existing:
                    _update(data, v, status='review', repost_id=existing[0].name,
                            billet_fifo_rate=rate, scrap_incoming_rate=incoming,
                            scrap_qty=qty, reason=reason + '; existing repost requires review')
                else:
                    _update(data, v, status='pending', billet_fifo_rate=rate,
                            scrap_incoming_rate=incoming, scrap_qty=qty, reason=reason)
            except Exception as e:
                _update(data, v, status='review', reason='audit error: ' + repr(e))
            if i % 100 == 0:
                print('Audited', i, '/', len(candidates), flush=True)
        _summary(data)
        return TRACKER


def run(limit=3):
    """Repost at most limit vouchers, oldest first. Stops on first anomaly."""
    _site()
    limit = int(limit)
    if not 1 <= limit <= 20:
        raise ValueError('limit must be between 1 and 20')
    with _lock():
        data = _read()
        if not data:
            raise RuntimeError('Run audit() first')
        candidates = _candidates()
        processed = 0
        for r in candidates:
            if processed >= limit:
                break
            v = r.voucher
            if v not in data:
                raise RuntimeError('New candidate not audited: ' + v + '; rerun audit')
            state = data[v]['status']
            if state in DONE:
                continue
            if state != 'pending':
                print('STOP: review needed at oldest unresolved voucher:', v, state,
                      data[v].get('reason'), flush=True)
                break
            try:
                start = time.monotonic()
                doc = frappe.get_doc('Stock Entry', v)
                if doc.docstatus != 1 or doc.company != COMPANY or not doc._is_extrusion_manufacture():
                    raise ValueError('Voucher not eligible under deployed override')
                # Re-evaluate immediately before doing expensive work.
                rate, incoming, qty, flag, reason = _rates(v)
                existing = _reposts(v)
                if existing:
                    if not reason and any(x.status == 'Completed' and
                                          int(x.recreate_stock_ledgers or 0) for x in existing):
                        _update(data, v, status='verified', repost_id=existing[0].name,
                                billet_fifo_rate=rate, scrap_incoming_rate=incoming,
                                scrap_qty=qty, reason='')
                        continue
                    raise RuntimeError('Existing repost requires manual review: ' + str(existing))
                if not reason:
                    _update(data, v, status='already_correct', billet_fifo_rate=rate,
                            scrap_incoming_rate=incoming, scrap_qty=qty, reason='')
                    continue
                _update(data, v, status='in_progress', reason=reason)
                rep = frappe.get_doc({'doctype': 'Repost Item Valuation',
                    'based_on': 'Transaction', 'voucher_type': 'Stock Entry',
                    'voucher_no': v, 'recreate_stock_ledgers': 1})
                rep.insert()
                rep.submit()
                frappe.db.commit()
                _update(data, v, repost_id=rep.name)
                print('START', v, rep.name, flush=True)
                repost(rep)
                frappe.db.commit()
                status = frappe.db.get_value('Repost Item Valuation', rep.name, 'status')
                if status != 'Completed':
                    raise RuntimeError('Repost ended with status ' + str(status))
                rate, incoming, qty, flag, reason = _rates(v)
                if reason:
                    raise RuntimeError('Post-repost verification: ' + reason)
                _update(data, v, status='verified', repost_id=rep.name,
                        billet_fifo_rate=rate, scrap_incoming_rate=incoming,
                        scrap_qty=qty, reason='', seconds=round(time.monotonic()-start, 1))
                processed += 1
                print('VERIFIED', v, 'billet', rate, 'scrap', incoming,
                      'seconds', data[v]['seconds'], flush=True)
            except Exception as e:
                frappe.db.rollback()
                _update(data, v, status='failed', reason=repr(e))
                print('STOP FAILURE', v, repr(e), flush=True)
                traceback.print_exc()
                break
        print('Reposts this run:', processed)
        _summary(data)
        return TRACKER


def status():
    _site()
    data = _read()
    _summary(data)
    for row in data.values():
        if row['status'] in ('failed', 'in_progress', 'review'):
            print('NEEDS ATTENTION:', row['voucher'], row['status'], row['reason'])
    return TRACKER
