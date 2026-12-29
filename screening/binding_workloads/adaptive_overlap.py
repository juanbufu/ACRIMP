"""Page admission with neighborhood overlap discounted against a uniform shard draw."""

import sys
from array import array

from screening.daily_binding import replay as r

from . import omit, policies

MODES = ("overlap", "overlap-count", "overlap-exact", "overlap-unit", "overlap-now")


class Overlap(policies.WorkloadClient):
    def __init__(self, kind):
        super().__init__(kind, 0)
        # Reserve for a 256-bit Python integer at every slot, even when empty.
        self.recent = [0] * 32
        self.size += sys.getsizeof(self.recent) + len(self.recent) * sys.getsizeof(
            (1 << 256) - 1
        )
        self.weights = array("d", [0]) * 256
        self.size += sys.getsizeof(self.weights)
        self.peak = self.size
        self.estimate = 16384

    def store(self, prefix, page, root, hint=None):
        super().store(prefix, page, root, hint)
        self.estimate += (len(page) - self.estimate) / 8

    def inspect(self, keys):
        prefixes = {key[0] for key in keys}
        current = sum(1 << s for s in prefixes)
        for s in prefixes:
            self.weights[s] = 0
        for old in self.recent:
            common = old & current
            if not common:
                continue
            if self.kind == "overlap-exact":
                weight = float(old == current)
            elif self.kind == "overlap-count":
                weight = 1.0
            else:
                product = len(prefixes) * old.bit_count() / 256
                expected = product / (len(prefixes) + old.bit_count() - product)
                jaccard = common.bit_count() / (old | current).bit_count()
                weight = (
                    max(0.0, jaccard - expected) / (1 - expected) if expected < 1 else 0
                )
            while common and weight:
                bit = common & -common
                self.weights[bit.bit_length() - 1] += weight
                common ^= bit
        self.recent[self.t % len(self.recent)] = current

    def mode(self, s, keys):
        self.touch[s] = self.t
        if self.pages[s] is not None:
            return b"C"
        missing = sum(not self.has_key(key) for key in keys)
        unit = 440 if self.kind == "overlap-unit" else self.avg_point[s]
        history = 0 if self.kind == "overlap-now" else self.weights[s]
        return b"F" if (1 + history) * missing * (19 + unit) >= self.estimate else b"P"


def execute(row, client, memo, state, history):
    start = r.NOW()
    client.inspect(row.q)
    inspect_ns = r.NOW() - start
    result = omit.execute(row, client, memo, state, history)
    result["client_ns"] += inspect_ns
    return result
