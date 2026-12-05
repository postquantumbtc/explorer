"""OpenAPI 3.1 descriptions shared by the catalogue and the machine-readable contract."""


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def array(items):
    return {"type": "array", "items": items}


def obj(properties, optional=()):
    return {
        "type": "object",
        "properties": properties,
        "required": [k for k in properties if k not in optional],
    }


INT = {"type": "integer", "format": "int64"}
TEXT = {"type": "string"}
BOOL = {"type": "boolean"}
HASH = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
SAT = {"type": "integer", "format": "int64", "description": "Integer satoshis (100,000,000 sat = 1 QBIT)."}


def nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


BLOCK = {
    "height": INT,
    "hash": HASH,
    "previous_hash": nullable(HASH),
    "merkle_root": HASH,
    "time": INT,
    "size": INT,
    "weight": INT,
    "tx_count": INT,
    "bits": TEXT,
    "nonce": INT,
    "confirmations": INT,
}
TX = {
    "txid": HASH,
    "wtxid": HASH,
    "height": nullable(INT),
    "position": nullable(INT),
    "version": INT,
    "size": INT,
    "vsize": INT,
    "weight": INT,
    "locktime": INT,
    "output_sat": SAT,
    "fee_sat": nullable(SAT),
    "block_hash": nullable(HASH),
    "time": INT,
    "is_coinbase": BOOL,
    "confirmations": INT,
    "status": {"enum": ["confirmed", "mempool"]},
}
OUT = {
    "n": INT,
    "address": nullable(TEXT),
    "value_sat": SAT,
    "script_type": TEXT,
    "spent_by": nullable(HASH),
    "spent_input": nullable(INT),
}
SCHEMAS = {
    "Meta": obj(
        {
            "network": TEXT,
            "indexed_height": INT,
            "tip_hash": nullable(HASH),
            "limit": INT,
            "offset": INT,
            "total": INT,
            "has_more": BOOL,
        },
        ("limit", "offset", "total", "has_more"),
    ),
    "Block": obj(dict(BLOCK, next_hash=nullable(HASH)), ("next_hash",)),
    "TransactionSummary": obj(TX),
    "Transaction": obj(dict(TX, inputs=array(ref("Input")), outputs=array(ref("Output")))),
    "Input": obj(
        {
            "n": INT,
            "prev_txid": nullable(HASH),
            "prev_n": nullable(INT),
            "sequence": INT,
            "witness_sizes": array(INT),
            "address": nullable(TEXT),
            "value_sat": nullable(SAT),
        }
    ),
    "Output": obj(OUT),
    "Outpoint": obj(dict(OUT, txid=HASH)),
    "AddressSummary": obj({"address": TEXT, "outputs_count": INT, "received_sat": SAT}),
    "Address": obj(
        {
            "address": TEXT,
            "outputs_count": INT,
            "received_sat": SAT,
            "spent_sat": SAT,
            "balance_sat": SAT,
            "utxo_count": INT,
            "transaction_count": INT,
            "witness_version": INT,
        }
    ),
    "Utxo": obj(
        {
            "txid": HASH,
            "n": INT,
            "address": TEXT,
            "value_sat": SAT,
            "script_type": TEXT,
            "height": INT,
            "is_coinbase": BOOL,
            "confirmations": INT,
        }
    ),
    "MempoolEntry": obj(
        {
            "txid": HASH,
            "status": {"const": "mempool"},
            "confirmations": {"const": 0},
            "time": INT,
            "vsize": INT,
            "fee_sat": SAT,
        }
    ),
    "Network": obj(
        {
            "online": BOOL,
            "synced": BOOL,
            "node_height": nullable(INT),
            "node_hash": nullable(HASH),
            "mempool_count": nullable(INT),
            "mempool_vbytes": nullable(INT),
            "updated_at": nullable(INT),
            "error": nullable(TEXT),
            "chain": TEXT,
            "ticker": {"const": "QBIT"},
            "indexed_height": INT,
            "indexed_hash": nullable(HASH),
            "transaction_count": INT,
            "transfer_count": INT,
            "latest_block": nullable(ref("Block")),
        }
    ),
    "SearchResult": obj({"type": {"enum": ["block", "transaction", "address"]}, "id": TEXT}),
    "Catalogue": obj({"version": TEXT, "ticker": TEXT, "endpoints": array(TEXT)}),
    "Error": obj({"error": obj({"code": TEXT, "message": TEXT})}),
}
# path, operation id, response entity, paginated
ROUTES = [
    ("/", "catalogue", "Catalogue", False),
    ("/network", "network", "Network", False),
    ("/blocks", "blocks", "Block", True),
    ("/blocks/{height_or_hash}", "block", "Block", False),
    ("/blocks/{height_or_hash}/transactions", "blockTransactions", "TransactionSummary", True),
    ("/transactions", "transactions", "TransactionSummary", True),
    ("/transactions/{txid}", "transaction", "Transaction", False),
    ("/addresses", "addresses", "AddressSummary", True),
    ("/addresses/{address}", "address", "Address", False),
    ("/addresses/{address}/transactions", "addressTransactions", "TransactionSummary", True),
    ("/addresses/{address}/utxos", "addressUtxos", "Utxo", True),
    ("/outpoints/{txid}/{vout}", "outpoint", "Outpoint", False),
    ("/mempool", "mempool", "MempoolEntry", True),
    ("/search", "search", "SearchResult", False),
]


def param(name, location, schema, required=False):
    return {"name": name, "in": location, "required": required, "schema": schema}


def response(schema, description):
    return {"description": description, "content": {"application/json": {"schema": schema}}}


def specification():
    paths = {}
    for path, operation, entity, many in ROUTES:
        parameters = []
        for segment in path.split("/"):
            if segment.startswith("{"):
                name = segment[1:-1]
                parameters.append(param(name, "path", INT if name == "vout" else TEXT, True))
        if many:
            parameters.extend(
                [
                    param("limit", "query", {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}),
                    param("offset", "query", {"type": "integer", "minimum": 0, "default": 0}),
                ]
            )
        if path == "/search":
            parameters.append(param("q", "query", TEXT, True))
        if path == "/transactions":
            parameters.append(
                param("kind", "query", {"enum": ["all", "transfer", "coinbase"], "default": "all"})
            )
        schema = obj({"data": array(ref(entity)) if many else ref(entity), "meta": ref("Meta")})
        paths[path] = {
            "get": {
                "operationId": operation,
                "parameters": parameters,
                "responses": {
                    "200": response(schema, "Public chain data."),
                    "400": response(ref("Error"), "Invalid request."),
                    "404": response(ref("Error"), "Entity not found."),
                    "503": response(ref("Error"), "Node or index unavailable."),
                },
            }
        }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "QBIT Explorer",
            "version": "1.0.0",
            "description": "Read-only Qbitcoin chain data. Timestamps are Unix seconds. Address statistics and spent state describe the indexed confirmed chain.",
        },
        "servers": [{"url": "/api/v1"}],
        "paths": paths,
        "components": {"schemas": SCHEMAS},
    }
