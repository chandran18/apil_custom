"""Resume all pending ALU valuations using the already-verified ERPNext V2 repair.

This is NOT a fast consolidated repost engine. It deliberately preserves V2's
transaction-level stock and GL verification, stopping on any anomaly.

Install in apps/apil_custom/apil_custom/alu_scrap_repair_run_all.py.
Run: bench --site erp.aluproductindustries.com execute apil_custom.alu_scrap_repair_run_all.run
"""
import time
from collections import Counter
from apil_custom import alu_scrap_repair_v2 as v2


def run():
    v2._site()
    rounds = 0
    while True:
        tracker = v2._read()
        if not tracker:
            raise RuntimeError('V2 tracker absent: refusing to create an unaudited repair run')
        counts = Counter(row['status'] for row in tracker.values())
        pending = counts.get('pending', 0)
        print('ALU REPAIR PROGRESS', dict(counts), flush=True)
        if pending == 0:
            print('NO PENDING: all tracker rows resolved or require review', flush=True)
            return dict(counts)
        blocking = [row for row in tracker.values() if row['status'] not in ('pending', *v2.DONE)]
        if blocking:
            print('STOP: unresolved failed/review/in_progress records:',
                  [(r['voucher'], r['status'], r.get('reason', '')) for r in blocking[:5]], flush=True)
            return dict(counts)
        start = time.monotonic()
        v2.run(limit=20)
        new_tracker = v2._read()
        new_counts = Counter(row['status'] for row in new_tracker.values())
        new_pending = new_counts.get('pending', 0)
        rounds += 1
        print('BATCH', rounds, 'pending', pending, '->', new_pending,
              'elapsed_seconds', round(time.monotonic() - start, 1), flush=True)
        if new_pending >= pending:
            print('STOP: no progress, inspect V2 tracker/status', flush=True)
            return dict(new_counts)
