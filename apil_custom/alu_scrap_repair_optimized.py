#!/usr/bin/env python3
"""Batched, resumable ALU extrusion scrap valuation repair for ERPNext v15.

Install this file as
``apps/apil_custom/apil_custom/alu_scrap_repair_optimized.py``.

The original V2 CSV remains the source of candidate/work status and is never
rewritten. This engine maintains its own atomic JSON checkpoint beside it.
Each batch recreates the transaction SLEs in FIFO chronological order, then
uses one ERPNext ``update_entries_after`` traversal for the union of affected
item/warehouse streams and one aggregated GL repost. No historical valuation
amount is written directly by this script.

Commands (all writes require the explicit run acknowledgement):
  bench --site erp.aluproductindustries.com execute apil_custom.alu_scrap_repair_optimized.audit
  bench --site erp.aluproductindustries.com execute apil_custom.alu_scrap_repair_optimized.run --kwargs '{"batch_size":50,"confirm_v2_stopped":"V2_STOPPED"}'
  bench --site erp.aluproductindustries.com execute apil_custom.alu_scrap_repair_optimized.status
"""

import csv
import fcntl
import glob
import gzip
import json
import os
import subprocess
import time
import traceback
from collections import Counter
from contextlib import contextmanager
from datetime import datetime

import frappe
import erpnext
from frappe.utils import cint, flt, get_datetime
from erpnext.accounts.utils import (
	get_future_stock_vouchers, get_voucherwise_gl_entries, get_warehouse_account_map,
	repost_gle_for_stock_vouchers,
)
from erpnext.accounts.general_ledger import toggle_debit_credit_if_negative
from erpnext.stock.doctype.repost_item_valuation.repost_item_valuation import (
	RepostItemValuation,
)
from erpnext.stock.stock_ledger import update_entries_after
from erpnext.stock.valuation import FIFOValuation
from erpnext.stock.utils import get_valuation_method

SITE = "erp.aluproductindustries.com"
COMPANY = "Alu Products Industries Ltd"
ROOT = f"/home/crystal/frappe-bench/sites/{SITE}/private"
SOURCE_TRACKER = os.path.join(ROOT, "alu_scrap_repair_v2.csv")
LOCK = os.path.join(ROOT, "alu_scrap_repair_v2.lock")
STATE = os.path.join(ROOT, "alu_scrap_repair_optimized.json")
BACKUP_DIR = os.path.join(os.path.dirname(ROOT), "private", "backups")
TOLERANCE = 0.01
V2_PROCESS_MARKERS = (
	"apil_custom.alu_scrap_repair_run_all.run",
	"apil_custom.alu_scrap_repair_v2.run",
)


def _site():
	if frappe.local.site != SITE:
		raise RuntimeError(f"Wrong site {frappe.local.site!r}; expected {SITE!r}")


@contextmanager
def _lock():
	"""Share V2's advisory lock to exclude its critical section."""
	os.makedirs(ROOT, exist_ok=True)
	with open(LOCK, "a+") as fh:
		try:
			fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
		except BlockingIOError as exc:
			raise RuntimeError("V2 repair currently holds the repair lock") from exc
		try:
			yield
		finally:
			fcntl.flock(fh, fcntl.LOCK_UN)


def _read_tracker():
	if not os.path.exists(SOURCE_TRACKER):
		raise RuntimeError(f"V2 tracker missing: {SOURCE_TRACKER}")
	with open(SOURCE_TRACKER, newline="") as fh:
		return {r["voucher"]: r for r in csv.DictReader(fh)}


def _read_state():
	if not os.path.exists(STATE):
		return {"version": 1, "completed": {}, "batch_in_progress": [], "batches": []}
	with open(STATE) as fh:
		state = json.load(fh)
	if state.get("version") != 1:
		raise RuntimeError("Unsupported optimized repair checkpoint version")
	state.setdefault("completed", {})
	state.setdefault("batch_in_progress", [])
	state.setdefault("batches", [])
	return state


def _write_state(state):
	tmp = STATE + ".tmp"
	with open(tmp, "w") as fh:
		json.dump(state, fh, indent=2, sort_keys=True)
		fh.flush()
		os.fsync(fh.fileno())
	os.replace(tmp, STATE)


def _v2_processes():
	try:
		lines = subprocess.run(
			["ps", "-eo", "args="], check=True, text=True, capture_output=True
		).stdout.splitlines()
	except Exception as exc:
		raise RuntimeError(f"Could not verify V2 process is stopped: {exc}") from exc
	return [line.strip() for line in lines if any(mark in line for mark in V2_PROCESS_MARKERS)]


def backup_check():
	"""Read-only integrity check for an existing ERPNext SQL dump backup."""
	files = sorted(glob.glob(os.path.join(BACKUP_DIR, "*.sql.gz")), key=os.path.getmtime, reverse=True)
	for path in files:
		if not os.path.isfile(path) or os.path.getsize(path) == 0:
			continue
		result = subprocess.run(["gzip", "-t", path], capture_output=True, text=True)
		if result.returncode == 0:
			return {
				"exists": True,
				"path": path,
				"bytes": os.path.getsize(path),
				"mtime": datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds"),
				"gzip_integrity": "pass",
			}
	return {"exists": False, "path": BACKUP_DIR, "gzip_integrity": "no valid nonempty *.sql.gz backup found"}


def _candidates():
	return frappe.db.sql(
		"""
		SELECT se.name AS voucher, se.posting_date, se.posting_time, se.creation
		FROM `tabStock Entry` se
		WHERE se.docstatus=1 AND se.company=%s AND se.purpose='Manufacture'
		  AND se.custom_extrusion_consolidated=1
		  AND se.remarks LIKE 'Auto-created from Extrusion Log%%'
		  AND EXISTS (SELECT 1 FROM `tabStock Entry Detail` sed
		              WHERE sed.parent=se.name AND sed.item_code='Al-Scrap'
		                AND sed.is_scrap_item=1)
		ORDER BY se.posting_date, se.posting_time, se.creation, se.name
		""",
		(COMPANY,),
		as_dict=True,
	)


def _active_reposts():
	return frappe.get_all(
		"Repost Item Valuation",
		filters={"company": COMPANY, "docstatus": 1, "status": ["in", ["Queued", "In Progress"]]},
		fields=["name", "status", "voucher_type", "voucher_no", "item_code", "warehouse"],
		limit_page_length=0,
	)


def _sle_rates(voucher):
	"""V2's SLE-based Al-Scrap vs billet FIFO measurement."""
	rows = frappe.db.sql(
		"""
		SELECT item_code, actual_qty, incoming_rate, outgoing_rate,
		       stock_value_difference, recalculate_rate, voucher_detail_no
		FROM `tabStock Ledger Entry`
		WHERE voucher_type='Stock Entry' AND voucher_no=%s AND is_cancelled=0
		""",
		(voucher,),
		as_dict=True,
	)
	billet = [r for r in rows if r.item_code == "Al-Billets" and flt(r.actual_qty) < 0]
	scrap = [r for r in rows if r.item_code == "Al-Scrap" and flt(r.actual_qty) > 0]
	if not billet or not scrap:
		return None, None, None, "missing active billet issue or scrap receipt SLE"
	qty = -sum(flt(r.actual_qty) for r in billet)
	scrap_qty = sum(flt(r.actual_qty) for r in scrap)
	if qty <= 0 or scrap_qty <= 0:
		return None, None, None, "invalid billet or scrap quantity"
	billet_rate = -sum(flt(r.stock_value_difference) for r in billet) / qty
	scrap_rate = sum(flt(r.incoming_rate) * flt(r.actual_qty) for r in scrap) / scrap_qty
	if abs(billet_rate - scrap_rate) > TOLERANCE:
		return billet_rate, scrap_rate, scrap_qty, "Al-Scrap rate differs from billet FIFO rate"
	if any(cint(r.recalculate_rate) != 1 for r in scrap):
		return billet_rate, scrap_rate, scrap_qty, "Al-Scrap SLE missing recalculate_rate flag"
	return billet_rate, scrap_rate, scrap_qty, ""


def _tracker_reposts(voucher):
	return frappe.get_all(
		"Repost Item Valuation",
		filters={"voucher_type": "Stock Entry", "voucher_no": voucher},
		fields=["name", "status", "docstatus", "recreate_stock_ledgers"],
		order_by="creation desc",
		limit_page_length=100,
	)


def _eligible(doc):
	return (
		doc.docstatus == 1
		and doc.company == COMPANY
		and doc._is_extrusion_manufacture()
	)


def _plan():
	tracker = _read_tracker()
	state = _read_state()
	rows = []
	for candidate in _candidates():
		v = candidate.voucher
		t = tracker.get(v)
		if not t:
			raise RuntimeError(f"New candidate absent from preserved V2 tracker: {v}; audit first")
		if t["status"] in ("verified", "already_correct") or v in state["completed"]:
			continue
		if t["status"] == "in_progress":
			# The running V2 voucher is never adopted unless it has cleanly finished.
			rate, scrap_rate, qty, reason = _sle_rates(v)
			completed = any(
				x.name == t.get("repost_id") and x.status == "Completed"
				and cint(x.docstatus) == 1 and cint(x.recreate_stock_ledgers) == 1
				for x in _tracker_reposts(v)
			)
			if not completed or reason:
				raise RuntimeError(
					f"V2 in_progress voucher requires operator review before transition: {v}; {reason}"
				)
			continue
		if t["status"] != "pending":
			raise RuntimeError(f"Tracker row is {t['status']} and requires review: {v}")
		rows.append(candidate)
	return rows, tracker, state


def audit():
	"""Read-only transition and work estimate. Does not change ERPNext or tracker."""
	_site()
	with _lock():
		processes = _v2_processes()
		active = _active_reposts()
		backup = backup_check()
		rows, tracker, state = _plan()
		print("V2 runner processes:", json.dumps(processes))
		print("Active company reposts:", json.dumps(active, default=str))
		print("Production database backup:", json.dumps(backup))
		print("Candidate tracker rows:", len(tracker))
		print("Optimized unresolved rows:", len(rows))
		print("Optimized checkpoint:", STATE)
		print("SAFE TO RUN:", not processes and not active and backup["exists"])
		return {"candidates": len(tracker), "unresolved": len(rows), "backup": backup,
			"safe": not processes and not active and backup["exists"]}


def transition(timeout_seconds=180):
	"""Wait for a V2 batch boundary and retire its runner without killing it.

	V2 holds the shared flock for a complete ``v2.run`` batch. Acquiring that
	lock therefore proves it is between batches or has exited. If the run-all
	driver is still alive between batches, it cannot enter another V2 batch
	while we hold the lock; its nonblocking lock attempt makes it exit. This
	function never signals, kills, or alters the in-progress transaction.
	"""
	_site()
	backup = backup_check()
	if not backup["exists"]:
		raise RuntimeError("No valid production SQL backup found; refusing transition")
	deadline = time.monotonic() + int(timeout_seconds)
	while True:
		try:
			with _lock():
				active = _active_reposts()
				if active:
					raise RuntimeError(
						"V2 reached a lock boundary but a repost remains queued/in progress; "
						"release the lock and let it finish: " + repr(active[:10])
					)
				while True:
					processes = _v2_processes()
					if not processes:
						print("V2 stopped at a completed batch boundary; no active repost remains.", flush=True)
						return {"transitioned": True, "active_reposts": 0}
					if time.monotonic() >= deadline:
						raise RuntimeError(
							"V2 process did not exit while the shared lock was held; "
							"releasing the lock without starting optimized work: " + repr(processes)
						)
					time.sleep(1)
		except RuntimeError as exc:
			if "currently holds the repair lock" not in str(exc):
				raise
			if time.monotonic() >= deadline:
				raise RuntimeError("Timed out waiting for a V2 batch boundary") from exc
			time.sleep(1)


def _assert_transition(confirm_v2_stopped):
	if confirm_v2_stopped != "V2_STOPPED":
		raise RuntimeError("Pass confirm_v2_stopped='V2_STOPPED' only after V2 runner has exited")
	processes = _v2_processes()
	if processes:
		raise RuntimeError("V2 runner process still exists: " + " | ".join(processes))
	active = _active_reposts()
	if active:
		raise RuntimeError("Company repost still queued/in progress; refusing overlap: " + repr(active[:10]))
	backup = backup_check()
	if not backup["exists"]:
		raise RuntimeError("No valid production SQL backup found; refusing valuation changes")


def _earliest_seed_map(vouchers):
	"""One starting timestamp for each changed item/warehouse stream."""
	sles = frappe.db.sql(
		"""
		SELECT item_code, warehouse, posting_date, posting_time, posting_datetime, creation
		FROM `tabStock Ledger Entry`
		WHERE voucher_type='Stock Entry' AND voucher_no IN %(vouchers)s
		  AND is_cancelled=0 AND actual_qty != 0
		ORDER BY posting_datetime, creation
		""",
		{"vouchers": tuple(vouchers)},
		as_dict=True,
	)
	seeds = {}
	for sle in sles:
		key = (sle.item_code, sle.warehouse)
		row = {
			"item_code": sle.item_code,
			"warehouse": sle.warehouse,
			"posting_date": str(sle.posting_date),
			"posting_time": str(sle.posting_time),
			"posting_datetime": str(sle.posting_datetime),
			"creation": str(sle.creation),
		}
		old = seeds.get(key)
		if not old or (get_datetime(row["posting_datetime"]), get_datetime(row["creation"])) < (
			get_datetime(old["posting_datetime"]), get_datetime(old["creation"])
		):
			seeds[key] = row
	if not seeds:
		raise RuntimeError("Recreated batch has no active Stock Ledger Entries")
	return seeds


def _recreate_voucher(voucher):
	doc = frappe.get_doc("Stock Entry", voucher)
	if not _eligible(doc):
		raise RuntimeError(f"Voucher no longer qualifies for ALU override: {voucher}")
	# Repost Item Valuation's native implementation is used only for the
	# transaction SLE rebuild. Its per-voucher full future/GL phases are omitted.
	repost_doc = frappe.new_doc("Repost Item Valuation")
	repost_doc.based_on = "Transaction"
	repost_doc.voucher_type = "Stock Entry"
	repost_doc.voucher_no = voucher
	repost_doc.recreate_stock_ledgers = 1
	repost_doc.posting_date = doc.posting_date
	repost_doc.posting_time = doc.posting_time
	repost_doc.company = doc.company
	repost_doc.validate()
	repost_doc.recreate_stock_ledger_entries()


def _voucher_where(pairs):
	return " OR ".join(["(gle.voucher_type=%s AND gle.voucher_no=%s)" for _ in pairs]), [v for pair in pairs for v in pair]


def _profit_components(pairs):
	if not pairs:
		return {"income": 0.0, "expenses": 0.0, "net_profit": 0.0}
	where, params = _voucher_where(pairs)
	row = frappe.db.sql(
		f"""
		SELECT
		  COALESCE(SUM(CASE WHEN a.root_type='Income' THEN gle.credit-gle.debit ELSE 0 END),0) income,
		  COALESCE(SUM(CASE WHEN a.root_type='Expense' THEN gle.debit-gle.credit ELSE 0 END),0) expenses
		FROM `tabGL Entry` gle JOIN `tabAccount` a ON a.name=gle.account
		WHERE gle.company=%s AND gle.is_cancelled=0
		  AND ({where})
		""",
		[COMPANY, *params],
		as_dict=True,
	)[0]
	income, expenses = flt(row.income), flt(row.expenses)
	return {"income": income, "expenses": expenses, "net_profit": income - expenses}


def _profit_by_voucher(pairs):
	if not pairs:
		return {}
	where, params = _voucher_where(pairs)
	rows = frappe.db.sql(
		f"""
		SELECT gle.voucher_type, gle.voucher_no,
		  COALESCE(SUM(CASE WHEN a.root_type='Income' THEN gle.credit-gle.debit ELSE 0 END),0) income,
		  COALESCE(SUM(CASE WHEN a.root_type='Expense' THEN gle.debit-gle.credit ELSE 0 END),0) expenses
		FROM `tabGL Entry` gle JOIN `tabAccount` a ON a.name=gle.account
		WHERE gle.company=%s AND gle.is_cancelled=0
		  AND ({where})
		GROUP BY gle.voucher_type, gle.voucher_no
		""",
		[COMPANY, *params],
		as_dict=True,
	)
	return {
		f"{r.voucher_type}::{r.voucher_no}": {"income": flt(r.income), "expenses": flt(r.expenses)}
		for r in rows
	}


def _verify_finished_goods(vouchers):
	"""Check each finished row against its active target SLE value and rate."""
	rows = frappe.db.sql(
		"""
		SELECT sed.parent, sed.name detail, sed.item_code, sed.transfer_qty,
		       sed.valuation_rate row_rate, sed.basic_amount row_amount,
		       sle.incoming_rate, sle.stock_value_difference, sle.actual_qty,
		       sle.warehouse, sle.posting_datetime, sle.creation, sle.stock_value,
		       sle.qty_after_transaction, sle.stock_queue
		FROM `tabStock Entry Detail` sed
		JOIN `tabStock Ledger Entry` sle ON sle.voucher_type='Stock Entry'
		  AND sle.voucher_no=sed.parent AND sle.voucher_detail_no=sed.name
		  AND sle.is_cancelled=0 AND sle.actual_qty>0
		WHERE sed.parent IN %(vouchers)s AND sed.is_finished_item=1
		""",
		{"vouchers": tuple(vouchers)},
		as_dict=True,
	)
	by_voucher = {v: [] for v in vouchers}
	for row in rows:
		by_voucher.setdefault(row.parent, []).append(row)
	issues = []
	for voucher in vouchers:
		if not by_voucher.get(voucher):
			issues.append(f"{voucher}: missing active finished-goods SLE")
			continue
		for r in by_voucher[voucher]:
			if abs(flt(r.row_rate) - flt(r.incoming_rate)) > TOLERANCE:
				issues.append(f"{voucher}/{r.item_code}: SED and SLE valuation rates differ")
			if get_valuation_method(r.item_code) != "FIFO":
				issues.append(f"{voucher}/{r.item_code}: non-FIFO finished item needs review")
				continue
			previous = frappe.db.sql(
				"""SELECT qty_after_transaction, stock_value, stock_queue
				FROM `tabStock Ledger Entry`
				WHERE item_code=%s AND warehouse=%s AND is_cancelled=0
				  AND (posting_datetime < %s OR (posting_datetime = %s AND creation < %s))
				ORDER BY posting_datetime DESC, creation DESC LIMIT 1""",
				(r.item_code, r.warehouse, r.posting_datetime, r.posting_datetime, r.creation),
				as_dict=True,
			)
			prev = previous[0] if previous else frappe._dict()
			queue = json.loads(prev.get("stock_queue") or "[]")
			fifo = FIFOValuation(queue)
			_, before_queue_value = fifo.get_total_stock_and_value()
			fifo.add_stock(qty=flt(r.actual_qty), rate=flt(r.incoming_rate))
			_, after_queue_value = fifo.get_total_stock_and_value()
			expected_delta = after_queue_value - before_queue_value
			if abs(flt(r.stock_value_difference) - expected_delta) > TOLERANCE:
				issues.append(f"{voucher}/{r.item_code}: finished-goods FIFO stock value does not reconcile")
			if abs(flt(r.stock_value) - (flt(prev.get("stock_value")) + expected_delta)) > TOLERANCE:
				issues.append(f"{voucher}/{r.item_code}: finished-goods running stock value does not reconcile")
			if abs(flt(r.qty_after_transaction) - (flt(prev.get("qty_after_transaction")) + flt(r.actual_qty))) > TOLERANCE:
				issues.append(f"{voucher}/{r.item_code}: finished-goods running quantity does not reconcile")
	return issues


def _verify_gl_balance(vouchers):
	if not vouchers:
		return []
	rows = frappe.db.sql(
		"""
		SELECT voucher_no, COUNT(*) entries, SUM(debit) debit, SUM(credit) credit
		FROM `tabGL Entry`
		WHERE company=%(company)s AND voucher_type='Stock Entry' AND voucher_no IN %(vouchers)s
		  AND is_cancelled=0 GROUP BY voucher_no
		""",
		{"company": COMPANY, "vouchers": tuple(vouchers)},
		as_dict=True,
	)
	by_voucher = {r.voucher_no: r for r in rows}
	return [
		f"{v}: GL unbalanced or missing"
		for v in vouchers
		if v not in by_voucher or abs(flt(by_voucher[v].debit) - flt(by_voucher[v].credit)) > TOLERANCE
	]


def _verify_gl_pairs(pairs):
	issues = []
	accounts = get_warehouse_account_map(COMPANY)
	def totals(rows):
		result = {}
		for row in rows:
			key = (row.get("account"), row.get("cost_center"), row.get("project"))
			amounts = result.setdefault(key, [0.0, 0.0])
			amounts[0] += flt(row.get("debit"))
			amounts[1] += flt(row.get("credit"))
		return result
	for doctype, name in pairs:
		doc = frappe.get_doc(doctype, name)
		expected = totals(toggle_debit_credit_if_negative(doc.get_gl_entries(accounts)) or [])
		actual = totals(get_voucherwise_gl_entries([(doctype, name)], doc.posting_date).get((doctype, name), []))
		if any(
			abs(x - y) > TOLERANCE
			for key in expected.keys() | actual.keys()
			for x, y in zip(expected.get(key, [0.0, 0.0]), actual.get(key, [0.0, 0.0]))
		):
			issues.append(f"{doctype} {name}: posted GL differs from expected GL")
	return issues


def _verify_bins(seeds):
	"""Reconcile the resulting Bin quantity to its complete active SLE stream."""
	issues = []
	for item_code, warehouse in seeds:
		row = frappe.db.sql(
			"""
			SELECT b.actual_qty bin_qty,
			       COALESCE(SUM(sle.actual_qty),0) ledger_qty,
			       (SELECT qty_after_transaction FROM `tabStock Ledger Entry`
			        WHERE item_code=%s AND warehouse=%s AND is_cancelled=0
			        ORDER BY posting_datetime DESC, creation DESC LIMIT 1) last_qty
			FROM `tabBin` b
			LEFT JOIN `tabStock Ledger Entry` sle
			  ON sle.item_code=b.item_code AND sle.warehouse=b.warehouse AND sle.is_cancelled=0
			WHERE b.item_code=%s AND b.warehouse=%s
			GROUP BY b.actual_qty
			""",
			(item_code, warehouse, item_code, warehouse),
			as_dict=True,
		)
		if not row:
			issues.append(f"{item_code} @ {warehouse}: Bin missing")
			continue
		r = row[0]
		if abs(flt(r.bin_qty) - flt(r.ledger_qty)) > TOLERANCE:
			issues.append(f"{item_code} @ {warehouse}: Bin quantity differs from active SLE total")
		if r.last_qty is not None and abs(flt(r.bin_qty) - flt(r.last_qty)) > TOLERANCE:
			issues.append(f"{item_code} @ {warehouse}: Bin quantity differs from final SLE balance")
	return issues


def _process_batch(vouchers, state):
	start = time.monotonic()
	# Preserve the batch intent for manual investigation after a partial commit.
	state["batch_in_progress"] = list(vouchers)
	state["batch_started_at"] = datetime.now().isoformat(timespec="seconds")
	_write_state(state)
	old_repost_flag = getattr(frappe.flags, "through_repost_item_valuation", False)
	frappe.flags.through_repost_item_valuation = True
	try:
		for voucher in vouchers:
			_recreate_voucher(voucher)

		seeds = _earliest_seed_map(vouchers)
		first = next(iter(seeds.values()))
		# ERPNext's native update_entries_after handles FIFO state, dependent stock
		# vouchers and the SLE dependency graph. The multi-seed map lets that graph
		# be traversed once for the union of affected streams.
		updated = update_entries_after(
		{
			"item_code": first["item_code"],
			"warehouse": first["warehouse"],
			"posting_date": first["posting_date"],
			"posting_time": first["posting_time"],
			"creation": first["creation"],
			"item_wh_wise_last_posted_sle": {str(k): v for k, v in seeds.items()},
			"repost_affected_transaction": set(),
		},
		allow_negative_stock=True,
		)

	# Repost GL once for the union of the directly rebuilt and ledger-dependent
	# vouchers. Snapshot P&L effect only for those vouchers, excluding unrelated
	# company activity from the impact calculation.
		gl_vouchers = {("Stock Entry", v) for v in vouchers}
		# update_entries_after intentionally omits changed SLEs in its primary
		# item/warehouse stream from repost_affected_transaction. Ask ERPNext's
		# stock voucher query for the future vouchers of each exact seed pair so
		# those same-stream GL changes are included too.
		for seed in seeds.values():
			gl_vouchers.update(
				get_future_stock_vouchers(
					seed["posting_date"],
					seed["posting_time"],
					for_warehouses=[seed["warehouse"]],
					for_items=[seed["item_code"]],
					company=COMPANY,
				)
			)
		gl_vouchers.update(tuple(x) for x in updated.repost_affected_transaction)
		gl_vouchers = sorted(gl_vouchers)
		gl_keys = [f"{doctype}::{name}" for doctype, name in gl_vouchers]
		pi_enabled = cint(erpnext.is_perpetual_inventory_enabled(COMPANY))
		zero_profit = {"income": 0.0, "expenses": 0.0, "net_profit": 0.0}
		profit_before = _profit_components(gl_vouchers) if pi_enabled else zero_profit
		before_by_voucher = _profit_by_voucher(gl_vouchers) if pi_enabled else {}
		if pi_enabled:
			for key in gl_keys:
				state.setdefault("profit_baseline", {}).setdefault(
					key, before_by_voucher.get(key, {"income": 0.0, "expenses": 0.0})
				)
			_write_state(state)
		if pi_enabled:
			repost_gle_for_stock_vouchers(gl_vouchers, min(state["posting_dates"][v] for v in vouchers), COMPANY)
		profit_after = _profit_components(gl_vouchers) if pi_enabled else zero_profit
		after_by_voucher = _profit_by_voucher(gl_vouchers) if pi_enabled else {}
		for key in gl_keys:
			state.setdefault("profit_latest", {})[key] = after_by_voucher.get(
				key, {"income": 0.0, "expenses": 0.0}
			)
		state.setdefault("gl_affected", [])
		state["gl_affected"] = [
			list(x) for x in sorted({tuple(x) for x in state["gl_affected"]} | set(gl_vouchers))
		]

		issues = []
		for voucher in vouchers:
			billet, scrap, qty, reason = _sle_rates(voucher)
			if reason:
				issues.append(f"{voucher}: {reason}")
		issues.extend(_verify_finished_goods(vouchers))
		issues.extend(_verify_bins(seeds))
		if pi_enabled:
			issues.extend(_verify_gl_pairs(gl_vouchers))
		if issues:
			raise RuntimeError("Batch verification failed: " + "; ".join(issues[:30]))

		frappe.db.commit()
		batch_record = {
		"vouchers": list(vouchers),
		"seed_item_warehouses": len(seeds),
		"seed_pairs": [list(x) for x in seeds],
		"gl_vouchers": len(gl_vouchers),
		"started_at": state["batch_started_at"],
		"seconds": round(time.monotonic() - start, 1),
		"profit_before": profit_before,
		"profit_after": profit_after,
		"profit_delta": {
			k: round(profit_after[k] - profit_before[k], 2) for k in ("income", "expenses", "net_profit")
		},
		}
		state["batches"].append(batch_record)
		for voucher in vouchers:
			billet, scrap, qty, _ = _sle_rates(voucher)
			state["completed"][voucher] = {
			"billet_fifo_rate": billet,
			"scrap_rate": scrap,
			"scrap_qty": qty,
			"batch": len(state["batches"]),
			"verified_at": datetime.now().isoformat(timespec="seconds"),
			}
		state["batch_in_progress"] = []
		state.pop("batch_started_at", None)
		_write_state(state)
		return batch_record
	finally:
		frappe.flags.through_repost_item_valuation = old_repost_flag


def run(batch_size=50, confirm_v2_stopped=""):
	"""Run at most one chronological batch; safe to invoke repeatedly to resume."""
	_site()
	batch_size = int(batch_size)
	if not 1 <= batch_size <= 100:
		raise ValueError("batch_size must be in 1..100")
	with _lock():
		_assert_transition(confirm_v2_stopped)
		rows, tracker, state = _plan()
		if not state.get("posting_dates"):
			state["posting_dates"] = {r["voucher"]: r["posting_date"] for r in tracker.values()}
			_write_state(state)
		# ERPNext commits GL chunks independently; replay safety is unproven.
		if state["batch_in_progress"]:
			raise RuntimeError("Interrupted optimized batch requires manual recovery; automatic replay disabled")
		else:
			vouchers = [r.voucher for r in rows if r.voucher not in state["completed"]][:batch_size]
		if not vouchers:
			print("No unresolved vouchers. Check status() for final counts and profit impact.", flush=True)
			return status()
		try:
			record = _process_batch(vouchers, state)
		except Exception:
			frappe.db.rollback()
			print("BATCH FAILED; checkpoint retains batch_in_progress for manual recovery; do not replay", flush=True)
			traceback.print_exc()
			raise
		print("BATCH VERIFIED:", json.dumps(record, sort_keys=True), flush=True)
		return record


def status():
	"""Read-only checkpoint/tracker counts and cumulative measured profit delta."""
	_site()
	tracker = _read_tracker()
	state = _read_state()
	counts = Counter(r["status"] for r in tracker.values())
	profit_delta = 0.0
	for voucher_key, baseline in state.get("profit_baseline", {}).items():
		latest = state.get("profit_latest", {}).get(voucher_key, baseline)
		profit_delta += (flt(latest.get("income")) - flt(baseline.get("income"))) - (
			flt(latest.get("expenses")) - flt(baseline.get("expenses"))
		)
	print("V2 tracker counts (preserved):", dict(counts))
	print("Optimized completed:", len(state["completed"]))
	print("Optimized in progress:", state.get("batch_in_progress", []))
	print("Optimized batches:", len(state["batches"]))
	print("Measured P&L delta attributable to reposted vouchers so far (KES):", round(profit_delta, 2))
	return {
		"tracker_counts": dict(counts),
		"optimized_completed": len(state["completed"]),
		"batch_in_progress": state.get("batch_in_progress", []),
		"batches": len(state["batches"]),
		"measured_net_profit_delta": round(profit_delta, 2),
	}


def verify():
	"""Final read-only checks across every resolved tracker candidate.

	Requires all pending rows to have a completed optimized checkpoint (or have
	been resolved by V2 before transition). Reports actual attributable P&L
	change from the baseline GL of each voucher, without mixing in other company
	activity.
	"""
	_site()
	tracker = _read_tracker()
	state = _read_state()
	candidates = _candidates()
	def resolved(voucher):
		row = tracker[voucher]
		if row["status"] in ("verified", "already_correct") or voucher in state["completed"]:
			return True
		if row["status"] == "in_progress":
			_, _, _, reason = _sle_rates(voucher)
			return not reason and any(
				x.name == row.get("repost_id") and x.status == "Completed"
				and cint(x.docstatus) == 1 and cint(x.recreate_stock_ledgers) == 1
				for x in _tracker_reposts(voucher)
			)
		return False

	expected = [
		r.voucher
		for r in candidates
		if resolved(r.voucher)
	]
	missing = [
	r.voucher
	for r in candidates
	if not resolved(r.voucher)
	]
	if missing:
		print("UNRESOLVED:", len(missing), "first:", missing[:20])
		return {"complete": False, "unresolved": len(missing)}
	issues = []
	for voucher in expected:
		billet, scrap, qty, reason = _sle_rates(voucher)
		if reason:
			issues.append(f"{voucher}: {reason}")
	issues.extend(_verify_finished_goods(expected))
	if state.get("batches"):
		seed_pairs = set()
		for batch in state["batches"]:
			for pair in batch.get("seed_pairs", []):
				seed_pairs.add(tuple(pair))
		issues.extend(_verify_bins(seed_pairs))
	pi_enabled = cint(erpnext.is_perpetual_inventory_enabled(COMPANY))
	if pi_enabled:
		issues.extend(_verify_gl_pairs([tuple(x) for x in state.get("gl_affected", [])]))
	profit_delta = 0.0
	for voucher_key, baseline in state.get("profit_baseline", {}).items():
		latest = state.get("profit_latest", {}).get(voucher_key, baseline)
		profit_delta += (flt(latest.get("income")) - flt(baseline.get("income"))) - (
			flt(latest.get("expenses")) - flt(baseline.get("expenses"))
		)
	print("Resolved candidates:", len(expected), "/", len(candidates))
	print("Al-Scrap / FIFO and finished-goods issues:", len(issues))
	print("GL affected vouchers verified:", len(state.get("gl_affected", [])) if pi_enabled else "perpetual inventory disabled")
	print("Measured attributable net-profit impact (KES):", round(profit_delta, 2))
	if issues:
		print("ISSUES:", json.dumps(issues[:100]))
	return {"complete": not issues, "resolved": len(expected), "candidates": len(candidates),
		"issues": issues, "measured_net_profit_delta": round(profit_delta, 2)}
