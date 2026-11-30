"""Pure, deterministic pending-balance and FIFO allocation logic."""
from collections import OrderedDict
from decimal import Decimal, InvalidOperation


def pieces(value):
    try:
        number = Decimal(str(0 if value in (None, "") else value))
    except (InvalidOperation, ValueError):
        raise ValueError("Pieces must be a whole number.")
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise ValueError("Pieces must be a non-negative whole number.")
    return int(number)


def pending(sources, baseline, allocated, stock=None):
    """Pending pieces, capped by stock still physically available per source warehouse."""
    groups = OrderedDict()
    available = dict(stock or {}) if stock is not None else None
    for source in sources:
        key = source["source_extrusion_fg_row"]
        free = max(0, pieces(source["produced_pieces"]) - pieces(baseline.get(key, 0)) - pieces(allocated.get(key, 0)))
        if available is not None:
            stock_key = (source["item"], source.get("output_warehouse"))
            free = min(free, max(0, int(available.get(stock_key, 0))))
            available[stock_key] = max(0, int(available.get(stock_key, 0)) - free)
        if not free:
            continue
        group_key = (source["item"], source.get("cut_length") or "")
        group = groups.setdefault(group_key, {
            "item": group_key[0], "cut_length": group_key[1],
            "pending_pieces": 0, "sources": []
        })
        group["pending_pieces"] += free
        group["sources"].append(dict(source, free_pieces=free))
    return list(groups.values())


def allocate(sources, baseline, allocated, requests, stock=None):
    groups = pending(sources, baseline, allocated, stock)
    indexed = {(g["item"], g["cut_length"]): g for g in groups}
    selected, allocations, seen = [], [], set()
    for request in requests:
        qty = pieces(request.get("aged_pieces"))
        if not qty:
            continue
        key = (request.get("item"), request.get("cut_length") or "")
        if key in seen:
            raise ValueError("Each item and length must appear only once.")
        seen.add(key)
        group = indexed.get(key)
        available = group["pending_pieces"] if group else 0
        if qty > available:
            raise ValueError(f"{key[0]} ({key[1]}): {qty} selected but only {available} pieces are pending.")
        selected.append({"item": key[0], "cut_length": key[1],
                         "pending_pieces": available, "aged_pieces": qty})
        remaining = qty
        for source in group["sources"]:
            take = min(remaining, source["free_pieces"])
            if take:
                allocations.append(dict(source, loaded_pieces=take))
                remaining -= take
            if not remaining:
                break
    if not selected:
        raise ValueError("Enter the quantity aged for at least one item.")
    return selected, allocations
