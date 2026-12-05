"""Version 1 of the explorer's public read API."""

import json
import re

from chain import NETWORKS, RPCError, sats
from contract import ROUTES

TX_SELECT = """SELECT t.*, b.hash AS block_hash, b.time AS time
                 FROM txs t JOIN blocks b ON b.height=t.height"""
SPENT = " LEFT JOIN inputs s ON s.prev_txid=o.txid AND s.prev_n=o.n "
ADDRESS_TX = """SELECT txid FROM outputs WHERE address=?
                UNION SELECT i.txid FROM outputs o JOIN inputs i ON i.prev_txid=o.txid AND i.prev_n=o.n
                WHERE o.address=?"""
HEX = re.compile(r"[0-9a-fA-F]{64}")


class APIError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


def missing():
    raise APIError(404, "not_found", "Record not found.")


def bad(message):
    raise APIError(400, "invalid_request", message)


def integer(text, minimum, maximum, name):
    if not re.fullmatch(r"[0-9]{1,12}", text) or not minimum <= int(text) <= maximum:
        bad(f"{name} must be an integer between {minimum} and {maximum}.")
    return int(text)


class Read:
    def __init__(self, db, index, query, base="/api/v1"):
        self.db, self.index, self.query = db, index, query
        self.base = base
        tip = db.execute("SELECT height,hash FROM blocks ORDER BY height DESC LIMIT 1").fetchone()
        self.height = tip["height"] if tip else -1
        self.meta = {
            "network": index.network,
            "indexed_height": self.height,
            "tip_hash": tip["hash"] if tip else None,
        }
        self.limit = integer(query.get("limit", "20"), 1, 100, "limit")
        self.offset = integer(query.get("offset", "0"), 0, 2147483647, "offset")

    def rows(self, sql, params=()):
        return [dict(row) for row in self.db.execute(sql, params)]

    def page(self, sql, params, total, transform=dict):
        self.meta.update(
            limit=self.limit, offset=self.offset, total=total, has_more=self.offset + self.limit < total
        )
        return [
            transform(row)
            for row in self.db.execute(sql + " LIMIT ? OFFSET ?", (*params, self.limit, self.offset))
        ]

    def tx_row(self, row):
        result = dict(row)
        result["is_coinbase"] = bool(result.pop("coinbase"))
        result["confirmations"] = self.height - result["height"] + 1
        result["status"] = "confirmed"
        return result

    def block_row(self, row):
        result = dict(row)
        result["confirmations"] = self.height - result["height"] + 1
        return result

    def status(self):
        state = self.index.snapshot()
        state["chain"] = self.index.network
        state["ticker"] = "QBIT"
        state["indexed_height"] = self.height
        state["indexed_hash"] = self.meta["tip_hash"]
        state["synced"] = bool(state["online"] and state["node_hash"] == self.meta["tip_hash"])
        state["transaction_count"] = self.db.execute("SELECT count(*) FROM txs").fetchone()[0]
        state["transfer_count"] = self.db.execute("SELECT count(*) FROM txs WHERE coinbase=0").fetchone()[0]
        tip = self.db.execute("SELECT * FROM blocks ORDER BY height DESC LIMIT 1").fetchone()
        state["latest_block"] = self.block_row(tip) if tip else None
        return state

    def block(self, key):
        if HEX.fullmatch(key):
            row = self.db.execute("SELECT * FROM blocks WHERE hash=?", (key.lower(),)).fetchone()
        else:
            height = integer(key, 0, 2147483647, "height")
            row = self.db.execute("SELECT * FROM blocks WHERE height=?", (height,)).fetchone()
        if row is None:
            missing()
        result = self.block_row(row)
        child = self.db.execute("SELECT hash FROM blocks WHERE height=?", (row["height"] + 1,)).fetchone()
        result["next_hash"] = child[0] if child else None
        return result

    def transactions(self, where="", params=(), order="t.height DESC,t.position DESC"):
        total = self.db.execute("SELECT count(*) FROM txs t " + where, params).fetchone()[0]
        return self.page(TX_SELECT + " " + where + " ORDER BY " + order, params, total, self.tx_row)

    def outputs(self, txid):
        return self.rows(
            "SELECT o.n,o.address,o.value_sat,o.script_type,s.txid AS spent_by,s.n AS spent_input "
            "FROM outputs o " + SPENT + " WHERE o.txid=? ORDER BY o.n",
            (txid,),
        )

    def tx(self, key):
        if not HEX.fullmatch(key):
            bad("A transaction ID must contain 64 hexadecimal characters.")
        txid = key.lower()
        row = self.db.execute(TX_SELECT + " WHERE t.txid=?", (txid,)).fetchone()
        if row is None:
            return self.pool_tx(txid)
        result = self.tx_row(row)
        result["outputs"] = self.outputs(txid)
        result["inputs"] = self.rows(
            """SELECT i.n,i.prev_txid,i.prev_n,i.sequence,i.witness_sizes,o.address,o.value_sat
            FROM inputs i LEFT JOIN outputs o ON o.txid=i.prev_txid AND o.n=i.prev_n WHERE i.txid=? ORDER BY i.n""",
            (txid,),
        )
        for item in result["inputs"]:
            item["witness_sizes"] = json.loads(item["witness_sizes"])
        return result

    def public_rpc(self, method, *params):
        if not self.index.snapshot()["online"]:
            raise APIError(503, "node_unavailable", "This query requires a connection to the node.")
        try:
            return self.index.node.call(method, *params)
        except RPCError as exc:
            if exc.code in (-5, -8):
                missing()
            raise APIError(503, "node_unavailable", "The node is unavailable.") from exc

    def pool_tx(self, txid):
        entry = self.public_rpc("getmempoolentry", txid)
        tx = self.public_rpc("getrawtransaction", txid, True)
        ins = []
        for n, item in enumerate(tx["vin"]):
            prev = self.db.execute(
                "SELECT address,value_sat FROM outputs WHERE txid=? AND n=?", (item["txid"], item["vout"])
            ).fetchone()
            ins.append(
                dict(
                    n=n,
                    prev_txid=item["txid"],
                    prev_n=item["vout"],
                    sequence=item["sequence"],
                    witness_sizes=[len(x) // 2 for x in item.get("txinwitness", [])],
                    address=prev["address"] if prev else None,
                    value_sat=prev["value_sat"] if prev else None,
                )
            )
        outs = [
            dict(
                n=o["n"],
                value_sat=sats(o["value"]),
                address=o["scriptPubKey"].get("address"),
                script_type=o["scriptPubKey"]["type"],
                spent_by=None,
                spent_input=None,
            )
            for o in tx["vout"]
        ]
        return dict(
            txid=txid,
            wtxid=tx["hash"],
            status="mempool",
            is_coinbase=False,
            height=None,
            block_hash=None,
            time=entry["time"],
            confirmations=0,
            position=None,
            version=tx["version"],
            size=tx["size"],
            weight=tx["weight"],
            vsize=tx["vsize"],
            locktime=tx["locktime"],
            fee_sat=sats(entry["fees"]["base"]),
            output_sat=sum(o["value_sat"] for o in outs),
            inputs=ins,
            outputs=outs,
        )

    def address(self, key):
        if key != key.lower() and key != key.upper():
            bad("An address cannot mix uppercase and lowercase letters.")
        addr = key.lower()
        hrp = NETWORKS[self.index.network][1]
        if not re.fullmatch(hrp + r"1z[023456789acdefghjklmnpqrstuvwxyz]{58}", addr):
            bad("Enter an ML-DSA-87 address for the selected Qbitcoin network.")
        row = self.db.execute(
            """SELECT count(*) AS outputs_count,coalesce(sum(o.value_sat),0) AS received_sat,
            coalesce(sum(CASE WHEN s.txid IS NOT NULL THEN o.value_sat ELSE 0 END),0) AS spent_sat,
            count(CASE WHEN s.txid IS NULL THEN 1 END) AS utxo_count FROM outputs o"""
            + SPENT
            + " WHERE o.address=?",
            (addr,),
        ).fetchone()
        if row["outputs_count"] == 0 and not self.public_rpc("validateaddress", addr).get("isvalid"):
            bad("Invalid address checksum.")
        result = dict(row)
        result.update(
            address=addr,
            balance_sat=row["received_sat"] - row["spent_sat"],
            witness_version=2,
            transaction_count=self.db.execute(
                "SELECT count(*) FROM (" + ADDRESS_TX + ")", (addr, addr)
            ).fetchone()[0],
        )
        return result

    def search(self):
        q = self.query.get("q", "").strip()
        if not q or len(q) > 100:
            bad("Enter a block height, hash or address to search.")
        if HEX.fullmatch(q):
            q = q.lower()
            if self.db.execute("SELECT 1 FROM blocks WHERE hash=?", (q,)).fetchone():
                return {"type": "block", "id": q}
            if not self.db.execute("SELECT 1 FROM txs WHERE txid=?", (q,)).fetchone():
                self.public_rpc("getmempoolentry", q)
            return {"type": "transaction", "id": q}
        if q.isascii() and q.isdigit():
            return {"type": "block", "id": self.block(q)["hash"]}
        return {"type": "address", "id": self.address(q)["address"]}

    def resource(self, parts):
        if not parts:
            return {
                "version": "v1",
                "ticker": "QBIT",
                "endpoints": [self.base + path for path, *_ in ROUTES if path != "/"]
                + [self.base + "/openapi.json"],
            }
        group, *tail = parts
        if group == "network" and not tail:
            return self.status()
        if group == "search" and not tail:
            return self.search()
        if group == "blocks":
            if not tail:
                return self.page(
                    "SELECT * FROM blocks ORDER BY height DESC", (), self.height + 1, self.block_row
                )
            if len(tail) == 1:
                return self.block(tail[0])
            if len(tail) == 2 and tail[1] == "transactions":
                return self.transactions("WHERE t.height=?", (self.block(tail[0])["height"],), "t.position")
        if group == "transactions":
            if not tail:
                kind = self.query.get("kind", "all")
                if kind not in ("all", "transfer", "coinbase"):
                    bad("kind must be all, transfer or coinbase.")
                return (
                    self.transactions()
                    if kind == "all"
                    else self.transactions("WHERE t.coinbase=?", (kind == "coinbase",))
                )
            if len(tail) == 1:
                return self.tx(tail[0])
        if group == "addresses":
            if not tail:
                total = self.db.execute("SELECT count(DISTINCT address) FROM outputs").fetchone()[0]
                return self.page(
                    """SELECT address,count(*) AS outputs_count,sum(value_sat) AS received_sat
                          FROM outputs WHERE address IS NOT NULL GROUP BY address ORDER BY address""",
                    (),
                    total,
                )
            if len(tail) <= 2:
                addr = self.address(tail[0])
                if len(tail) == 1:
                    return addr
                if tail[1] == "transactions":
                    return self.transactions(
                        "WHERE t.txid IN (" + ADDRESS_TX + ")", (addr["address"], addr["address"])
                    )
                if tail[1] == "utxos":
                    sql = (
                        "SELECT o.txid,o.n,o.address,o.value_sat,o.script_type,t.height,t.coinbase AS is_coinbase "
                        "FROM outputs o JOIN txs t ON t.txid=o.txid "
                        + SPENT
                        + " WHERE o.address=? AND s.txid IS NULL ORDER BY t.height DESC,t.position DESC,o.n"
                    )
                    return self.page(
                        sql,
                        (addr["address"],),
                        addr["utxo_count"],
                        lambda r: dict(
                            dict(r),
                            is_coinbase=bool(r["is_coinbase"]),
                            confirmations=self.height - r["height"] + 1,
                        ),
                    )
        if group == "outpoints" and len(tail) == 2:
            if not HEX.fullmatch(tail[0]):
                bad("Enter a valid transaction ID for the output.")
            number = integer(tail[1], 0, 2147483647, "vout")
            rows = self.rows(
                "SELECT o.*,s.txid AS spent_by,s.n AS spent_input FROM outputs o "
                + SPENT
                + " WHERE o.txid=? AND o.n=?",
                (tail[0].lower(), number),
            )
            if not rows:
                missing()
            return rows[0]
        if group == "mempool" and not tail:
            pool = self.public_rpc("getrawmempool", True)
            items = sorted(pool.items(), key=lambda pair: (-pair[1]["time"], pair[0]))
            self.meta.update(
                limit=self.limit,
                offset=self.offset,
                total=len(items),
                has_more=self.offset + self.limit < len(items),
            )
            return [
                dict(
                    txid=key,
                    status="mempool",
                    confirmations=0,
                    time=v["time"],
                    vsize=v["vsize"],
                    fee_sat=sats(v["fees"]["base"]),
                )
                for key, v in items[self.offset : self.offset + self.limit]
            ]
        missing()
