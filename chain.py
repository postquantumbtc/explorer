"""Public Qbitcoin chain index. Monetary values in the index are integer satoshis."""

import base64
import http.client
import json
import sqlite3
import threading
import time
from contextlib import closing
from decimal import Decimal
from pathlib import Path

NETWORKS = {
    "main": ("00000000640d0c82c305402d11e5018add66a264e038d72f295e08e4049a2f7d", "qbc"),
    "chernobyl": ("000000003df68208bf350ff2c6ac634afc908138b28a1b730f8193a2e4f5bc50", "chernobyl"),
}


class RPCError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class Node:
    """Only these public RPC methods can be called. Cookie credentials stay on the server."""

    METHODS = {
        "getblockchaininfo",
        "getblockhash",
        "getblock",
        "getmempoolinfo",
        "getrawmempool",
        "getmempoolentry",
        "getrawtransaction",
        "validateaddress",
    }

    def __init__(self, port, cookie, host="127.0.0.1", credentials=None):
        self.port = port
        self.host = host
        self.credentials = credentials
        self.cookie = Path(cookie)

    def call(self, method, *params):
        if method not in self.METHODS:
            raise ValueError("Unsupported RPC method")
        conn = http.client.HTTPConnection(self.host, self.port, timeout=15)
        try:
            credential = self.credentials or self.cookie.read_bytes().strip()
            auth = base64.b64encode(credential).decode("ascii")
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            conn.request(
                "POST", "/", body, {"Authorization": "Basic " + auth, "Content-Type": "application/json"}
            )
            response = conn.getresponse()
            if response.status in (401, 403):
                raise RPCError("RPC authentication failed.")
            reply = json.loads(response.read(), parse_float=Decimal)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise RPCError("Could not connect to the Qbitcoin RPC server.") from exc
        finally:
            conn.close()
        if not isinstance(reply, dict) or not ("result" in reply or "error" in reply):
            raise RPCError("The node returned an invalid JSON-RPC response.")
        if reply.get("error"):
            error = reply["error"]
            raise RPCError(error.get("message", "RPC error"), error.get("code"))
        return reply["result"]


SCHEMA = """
CREATE TABLE IF NOT EXISTS blocks(
 height INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, previous_hash TEXT, merkle_root TEXT NOT NULL,
 time INTEGER NOT NULL, size INTEGER NOT NULL, weight INTEGER NOT NULL, tx_count INTEGER NOT NULL,
 bits TEXT NOT NULL, nonce INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS txs(
 txid TEXT PRIMARY KEY, wtxid TEXT NOT NULL, height INTEGER NOT NULL REFERENCES blocks(height) ON DELETE CASCADE,
 position INTEGER NOT NULL, coinbase INTEGER NOT NULL, version INTEGER NOT NULL, size INTEGER NOT NULL,
 vsize INTEGER NOT NULL, weight INTEGER NOT NULL, locktime INTEGER NOT NULL, output_sat INTEGER NOT NULL,
 fee_sat INTEGER, UNIQUE(height, position)
);
CREATE INDEX IF NOT EXISTS tx_kind_order ON txs(coinbase,height,position);
CREATE TABLE IF NOT EXISTS outputs(
 txid TEXT NOT NULL REFERENCES txs(txid) ON DELETE CASCADE, n INTEGER NOT NULL, address TEXT,
 value_sat INTEGER NOT NULL, script_type TEXT NOT NULL, PRIMARY KEY(txid,n)
);
CREATE INDEX IF NOT EXISTS outputs_address ON outputs(address);
CREATE TABLE IF NOT EXISTS inputs(
 txid TEXT NOT NULL REFERENCES txs(txid) ON DELETE CASCADE, n INTEGER NOT NULL,
 prev_txid TEXT, prev_n INTEGER, sequence INTEGER NOT NULL, witness_sizes TEXT NOT NULL, PRIMARY KEY(txid,n)
);
CREATE UNIQUE INDEX IF NOT EXISTS input_outpoint ON inputs(prev_txid,prev_n);
"""


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def sats(value):
    return int(Decimal(str(value)) * 100000000)


def add_block(db, block):
    """Caller commits the block and all of its transactions as one unit."""
    height = block["height"]
    db.execute(
        "INSERT INTO blocks VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            height,
            block["hash"],
            block.get("previousblockhash"),
            block["merkleroot"],
            block["time"],
            block["size"],
            block["weight"],
            len(block["tx"]),
            block["bits"],
            block["nonce"],
        ),
    )
    for position, tx in enumerate(block["tx"]):
        txid = tx["txid"]
        coinbase = "coinbase" in tx["vin"][0]
        output_sat = sum(sats(out["value"]) for out in tx["vout"])
        fee = None
        if not coinbase:
            total_in = 0
            for item in tx["vin"]:
                row = db.execute(
                    "SELECT value_sat FROM outputs WHERE txid=? AND n=?", (item["txid"], item["vout"])
                ).fetchone()
                if row is None:
                    raise ValueError("The index is missing a previous transaction output.")
                total_in += row[0]
            fee = total_in - output_sat
        db.execute(
            "INSERT INTO txs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                txid,
                tx.get("hash", txid),
                height,
                position,
                coinbase,
                tx["version"],
                tx["size"],
                tx["vsize"],
                tx["weight"],
                tx["locktime"],
                output_sat,
                fee,
            ),
        )
        for n, item in enumerate(tx["vin"]):
            sizes = [len(element) // 2 for element in item.get("txinwitness", [])]
            db.execute(
                "INSERT INTO inputs VALUES(?,?,?,?,?,?)",
                (txid, n, item.get("txid"), item.get("vout"), item["sequence"], json.dumps(sizes)),
            )
        for out in tx["vout"]:
            script = out["scriptPubKey"]
            db.execute(
                "INSERT INTO outputs VALUES(?,?,?,?,?)",
                (txid, out["n"], script.get("address"), sats(out["value"]), script["type"]),
            )


class Index:
    def __init__(self, path, node, network):
        self.path, self.node, self.network = path, node, network
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            first = db.execute("SELECT hash FROM blocks WHERE height=0").fetchone()
            if first and first[0] != NETWORKS[network][0]:
                raise ValueError("The index belongs to a different network.")
        self.lock = threading.Lock()
        self.state = dict(
            online=False,
            node_height=None,
            node_hash=None,
            mempool_count=None,
            mempool_vbytes=None,
            updated_at=None,
            error=None,
        )

    def update(self, **fields):
        with self.lock:
            self.state.update(fields)

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def sync(self, db):
        info = self.node.call("getblockchaininfo")
        expected = NETWORKS[self.network][0]
        if info["chain"] != self.network or self.node.call("getblockhash", 0) != expected:
            raise RPCError("The node is on a different Qbitcoin network.")
        target = info["blocks"]
        pool = self.node.call("getmempoolinfo")
        self.update(
            online=True,
            node_height=target,
            node_hash=info["bestblockhash"],
            mempool_count=pool["size"],
            mempool_vbytes=pool["bytes"],
            updated_at=int(time.time()),
            error=None,
        )
        tip = db.execute("SELECT height,hash FROM blocks ORDER BY height DESC LIMIT 1").fetchone()
        height, block_hash = (tip[0], tip[1]) if tip else (-1, None)
        if height >= 0 and (height > target or self.node.call("getblockhash", height) != block_hash):
            # Hashes on the active chain have a shared prefix. Find its last block.
            low, high = 0, min(height, target)
            while low < high:
                mid = (low + high + 1) // 2
                ours = db.execute("SELECT hash FROM blocks WHERE height=?", (mid,)).fetchone()[0]
                if ours == self.node.call("getblockhash", mid):
                    low = mid
                else:
                    high = mid - 1
            height = low
            with db:
                db.execute("DELETE FROM blocks WHERE height>?", (height,))
            block_hash = db.execute("SELECT hash FROM blocks WHERE height=?", (height,)).fetchone()[0]
        for next_height in range(height + 1, min(target, height + 200) + 1):
            wanted = self.node.call("getblockhash", next_height)
            block = self.node.call("getblock", wanted, 2)
            if (
                block["hash"] != wanted
                or block["height"] != next_height
                or block.get("confirmations", 1) < 0
                or block.get("previousblockhash") != block_hash
                or (not next_height and wanted != expected)
            ):
                raise RPCError("The chain changed during the scan. The index will resync.")
            with db:
                add_block(db, block)
            block_hash = wanted
        return height + 200 < target

    def follow(self, interval, stop):
        with closing(connect(self.path)) as db:
            while not stop.is_set():
                try:
                    more = self.sync(db)
                except (RPCError, sqlite3.Error, ValueError, KeyError) as exc:
                    self.update(online=False, mempool_count=None, mempool_vbytes=None, error=str(exc))
                    more = False
                stop.wait(0 if more else interval)
