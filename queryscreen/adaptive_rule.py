"""Select an authenticated query representation before constructing a reply.

Inputs are public counts n (source receivers), q (roster addresses), methods
cached under this exact source commitment, and the expected remaining uses
of this same directory. Set expected_uses to one unless the service has a
declared cadence or a predictor based on past requests. Actual wire accounting
always charges the full first transmission.

Scores estimate the method-dependent bytes only. Random address prefixes and
standard Bloom occupancy predict spurious openings. Gzip gap-code overhead
and an approximate hit rate come from the April 1 calibration window only.
The sparse-tree cost approximation counts adjacency explicitly: paired gap
witnesses share most of a path. A skewed address distribution, different hit
prevalence, or a wrong reuse forecast can change the crossover. No result,
alternative proof, filter, or directory is needed at choice time.
"""
import math

METHODS = ('boundary', 'p16', 'p24', 'p32', 'bloom8', 'bloom12', 'bloom16', 'exact')
# April 1 compressed sorted directory bytes, from the completed first screen.
CALIBRATION_N = 74275
CALIBRATION_DIRECTORY = {16: 21199, 24: 100744, 32: 184447, 160: 1410039}
PREFIX_WIDTH = {'p16': 16, 'p24': 24, 'p32': 32, 'exact': 160}


def _gap_entropy(n, bits):
    mean = 2**bits / n
    return math.log2(1 + mean) + mean * math.log1p(1 / mean) / math.log(2)


def _directory_bytes(n, bits):
    """Entropy scales with key width and population. Preserve measured overhead."""
    per_key = CALIBRATION_DIRECTORY[bits] / CALIBRATION_N
    estimate = n * per_key * _gap_entropy(n, bits) / _gap_entropy(CALIBRATION_N, bits)
    return max(21, min(estimate, 21 + n * (bits // 8)))


def _proof_bytes(n, leaves, groups):
    # 52-byte leaf, compressed index/length framing; 32-byte sibling plus position.
    # Adjacent neighbors of one negative query contribute one group of openings.
    if groups == 0:
        return 64
    frontier = groups * max(0, math.log2(n / groups) - 0.8)
    return 64 + 57 * leaves + 35 * frontier


def scores(n, q, cached=(), methods=METHODS, *, expected_uses=1):
    """Return estimated bytes for each allowed action, excluding shared payload."""
    if n < 1 or q < 0 or not math.isfinite(expected_uses) or expected_uses < 1:
        raise ValueError('require positive source and reuse count, and nonnegative roster')
    # Calibrated hit fraction (795/32805) scales with available source addresses.
    hits = min(n, q, q * (795 / 32805) * (n / CALIBRATION_N))
    misses = q - hits
    out = {}
    for method in methods:
        if method == 'boundary' or method in ('bloom8', 'bloom12', 'bloom16'):
            positives = misses
            directory = 0
            if method != 'boundary':
                bits = int(method[5:])
                probes = round(bits * math.log(2))
                positives *= (-math.expm1(-probes / bits))**probes
                directory = 20 + math.ceil(n * bits / 8)
            # Each positive miss requires two adjacent authenticated leaves.
            leaves = hits + (n - hits) * -math.expm1(-2 * positives / n)
            groups = hits + (leaves - hits) / 2
        elif method in PREFIX_WIDTH:
            bits = PREFIX_WIDTH[method]
            directory = _directory_bytes(n, bits)
            leaves = hits + (n - hits) * -math.expm1(-q / 2**bits)
            groups = leaves
        else:
            raise ValueError(f'unknown method {method}')
        if method in cached and method != 'boundary':
            directory = 32
        else:
            directory /= expected_uses
        out[method] = directory + _proof_bytes(n, leaves, groups)
    return out


def choose(n, q, cached=(), methods=METHODS, *, expected_uses=1):
    """Choose the lowest estimated method-specific wire cost, in stable tie order."""
    cost = scores(n, q, cached, methods, expected_uses=expected_uses)
    return min(cost, key=cost.get)
