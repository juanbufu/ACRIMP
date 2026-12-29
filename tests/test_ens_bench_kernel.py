import hmac
import unittest

from screening.binding_workloads import ens_bench_kernel as ens
from screening.binding_workloads import hybrid_engine, page4k_index
from screening.daily_binding import auth, replay as r


def query(number, keys, truth):
    return r.Row(100, 0, number, "", "lookup", tuple(keys), (), tuple(truth))


class ENSCodecTest(unittest.TestCase):
    def test_all_policies_keep_resolver_namespace_and_agree_after_updates(self):
        # Same node with different resolvers, and an absent lookup in the same page.
        name = bytes.fromhex("1415") + bytes(30)
        a, b, missing = [name + bytes([i])*20 for i in (1, 2, 3)]
        value = (1 << 159) + 52
        initial = {a: value, b: 4}
        steps = [(query(0, [a,b,missing], [value,4,0]), 1, [(a, 0), (missing, value)]),
                 (query(1, [a,b,missing], [0,4,value]), 1, []),
                 (query(2, [a,b,missing], [0,4,value]), 2, [])]
        rows = [ens.run(arm, initial, steps) for arm in ens.ARMS]
        self.assertEqual(len({(x["initial_root"], x["final_root"]) for x in rows}), 1)
        self.assertTrue(all(x["peak_B"] <= r.LIMIT and x["queries"] == 3 for x in rows))
        self.assertEqual(auth.KEY_BYTES, 20)
        self.assertEqual(auth.VALUE_BYTES, 32)

    def test_snapshot_rejects_changed_resolver_under_valid_root(self):
        name = bytes(32)
        key = name + bytes([1])*20
        foreign = name + bytes([2])*20
        with ens.ens_codec("snapshot"):
            index = page4k_index.Index({key: 42})
            pos = query(0,[key],[42]).version()
            root = pos + index.root
            signed = root + hmac.digest(r.KEY, ens.DOMAIN + root, "sha256")
            client = hybrid_engine.UintTable()
            client.accept(pos, signed + b"F" + client.encode([(key,42)]), ens.DOMAIN)
            with self.assertRaisesRegex(ValueError, "commitment mismatch"):
                client.accept(pos, signed + b"F" + client.encode([(foreign,42)]), ens.DOMAIN)
            self.assertEqual(client.lookup(key), 42)


if __name__ == "__main__":
    unittest.main()
