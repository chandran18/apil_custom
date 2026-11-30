"""Pure stock movement/cost planning; never changes a database."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def number(value):
    try:
        result = Decimal(str(0 if value in (None, '') else value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError('Invalid quantity or gas rate.')
    if not result.is_finite() or result < 0:
        raise ValueError('Quantities and gas rates must be finite and non-negative.')
    return result


def gas_cost(kg, rate, precision=2):
    qty, price = number(kg), number(rate)
    if qty and not price:
        raise ValueError('Enter Gas Cost per Kg when gas was consumed.')
    return (qty * price).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)


def plan_transfer(allocations, evidence, source_warehouse, target_warehouse):
    if not source_warehouse or not target_warehouse or source_warehouse == target_warehouse:
        raise ValueError('Select different ageing and finished-goods warehouses.')
    movements, staging = {}, {}
    already_finished = Decimal(0)
    for allocation in allocations:
        proof = evidence[allocation['source_extrusion_fg_row']]
        if proof['docstatus'] != 1:
            raise ValueError('Submit the source manufacture Stock Entry before completing ageing.')
        if proof['item'] != allocation['item']:
            raise ValueError('Source Stock Entry item does not match the ageing allocation.')
        loaded = number(allocation['loaded_pieces'])
        produced = number(proof['produced_pieces'])
        stock_qty = number(proof['stock_qty'])
        if loaded <= 0 or loaded != loaded.to_integral_value() or produced <= 0 or stock_qty <= 0:
            raise ValueError('Source output must be positive and loaded pieces must be whole.')
        if loaded > produced:
            raise ValueError('Allocated pieces exceed the source manufacture output.')
        warehouse = proof['warehouse']
        if warehouse not in (source_warehouse, target_warehouse):
            raise ValueError('Source output is in ' + warehouse + ', not the ageing or finished-goods warehouse.')
        key = (proof['item'], proof['stock_uom'])
        qty = loaded * stock_qty / produced
        row = movements.setdefault(key, {'item_code': key[0], 'stock_uom': key[1], 'qty': Decimal(0), 'pieces': Decimal(0)})
        row['qty'] += qty
        row['pieces'] += loaded
        if warehouse == target_warehouse:
            row = staging.setdefault(key, {'item_code': key[0], 'stock_uom': key[1], 'qty': Decimal(0), 'pieces': Decimal(0)})
            row['qty'] += qty
            row['pieces'] += loaded
            already_finished += loaded
    return list(movements.values()), list(staging.values()), int(already_finished)
