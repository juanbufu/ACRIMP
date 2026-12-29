import unittest
from unittest.mock import patch

from acrimp.core import make_response

from queryscreen.adaptive_bench import (WIDTHS, addr, build_method, build_source, measure,
                                        prepare_query, read_directory)


class AdaptiveWireTests(unittest.TestCase):
    def setUp(self):
        self.keys = [bytes.fromhex(prefix) + bytes(17) for prefix in ["010201", "010202", "020401"]]
        self.rows = [dict(chain_id=1, transaction_hash=str(i), log_index=0, block_number=i,
                          token_address="test", to=addr(k)) for i, k in enumerate(self.keys)]
        self.source = build_source(self.rows)
        self.query = prepare_query(self.rows, [self.keys[0], b"\x01\x02\x03" + bytes(17)], "v")

    def test_cold_and_retained_cache_results_and_accounting(self):
        for name, width in WIDTHS.items():
            with self.subTest(name=name):
                built = build_method(self.source, name)
                if width:
                    with self.assertRaises(ValueError):
                        measure(self.source, built, self.query, cached=True)
                cold = measure(self.source, built, self.query)
                hot = measure(self.source, built, self.query, cached=True)
                self.assertEqual(cold["result_rows"], 1)
                self.assertEqual(hot["result_rows"], 1)
                self.assertEqual(hot["proof_bytes"], cold["proof_bytes"])
                self.assertEqual(hot["directory_bytes"], 33 if width else 0)
                for r in [cold, hot]:
                    self.assertEqual(r["total_bytes"], sum(v for k, v in r.items()
                                                           if k.endswith("_bytes") and k != "total_bytes"))

    def test_missing_matching_leaf_is_rejected_even_with_valid_tree_root(self):
        for name in WIDTHS:
            built = build_method(self.source, name)
            # Valid proof of the wrong set of leaves for the requested roster.
            with self.subTest(name=name), patch(
                "queryscreen.adaptive_bench.make_response", return_value=make_response(self.source.tree, [], {})
            ), self.assertRaises(ValueError):
                measure(self.source, built, self.query)

    def test_tampered_directory_and_stale_reference(self):
        for name in ["p16", "bloom12"]:
            built = build_method(self.source, name)
            measure(self.source, built, self.query)
            anchor = dict(self.source.context, method=name, dir_sha=built.digest)
            reference = b"R" + bytes.fromhex(built.digest)
            for field, ctx in [(b"D" + bytes(len(built.packet)), anchor),
                               (reference, dict(anchor, root="00"*32)),
                               (b"R" + bytes(32), anchor)]:
                with self.assertRaises(ValueError):
                    read_directory(field, ctx, built.retained)
