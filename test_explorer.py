"""Regression tests for index rollback, public entities and precision. No live node required."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from decimal import Decimal

from api import APIError, Read
from chain import Index, NETWORKS, Node, RPCError, connect
from contract import specification
from explorer import render_page


def digest(label):
    return hashlib.sha256(label.encode()).hexdigest()


A = "aden1z" + "q" * 58
B = "aden1z" + "p" * 58


def transaction(label, outputs, previous=None):
    key = digest(label)
    data = {
        "txid": key,
        "hash": digest(label + "-w"),
        "version": 2,
        "size": 8000,
        "vsize": 2048,
        "weight": 8192,
        "locktime": 0,
    }
    data["vin"] = (
        [{"coinbase": "00", "sequence": 4294967295}]
        if previous is None
        else [
            {"txid": previous["txid"], "vout": 0, "sequence": 42, "txinwitness": ["aa" * 4627, "bb" * 2592]}
        ]
    )
    data["vout"] = [
        {"n": n, "value": Decimal(value), "scriptPubKey": {"type": "witness_v2_mldsa87", "address": addr}}
        for n, (addr, value) in enumerate(outputs)
    ]
    return data


def block(height, key, parent, txs):
    result = {
        "height": height,
        "hash": key,
        "tx": txs,
        "merkleroot": digest(key + "merkle"),
        "time": 1700000000 + height,
        "size": 9201,
        "weight": 11040,
        "bits": "207fffff",
        "nonce": 3,
    }
    if parent:
        result["previousblockhash"] = parent
    return result


class PublicNode:
    def __init__(self):
        self.genesis = NETWORKS["aden"][0]
        self.reward = transaction("old reward", [(A, "50")])
        self.payment = transaction("payment", [(B, "1"), (A, "48.99980550")], self.reward)
        self.chain = [
            block(0, self.genesis, None, [self.reward]),
            block(
                1, digest("original"), self.genesis, [transaction("new reward", [(A, "50")]), self.payment]
            ),
        ]
        self.pool = {}

    def call(self, method, *p):
        if method == "getblockchaininfo":
            return {
                "chain": "aden",
                "blocks": len(self.chain) - 1,
                "bestblockhash": self.chain[-1]["hash"],
            }
        if method == "getblockhash":
            return self.chain[p[0]]["hash"]
        if method == "getblock":
            return next(b for b in self.chain if b["hash"] == p[0])
        if method == "getmempoolinfo":
            return {"size": len(self.pool), "bytes": 0}
        if method == "validateaddress":
            return {"isvalid": p[0] in (A, B)}
        if method == "getrawmempool":
            return {key: val[1] for key, val in self.pool.items()}
        if method in ("getmempoolentry", "getrawtransaction"):
            if p[0] not in self.pool:
                raise RPCError("Unknown transaction", -5)
            return self.pool[p[0]][method == "getmempoolentry"]
        raise AssertionError(method)


class ExplorerPageTest(unittest.TestCase):
    def test_network_switch_only_in_toolbar(self):
        public = "https://explorer.postquantumbtc.org"
        cases = [
            ("", "main", True, "/aden/", "Switch to Aden testnet"),
            ("/aden", "aden", True, "/", "Switch to Mainnet"),
            ("", "main", False, public + "/aden/", "View Aden testnet on the public explorer"),
            ("", "aden", False, public + "/", "View Mainnet on the public explorer"),
            ("/aden", "aden", False, public + "/", "View Mainnet on the public explorer"),
        ]
        for prefix, network, both, href, label in cases:
            with self.subTest(prefix=prefix, network=network, both=both):
                page = render_page(prefix, network, both)
                self.assertEqual(page.count("data-chain-switch"), 1)
                toolbar = page.partition('<div class="chain-tools">')[2].partition("</div>")[0]
                link = toolbar.partition("<a data-chain-switch ")[2].partition("</a>")[0]
                self.assertIn(f'href="{href}"', link)
                self.assertEqual(link.partition(">")[2], label)
                self.assertEqual('rel="external"' in link, not both)


class ExplorerTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.node = PublicNode()
        self.index = Index(Path(self.scratch.name) / "index.sqlite3", self.node, "aden")
        self.db = connect(self.index.path)
        self.addCleanup(self.db.close)
        self.index.sync(self.db)

    def read(self, *segments, **query):
        return Read(self.db, self.index, query).resource(list(segments))

    def test_public_entities_and_pagination(self):
        t = self.node.payment
        self.assertEqual(self.read("network")["transfer_count"], 1)
        tx = self.read("transactions", t["txid"])
        self.assertEqual(tx["fee_sat"], 19450)
        self.assertEqual(tx["inputs"][0]["witness_sizes"], [4627, 2592])
        self.assertEqual(tx["outputs"][0]["value_sat"], 100000000)
        self.assertEqual(self.read("addresses", B)["balance_sat"], 100000000)
        self.assertEqual(len(self.read("addresses", A, "transactions")), 3)
        self.assertEqual(self.read("addresses", B, "utxos")[0]["n"], 0)
        self.assertEqual(self.read("outpoints", self.node.reward["txid"], "0")["spent_by"], t["txid"])
        self.assertEqual(self.read("blocks", "1")["previous_hash"], self.node.genesis)
        self.assertEqual(self.read("blocks", limit="1", offset="1")[0]["height"], 0)
        self.assertEqual(self.read("search", q=t["txid"])["type"], "transaction")
        self.assertEqual(self.read("search", q="1")["type"], "block")
        self.assertEqual(self.read("search", q=B.upper())["id"], B)
        with self.assertRaises(APIError) as ctx:
            self.read("blocks", limit="0")
        self.assertEqual(ctx.exception.status, 400)

    def test_reorganization_removes_spends_and_orphan(self):
        self.node.chain[1] = block(
            1, digest("replacement"), self.node.genesis, [transaction("replacement reward", [(A, "50")])]
        )
        self.index.sync(self.db)
        self.index.sync(self.db)
        self.assertIsNone(self.read("outpoints", self.node.reward["txid"], "0")["spent_by"])
        self.assertEqual(self.read("addresses", B)["balance_sat"], 0)
        self.assertEqual(self.read("network")["transfer_count"], 0)
        with self.assertRaises(APIError) as ctx:
            self.read("transactions", self.node.payment["txid"])
        self.assertEqual(ctx.exception.status, 404)
        self.node.chain.pop()
        self.index.sync(self.db)
        self.assertEqual(self.read("network")["indexed_height"], 0)

    def test_atomic_failure_and_network_identity(self):
        invalid = transaction("missing input", [(A, "1")], {"txid": digest("unknown")})
        self.node.chain.append(
            block(
                2, digest("bad"), self.node.chain[-1]["hash"], [transaction("reward 2", [(A, "50")]), invalid]
            )
        )
        with self.assertRaises(ValueError):
            self.index.sync(self.db)
        self.assertEqual(self.read("network")["indexed_height"], 1)
        self.assertEqual(self.read("network")["transaction_count"], 3)
        self.node.chain[0]["hash"] = digest("other genesis")
        with self.assertRaises(RPCError):
            self.index.sync(self.db)
        self.assertEqual(self.read("network")["indexed_height"], 1)

    def test_mempool_and_read_only_contract(self):
        t = transaction("unconfirmed", [(B, "0.5")], self.node.payment)
        entry = {"fees": {"base": Decimal("0.00000001")}, "time": 1700000200, "vsize": 2048}
        self.node.pool[t["txid"]] = (t, entry)
        result = self.read("transactions", t["txid"])
        self.assertEqual(result["status"], "mempool")
        self.assertEqual(result["fee_sat"], 1)
        self.assertEqual(self.read("mempool")[0]["txid"], t["txid"])
        self.assertEqual(self.read("addresses", B)["transaction_count"], 1)
        self.index.update(online=False)
        self.assertEqual(self.read("transactions", self.node.payment["txid"])["status"], "confirmed")
        with self.assertRaises(APIError) as ctx:
            self.read("mempool")
        self.assertEqual(ctx.exception.status, 503)
        with self.assertRaises(ValueError):
            Node(1, "missing-cookie").call("sendtoaddress", "addr", 1)
        self.assertTrue(all(list(operations) == ["get"] for operations in specification()["paths"].values()))


if __name__ == "__main__":
    unittest.main()
