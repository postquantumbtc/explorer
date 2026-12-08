# QBIT Explorer

QBIT Explorer is a standalone block explorer and read-only JSON API for Qbitcoin. Search by block height, block hash, transaction ID or ML-DSA-87 address. Each entity has a shareable page and a link to its JSON representation.

The Explorer follows the public PoNW chains. Block 1 pays the network reserve. Later blocks pay the receiving address chosen by the miner. [Core mining and issuance](https://github.com/postquantumbtc/qbitcoin#project-reserve)

## Run the explorer

Use Python 3.9 or later and a running Qbitcoin Core node. The explorer uses the Python standard library, SQLite and the bundled web assets.

Run one process for each network you want to serve. Mainnet is the default.

| Network | Command | Local RPC | Web interface |
| --- | --- | ---: | --- |
| Mainnet | `./explorer.py` | 9332 | [Mainnet Explorer](http://127.0.0.1:8788) |
| Aden | `./explorer.py --network aden` | 49332 | [Aden Explorer](http://127.0.0.1:8789) |

The Explorer uses a separate SQLite index per network. Aden reads the upgraded Core node's cookie from the `aden-ponw-v2/` subdirectory and builds `aden-ponw-v2.sqlite3` with `aden1z…` addresses from the full block history. Override the RPC settings for a custom installation. [Mainnet API](http://127.0.0.1:8788/api) · [Aden OpenAPI specification](http://127.0.0.1:8789/api/v1/openapi.json)

```sh
./explorer.py --network aden --rpc-port 49332 --rpc-cookie /path/to/aden-ponw-v2/.cookie --port 8789
python3 -B -m unittest -v
```

The `--rpc-cookie` option takes precedence over the `QBIT_RPC_COOKIE` environment variable. Select `main` or `aden` with `--network`. The node's genesis hash must match the selected network. The server binds to localhost by default. Press Ctrl+C to stop it in the foreground.

## Hosted Explorer

The public explorer serves mainnet at `/` and Aden at `/aden/`. Both indexes have independent SQLite databases under `/var/lib/qbit-explorer`. Use the link in the toolbar to switch between Mainnet and Aden testnet. On single-network installations, the link opens the other network on the public explorer. JSON clients can select a chain by URL, including the OpenAPI description. [Mainnet network status](https://explorer.postquantumbtc.org/api/v1/network) · [Aden network status](https://explorer.postquantumbtc.org/aden/api/v1/network)

The Docker image runs `--both-networks`. Configure `QBIT_MAIN_RPC_{HOST,PORT,USER,PASSWORD}` and `QBIT_ADEN_RPC_{HOST,PORT,USER,PASSWORD}` with the private Core service addresses and read-only RPC accounts. Local single-network operation continues to support cookie authentication.

## JSON API

The base path is `/api/v1`. Successful responses contain `data` and `meta`. Use `meta.indexed_height` and `meta.tip_hash` to identify the indexed chain state for a response. Lists accept `limit` (1–100, default 20) and `offset` (default 0), and return `total` and `has_more`. Errors include an HTTP status, `error.code` and `error.message`.

| Resource | GET path |
| --- | --- |
| Network and sync status | `/network` |
| Blocks and block details | `/blocks`, `/blocks/{height_or_hash}` |
| Transactions in a block | `/blocks/{height_or_hash}/transactions` |
| Transactions and transaction details | `/transactions?kind=all`, `/transactions/{txid}` |
| Addresses and address summaries | `/addresses`, `/addresses/{address}` |
| Address transactions and unspent outputs | `/addresses/{address}/transactions`, `/addresses/{address}/utxos` |
| An output and the transaction that spends it | `/outpoints/{txid}/{vout}` |
| Pending transactions | `/mempool` |
| Search | `/search?q={height_or_hash_or_address}` |

```sh
curl -fsS http://127.0.0.1:8789/api/v1/network
curl -fsS 'http://127.0.0.1:8789/api/v1/transactions?kind=transfer&limit=5'
curl -fsS 'http://127.0.0.1:8789/api/v1/blocks/0/transactions'
```

Monetary fields use integer satoshis. One QBIT equals 100,000,000 satoshis. Timestamps are Unix seconds. `output_sat` sums all outputs, including change. `fee_sat` is the input total minus the output total and is `null` for coinbase transactions. Filter transactions with `kind=all`, `transfer` or `coinbase`.

## Chain index

The scanner reads public chain data through the node's RPC interface. Wallet data and RPC credentials stay on the server. It reads historical blocks from genesis and then checks for new blocks every five seconds by default. The initial sync requires access to historical blocks. Core's `txindex` is optional.

Each network has an index in `.explorer/<network>.sqlite3`. Use `--data-dir` to choose another directory. Each block and its related records are committed in one SQLite transaction. On a reorganization, the scanner removes records after the common ancestor and indexes the new branch.

An address balance is the sum of its unspent outputs on the confirmed chain, including immature mining rewards. The mempool is available separately. Indexed history remains readable when the node is offline. Queries that require live node data return HTTP 503.

The web interface serves the bundled DM Sans font locally. [Font license](web/fonts/OFL.txt)
