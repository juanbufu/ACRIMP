"""Past-information-only cache selection over one shared, bounded local pool.

The primary objective is historical missing proof positions times 36 wire bytes.
Admission is already authenticated: migration is a churn tie-break, not an
invented network or CPU saving. No method claims global optimality.
"""

from collections import Counter
from itertools import combinations

from .core import required_positions


def select_cache(method: str, base: int, capacity: int, current: set[int],
                 available: set[int], history: list[list[int]],
                 recent_order: list[int], pool_size: int = 10) -> tuple[set[int], dict]:
    """Select authenticated positions. ``recent_order`` is oldest to newest.

    Frequency counts a target leaf and its siblings on the path to the root,
    using only topology and observed batches. The pool takes half the worst
    residents and half the best outsiders; all other residents stay frozen.
    The original unchanged cache is always eligible, even outside that pool.
    """
    if method not in {"lru", "greedy", "two_swap", "joint"}:
        raise ValueError("unknown cache policy")
    if base < 1 or base & (base - 1) or capacity < 0 or pool_size < 0:
        raise ValueError("invalid base, capacity or pool size")
    if not current <= available or len(current) > capacity:
        raise ValueError("current cache must fit and be available")
    if any(p <= 1 or p >= 2 * base for p in available):
        raise ValueError("available positions must exclude root and be in tree")
    if any(t < 0 or t >= base for batch in history for t in batch):
        raise ValueError("historical target outside tree")

    if method == "lru":
        last = {pos: index for index, pos in enumerate(recent_order)}
        selected = set(sorted(available, key=lambda p: (-last.get(p, -1), p))[:capacity])
        return selected, {
            "candidate_pool": [], "frozen": [], "initial_cache": sorted(current),
            "initial_score_bytes": None, "score_bytes": None,
            "admitted": len(selected - current), "evaluated_sets": 0,
            "score_requests": 0, "history_unique_batches": 0, "iterations": 0,
            "objective": "recency_then_position", "pool_ranking": None,
            "global_optimality_claimed": False,
        }

    frequency = Counter()
    for batch in history:
        needed = set()
        for target in batch:
            pos = base + target
            if pos > 1:
                needed.add(pos)
            while pos > 1:
                needed.add(pos ^ 1)
                pos //= 2
        frequency.update(needed)
    rank = lambda pos: (-frequency[pos], pos)
    original = set(current)
    filled = set(current)
    filled.update(sorted(available - filled, key=rank)[:capacity - len(filled)])
    half = pool_size // 2
    removable = sorted(filled, key=lambda p: (frequency[p], -p))[:half]
    additions = sorted(available - filled, key=rank)[:half]
    pool = set(removable + additions)
    frozen = filled - pool
    batches = Counter(tuple(sorted(set(batch))) for batch in history)
    scores = {}
    requests = 0

    def objective(nodes):
        nonlocal requests
        requests += 1
        key = frozenset(nodes)
        if key not in scores:
            scores[key] = sum(36 * count * len(required_positions(base, list(batch), set(key)))
                              for batch, count in batches.items())
        return scores[key], len(key - original), tuple(sorted(key))

    initial_score = objective(filled)[0]
    selected = filled
    iterations = 0
    if method == "joint":
        ordered = sorted(pool)
        best = objective(selected)
        for size in range(min(len(ordered), capacity - len(frozen)) + 1):
            for subset in combinations(ordered, size):
                candidate = frozen | set(subset)
                score = objective(candidate)
                if score < best:
                    selected, best = candidate, score
    else:
        width = 1 if method == "greedy" else 2
        while True:
            best = objective(selected)
            winner = selected
            residents = sorted(selected & pool)
            outsiders = sorted(pool - selected)
            for drops in range(min(width, len(residents)) + 1):
                for adds in range(min(width, len(outsiders)) + 1):
                    if not drops and not adds or len(selected) - drops + adds > capacity:
                        continue
                    for removed in combinations(residents, drops):
                        remaining = selected - set(removed)
                        for admitted in combinations(outsiders, adds):
                            candidate = remaining | set(admitted)
                            score = objective(candidate)
                            if score < best:
                                winner, best = candidate, score
            if winner == selected:
                break
            selected = winner
            iterations += 1
    if objective(original) < objective(selected):
        selected = original
    final_score = objective(selected)[0]
    return selected, {
        "candidate_pool": sorted(pool), "frozen": sorted(frozen),
        "initial_cache": sorted(filled), "initial_score_bytes": initial_score,
        "score_bytes": final_score, "admitted": len(selected - original),
        "evaluated_sets": len(scores), "score_requests": requests,
        "history_unique_batches": len(batches), "iterations": iterations,
        "objective": "past_missing_proof_bytes_then_admissions_then_sorted_positions",
        "pool_ranking": "past_batch_target_leaf_and_path_sibling_frequency",
        "global_optimality_claimed": False,
    }
