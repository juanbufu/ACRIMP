"""Bound directory purchases to one P24 packet per unchanged source window.

The boundary method needs no directory and never evicts P24. For every request
reuse the April 1 calibrated estimates restricted to the boundary and P24
actions. Once bought, P24 incurs only a reference on future queries. Very
small later queries can still use the boundary while retaining P24.
"""
from queryscreen.adaptive_rule import choose


def choose_sticky(n, q, slot):
    """Return the query method. The caller retains slot on a boundary response."""
    if isinstance(slot, str) or slot is None:
        has_p24 = slot == 'p24'
    else:
        has_p24 = 'p24' in slot
    return choose(n, q, cached=('p24',) if has_p24 else (), methods=('boundary', 'p24'))
