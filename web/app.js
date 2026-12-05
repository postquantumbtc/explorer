"use strict";

const chainBase = /^\/chernobyl(?:\/|$)/.test(location.pathname) ? "/chernobyl" : "";
const main = document.querySelector("#main");
const networkBadge = document.querySelector("#network");
const quantity = new Intl.NumberFormat("en-US");
const stamp = new Intl.DateTimeFormat("en-US", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
const clock = new Intl.DateTimeFormat("en-US", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const names = {
  main: "Mainnet",
  chernobyl: "Chernobyl",
};
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const enc = encodeURIComponent;
const short = (value, left = 10, right = 7) =>
  value ? value.slice(0, left) + "…" + value.slice(-right) : "—";
const count = (v) => (v == null ? "—" : quantity.format(v));
const counted = (n, noun) => count(n) + " " + noun + (n === 1 ? "" : "s");
const date = (ts) => (ts == null ? "—" : stamp.format(new Date(ts * 1000)));
const shortDate = (ts) => (ts == null ? "—" : clock.format(new Date(ts * 1000)));
const bytes = (n) =>
  n == null
    ? "—"
    : n < 1024
      ? count(n) + " B"
      : (n / 1024).toLocaleString("en-US", { maximumFractionDigits: 1 }) + " KiB";
const sizeText = (tx) => count(tx.vsize) + " vB";
const urlFor = (kind, id) =>
  chainBase + "/" + { block: "block", transaction: "tx", address: "address" }[kind] + "/" + enc(id);
const labelMap = {
  home: "Overview",
  blocks: "Blocks",
  transactions: "Transactions",
  addresses: "Addresses",
  mempool: "Pending transactions",
  api: "JSON API",
};
const statusKey = (n) => [n.online, n.synced, n.indexed_hash, n.mempool_count, n.mempool_vbytes].join(":");
let generation = 0,
  lastStatus = "",
  apiExamples = [],
  apiExampleRequest = 0;

function money(sat) {
  if (sat == null) return "—";
  const n = BigInt(sat),
    absolute = n < 0n ? -n : n;
  const fraction = (absolute % 100000000n).toString().padStart(8, "0").replace(/0+$/, "");
  return (
    (n < 0n ? "−" : "") + quantity.format(absolute / 100000000n) + (fraction ? "." + fraction : "") + " QBIT"
  );
}
async function get(path) {
  const response = await fetch(chainBase + "/api/v1" + path, { headers: { Accept: "application/json" } });
  if (!(response.headers.get("Content-Type") || "").includes("application/json"))
    throw new Error("The explorer API is unavailable.");
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || "Could not load data.");
  return result;
}
function badge(network) {
  const name = names[network.chain] || network.chain;
  networkBadge.className = "network " + (network.online ? "online" : "offline");
  networkBadge.querySelector("span").textContent =
    name + (!network.online ? " · Offline" : !network.synced ? " · Syncing" : "");
  networkBadge.title = network.synced
    ? "Synced with the node"
    : network.online
      ? "Indexing the chain"
      : "Disconnected from the node";
}
const jsonLink = (path) =>
  `<a class="json-link" href="${chainBase}/api/v1${escapeHTML(path)}" target="_blank" rel="noopener">Open JSON <span aria-hidden="true">↗</span></a>`;
const tag = (value, color = "") => `<span class="tag ${color}">${escapeHTML(value)}</span>`;
const copy = (value) =>
  `<button class="copy" type="button" data-copy="${escapeHTML(value)}" aria-label="Copy to clipboard" title="Copy"></button>`;
const hashLink = (kind, id, full = false, query = "") =>
  id
    ? `<a class="textlink hash" href="${urlFor(kind, id)}${query}" title="${escapeHTML(id)}">${escapeHTML(full ? id : short(id))}</a>`
    : "—";
const blockLink = (h) => (h == null ? "—" : `<a class="textlink" href="${chainBase}/block/${enc(h)}">#${count(h)}</a>`);
const empty = (text) => `<p class="empty">${escapeHTML(text)}</p>`;
const detail = (rows) =>
  `<section class="panel"><dl class="detail">${rows.map(([key, value]) => `<div class="detail-line"><dt>${escapeHTML(key)}</dt><dd>${value}</dd></div>`).join("")}</dl></section>`;
const sectionHead = (title, extra = "") =>
  `<div class="panel-head"><h2>${escapeHTML(title)}</h2>${extra}</div>`;
const panel = (title, body, extra = "") =>
  `<section class="panel">${sectionHead(title, extra)}${body}</section>`;
const technical = (body, path) =>
  `<details class="technical section-gap"><summary>Technical details</summary>${body}<div class="technical-api">${jsonLink(path)}</div></details>`;
function searchForm(compact = false) {
  return `<div class="${compact ? "compact-search" : ""}"><form class="search" role="search"><label class="sr" for="chain-query">Search by transaction ID, address, block height or block hash</label><div class="field"><i class="mag" aria-hidden="true"></i><input id="chain-query" name="q" type="search" placeholder="Search by transaction ID, address or block" maxlength="100" autocomplete="off" required><button type="submit">Search</button></div></form><p class="search-error" role="status"></p></div>`;
}
function titlePage(category, title) {
  return `<nav class="crumb" aria-label="Breadcrumb"><a href="${chainBase}/">Home</a><span>/</span><a href="${chainBase}/${category}">${labelMap[category]}</a></nav><div class="page-title"><h1>${escapeHTML(title)}</h1></div>`;
}
function tile(name, value, icon, href) {
  return `<a class="metric" href="${chainBase}${href}"><span class="metric-label">${name}</span><i class="metric-icon" aria-hidden="true">${icon}</i><strong>${value}</strong></a>`;
}
function home(network, blocks, txs) {
  const blockFeed = blocks
    .map(
      (b) =>
        `<li><a href="${chainBase}/block/${b.hash}"><span class="feed-main"><b>Block #${count(b.height)}</b><small>${shortDate(b.time)}</small></span><span class="feed-side">${counted(b.tx_count, "transaction")}</span></a></li>`,
    )
    .join("");
  const txFeed = txs
    .map(
      (t) =>
        `<li><a href="${chainBase}/tx/${t.txid}"><span class="feed-main"><b class="mono">${short(t.txid)}</b><small>${shortDate(t.time)}</small></span><span class="feed-side">${tag("Confirmed", "green")}<small>Block #${count(t.height)}</small></span></a></li>`,
    )
    .join("");
  const feedPanel = (title, feed, link, action, fallback) =>
    panel(
      title,
      (feed ? `<ul class="feed">${feed}</ul>` : empty(fallback)) +
        `<a class="panel-foot" href="${chainBase}${link}">${action} <span aria-hidden="true">→</span></a>`,
    );
  return `<section class="hero"><h1>Qbitcoin Block Explorer</h1>${searchForm()}</section>
   <section class="metrics" aria-label="Network statistics">${tile("Latest block", network.indexed_height >= 0 ? "#" + count(network.indexed_height) : "—", "⬡", "/blocks")}${tile("Confirmed transfers", count(network.transfer_count), "⇄", "/transactions?kind=transfer")}${tile("Pending transactions", count(network.mempool_count), "◷", "/mempool")}</section>
   <div class="cards">${feedPanel("Latest transfers", txFeed, "/transactions?kind=transfer", "All transfers", "No confirmed transfers yet.")}${feedPanel("Latest blocks", blockFeed, "/blocks", "All blocks", "No blocks yet.")}</div>`;
}
function queryLink(changes) {
  const url = new URL(location.href);
  Object.entries(changes).forEach(([key, value]) =>
    value == null ? url.searchParams.delete(key) : url.searchParams.set(key, value),
  );
  return escapeHTML(url.pathname + url.search);
}
function pager(meta) {
  const start = meta.offset < meta.total ? meta.offset + 1 : 0,
    end = start ? Math.min(meta.offset + meta.limit, meta.total) : 0;
  return `<div class="pager"><span>${count(start)}–${count(end)} / ${count(meta.total)}</span><div class="buttons">${meta.offset ? `<a class="page-link" href="${queryLink({ page: Math.max(1, Math.floor(meta.offset / meta.limit)) })}">← Previous</a>` : ""}${meta.has_more ? `<a class="page-link" href="${queryLink({ page: Math.floor(meta.offset / meta.limit) + 2 })}">Next →</a>` : ""}</div></div>`;
}
function table(headers, rows, emptyText = "No records yet.") {
  return rows.length
    ? `<div class="table-box"><table><thead><tr>${headers.map((h) => "<th scope='col'>" + h + "</th>").join("")}</tr></thead><tbody>${rows.map((r) => "<tr>" + r.map((c) => "<td>" + c + "</td>").join("") + "</tr>").join("")}</tbody></table></div>`
    : empty(emptyText);
}
function txTable(items, address = "") {
  return table(
    ["Transaction ID", "Type", "Block", "Confirmations", "Time"],
    items.map((t) => [
      hashLink("transaction", t.txid, false, address ? "?address=" + enc(address) : ""),
      t.is_coinbase ? tag("Block reward") : tag("Transfer", "lilac"),
      blockLink(t.height),
      count(t.confirmations),
      shortDate(t.time),
    ]),
  );
}
function filters(options, active, key) {
  return `<div class="filters">${options.map(([id, label]) => `<a class="${id === active ? "active" : ""}" href="${queryLink({ [key]: id, page: null })}">${label}</a>`).join("")}</div>`;
}
function listPage(group, result, apiPath, kind) {
  let rows,
    controls = "";
  const labels = {
    blocks: "Block history",
    transactions: "Transaction history",
    addresses: "Observed addresses",
    mempool: "Pending transactions",
  };
  if (group === "blocks")
    rows = table(
      ["Block", "Transactions", "Time"],
      result.data.map((b) => [
        blockLink(b.height),
        count(b.tx_count),
        date(b.time),
      ]),
    );
  if (group === "transactions") {
    rows = txTable(result.data);
    controls = filters(
      [
        ["all", "All"],
        ["transfer", "Transfers"],
        ["coinbase", "Block rewards"],
      ],
      kind,
      "kind",
    );
  }
  if (group === "addresses")
    rows = table(
      ["Address", "Total received"],
      result.data.map((a) => [hashLink("address", a.address), money(a.received_sat)]),
    );
  if (group === "mempool")
    rows = table(
      ["Transaction ID", "First seen", "Transaction fee"],
      result.data.map((t) => [hashLink("transaction", t.txid), date(t.time), money(t.fee_sat)]),
      "No pending transactions.",
    );
  return (
    titlePage(group, labelMap[group]) +
    panel(labels[group], rows + pager(result.meta), controls) + jsonLink(apiPath)
  );
}
function blockPage(b, result, path) {
  return (
    titlePage("blocks", "Block #" + count(b.height)) +
    detail([
      ["Status", tag("Confirmed", "green") + " · " + counted(b.confirmations, "confirmation")],
      ["Time", date(b.time)],
      ["Transactions", count(b.tx_count)],
      ["Previous block", b.previous_hash ? blockLink(b.height - 1) : "—"],
      ["Next block", b.next_hash ? blockLink(b.height + 1) : "—"],
    ]) +
    `<div class="section-gap">${panel("Transactions in this block", txTable(result.data) + pager(result.meta))}</div>` +
    technical(detail([
      ["Block hash", `<span class="hash">${escapeHTML(b.hash)}</span>` + copy(b.hash)],
      ["Size / weight", bytes(b.size) + " / " + count(b.weight) + " WU"],
      ["Merkle root", `<span class="hash">${escapeHTML(b.merkle_root)}</span>` + copy(b.merkle_root)],
      ["Bits / nonce", escapeHTML(b.bits) + " / " + count(b.nonce)],
    ]), path)
  );
}
function txPage(t, path, address) {
  const pending = t.status === "mempool";
  const recipients = t.outputs.filter((o) => o.address);
  const senders = [...new Set(t.inputs.map((i) => i.address))];
  const focused = recipients.filter((o) => o.address === address);
  const payments = recipients.map((o) => {
    const selected = o.address === address ? ' class="selected-payment"' : "";
    return `<li${selected}><span>${hashLink("address", o.address)}${copy(o.address)}</span><strong>${money(o.value_sat)}</strong></li>`;
  });
  const summary = [
    ["Status", pending ? tag("Pending", "warn") : tag("Confirmed", "green") + " · " + counted(t.confirmations, "confirmation")],
  ];
  if (focused.length) {
    const received = focused.reduce((sum, o) => sum + BigInt(o.value_sat), 0n);
    summary.push(["Received by the selected address", `<strong class="received-amount">${money(received)}</strong>`]);
  }
  if (t.is_coinbase) {
    summary.push(["Source", "Block reward"]);
  } else {
    const sources = senders.map((a) => a ? hashLink("address", a) + copy(a) : "Input with no known address");
    summary.push(["Sender", sources.join("<br>")]);
  }
  const changeNote = recipients.length > 1
    ? '<small class="muted">Outputs may include change returned to the sender.</small>'
    : "";
  summary.push(
    ["Recipients and amounts", payments.length ? `<ul class="payment-list">${payments.join("")}</ul>` + changeNote : "No address payments"],
    ["Transaction fee", t.is_coinbase ? "Not applicable" : money(t.fee_sat)],
    ["Block", pending ? "Awaiting a block" : blockLink(t.height)],
    [pending ? "First seen" : "Block time", date(t.time)],
    ["Transaction ID", `<span class="hash">${escapeHTML(t.txid)}</span>` + copy(t.txid)],
  );
  const ins = t.inputs
    .map(
      (i) =>
        `<div class="output-card"><strong>${t.is_coinbase ? "Block reward" : money(i.value_sat)}</strong>${i.address ? hashLink("address", i.address, true) : ""}${i.prev_txid ? `<p>Previous output · ${hashLink("transaction", i.prev_txid)} : ${i.prev_n}</p>` : ""}${i.witness_sizes.length ? `<p>Witness · ${i.witness_sizes.map(count).join(" + ")} bytes</p>` : ""}</div>`,
    )
    .join("");
  const outs = t.outputs
    .map(
      (o) =>
        `<div class="output-card"><strong>${money(o.value_sat)}</strong>${o.address ? hashLink("address", o.address, true) : tag(o.script_type)}<p>Output #${o.n} · ${o.spent_by ? "Spent by " + hashLink("transaction", o.spent_by) : o.script_type === "nulldata" ? "Data" : t.status === "mempool" ? "Pending" : "Unspent"}</p></div>`,
    )
    .join("");
  return (
    titlePage("transactions", t.is_coinbase ? "Block reward" : "Transaction summary") + detail(summary) +
    technical(detail([
      ["Total output value", money(t.output_sat)],
      ["Size / virtual size", bytes(t.size) + " / " + sizeText(t)],
      ["Witness transaction ID", `<span class="hash">${escapeHTML(t.wtxid)}</span>` + copy(t.wtxid)],
    ]) +
    `<div class="cards section-gap">${panel("Inputs (" + count(t.inputs.length) + ")", ins)}${panel("Outputs (" + count(t.outputs.length) + ")", outs)}</div>`, path)
  );
}
function addressPage(a, result, path, tab) {
  const body =
    tab === "utxos"
      ? table(
          ["Source transaction", "Output", "Value", "Block"],
          result.data.map((o) => [
            hashLink("transaction", o.txid),
            "#" + o.n,
            money(o.value_sat),
            blockLink(o.height),
          ]),
        )
      : txTable(result.data, a.address);
  return (
    titlePage("addresses", "Address summary") +
    detail([
      ["Confirmed balance", `<strong class="received-amount">${money(a.balance_sat)}</strong>`],
      ["Address", `<span class="hash">${escapeHTML(a.address)}</span>` + copy(a.address)],
      ["Transactions", count(a.transaction_count)],
    ]) +
    `<div class="section-gap">${panel(
      tab === "utxos" ? "Unspent outputs" : "Address transactions",
      body + pager(result.meta),
      filters(
        [
          ["transactions", "Transactions"],
          ["utxos", "Unspent outputs"],
        ],
        tab,
        "tab",
      ),
    )}</div>` +
    technical(detail([
      ["Address type", "ML-DSA-87 · Witness v2"],
      ["Total received", money(a.received_sat)],
      ["Total spent", money(a.spent_sat)],
      ["Unspent output count", count(a.utxo_count)],
    ]), path)
  );
}
function apiPage(blocks, txs, addresses) {
  const b = blocks[0],
    t = txs[0],
    a = addresses[0];
  apiExamples = [
    ["/network", "/network"],
    ["/blocks", "/blocks?limit=3"],
    ["/transactions", "/transactions?kind=transfer&limit=3"],
    ["/addresses", "/addresses?limit=3"],
    ["/mempool", "/mempool"],
  ];
  if (b)
    apiExamples.push(
      ["/blocks/{height_or_hash}", "/blocks/" + b.height],
      ["/blocks/{id}/transactions", "/blocks/" + b.height + "/transactions"],
    );
  if (t)
    apiExamples.push(
      ["/transactions/{txid}", "/transactions/" + t.txid],
      ["/outpoints/{txid}/{vout}", "/outpoints/" + t.txid + "/0"],
    );
  if (a)
    apiExamples.push(
      ["/addresses/{address}", "/addresses/" + a.address],
      ["/addresses/{address}/transactions", "/addresses/" + a.address + "/transactions"],
      ["/addresses/{address}/utxos", "/addresses/" + a.address + "/utxos"],
    );
  if (b) apiExamples.push(["/search?q={query}", "/search?q=" + b.height]);
  const options = apiExamples
    .map(
      ([name], i) =>
        `<li><button data-example="${i}" type="button"><span class="verb">GET</span><span class="endpoint">${escapeHTML(name)}</span></button></li>`,
    )
    .join("");
  return (
    titlePage("api", "JSON API") +
    `<p class="hint"><a class="textlink contract" href="${chainBase}/api/v1/openapi.json" target="_blank" rel="noopener">OpenAPI 3.1 ↗</a> The base path is <code>${chainBase}/api/v1</code>. Amounts are in integer satoshis. Paginate lists with <code>limit</code> (1–100) and <code>offset</code>.</p><div class="api-docs">${panel("Endpoints", `<ul class="endpoints">${options}</ul>`)}<section class="panel api-preview">${sectionHead("Live response", '<a id="preview-link" class="panel-link" target="_blank" rel="noopener">Open JSON ↗</a>')}<pre id="preview" tabindex="0">Loading…</pre></section></div>`
  );
}
async function preview(index) {
  const host = document.querySelector("#preview");
  if (!host || !apiExamples[index]) return;
  const ticket = ++apiExampleRequest,
    path = apiExamples[index][1];
  document
    .querySelectorAll("[data-example]")
    .forEach((b) => b.classList.toggle("active", Number(b.dataset.example) === index));
  document.querySelector("#preview-link").href = chainBase + "/api/v1" + path;
  host.textContent = "Loading…";
  try {
    const reply = await get(path);
    if (ticket === apiExampleRequest) host.textContent = JSON.stringify(reply, null, 2);
  } catch (e) {
    if (ticket === apiExampleRequest) host.textContent = e.message;
  }
}
async function render(reset = false) {
  const token = ++generation,
    parts = location.pathname.slice(chainBase.length).split("/").filter(Boolean),
    [group, id] = parts;
  const params = new URLSearchParams(location.search);
  const page = Number(params.get("page") || 1);
  const paging =
    "limit=20&offset=" + (Number.isInteger(page) && page >= 1 && page <= 100000000 ? (page - 1) * 20 : 0);
  const kind = params.get("kind") || "all",
    tab = params.get("tab") === "utxos" ? "utxos" : "transactions";
  const nav = { block: "blocks", tx: "transactions", address: "addresses" }[group] || group || "home";
  document.querySelectorAll("[data-nav]").forEach((a) => {
    if (a.dataset.nav === nav) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  try {
    const net = (await get("/network")).data;
    if (token !== generation) return;
    badge(net);
    let content,
      pageName = labelMap[nav] || "Details";
    if (!group) {
      const [blocks, txs] = await Promise.all([
        get("/blocks?limit=5"),
        get("/transactions?kind=transfer&limit=5"),
      ]);
      content = home(net, blocks.data, txs.data);
    } else if (group === "api") {
      const [b, t, a] = await Promise.all([
        get("/blocks?limit=1"),
        get("/transactions?limit=1"),
        get("/addresses?limit=1"),
      ]);
      content = apiPage(b.data, t.data, a.data);
    } else if (["blocks", "transactions", "addresses", "mempool"].includes(group)) {
      const path = "/" + group + "?" + paging + (group === "transactions" ? "&kind=" + enc(kind) : "");
      content = listPage(group, await get(path), path, kind);
    } else if (group === "block" && id) {
      const path = "/blocks/" + enc(id);
      const [block, txs] = await Promise.all([get(path), get(path + "/transactions?" + paging)]);
      content = blockPage(block.data, txs, path);
      pageName = "Block #" + block.data.height;
    } else if (group === "tx" && id) {
      const path = "/transactions/" + enc(id);
      content = txPage((await get(path)).data, path, (params.get("address") ?? params.get("adres"))?.toLowerCase());
      pageName = "Transaction " + short(id);
    } else if (group === "address" && id) {
      const path = "/addresses/" + enc(id);
      const [addr, items] = await Promise.all([get(path), get(path + "/" + tab + "?" + paging)]);
      content = addressPage(addr.data, items, path, tab);
      pageName = "Address " + short(id);
    } else throw new Error("Page not found.");
    if (token !== generation) return;
    const detailsOpen = !reset && main.querySelector(".technical")?.open;
    main.innerHTML = (group ? searchForm(true) : "") + content;
    if (detailsOpen && main.querySelector(".technical")) main.querySelector(".technical").open = true;
    document.title = pageName + " · QBIT Explorer";
    lastStatus = statusKey(net);
    if (group === "api") preview(0);
    if (reset) {
      window.scrollTo(0, 0);
      main.focus({ preventScroll: true });
    }
  } catch (error) {
    if (token !== generation) return;
    main.innerHTML = searchForm(true) + `<section class="error"><h1>Could not display data</h1><p>${escapeHTML(error.message)}</p><a class="outline" href="${chainBase}/">Return home</a></section>`;
  }
}
function navigate(path) {
  history.pushState(null, "", path);
  render(true);
}
document.addEventListener("submit", async (event) => {
  const form = event.target.closest(".search");
  if (!form) return;
  event.preventDefault();
  const input = form.elements.q,
    message = form.nextElementSibling;
  message.textContent = "";
  const start = location.href;
  try {
    const match = (await get("/search?q=" + enc(input.value.trim()))).data;
    if (location.href === start) navigate(urlFor(match.type, match.id));
  } catch (error) {
    message.textContent = error.message;
    input.focus();
  }
});
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy]");
  if (button) {
    try {
      await navigator.clipboard.writeText(button.dataset.copy);
      button.classList.add("done");
      button.setAttribute("aria-label", "Copied");
      setTimeout(() => {
        button.classList.remove("done");
        button.setAttribute("aria-label", "Copy to clipboard");
      }, 1400);
    } catch {
      window.prompt("Value to copy", button.dataset.copy);
    }
    return;
  }
  const example = event.target.closest("[data-example]");
  if (example) {
    preview(Number(example.dataset.example));
    return;
  }
  const a = event.target.closest("a[href]");
  if (
    !a ||
    a.target ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey
  )
    return;
  const url = new URL(a.href);
  if (a.hasAttribute("data-chain-switch") || url.origin !== location.origin || url.pathname.startsWith(chainBase + "/api/v1") || url.hash) return;
  event.preventDefault();
  navigate(url.pathname + url.search);
});
window.addEventListener("popstate", () => render(true));
document.addEventListener("keydown", (e) => {
  if (
    e.key === "/" &&
    !e.metaKey &&
    !e.ctrlKey &&
    !e.altKey &&
    !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)
  ) {
    const input = document.querySelector("#chain-query");
    if (input) {
      e.preventDefault();
      input.focus();
    }
  }
});
setInterval(async () => {
  if (
    document.hidden ||
    document.activeElement?.matches("input,select,button,[data-example]") ||
    location.pathname === chainBase + "/api"
  )
    return;
  try {
    const net = (await get("/network")).data;
    badge(net);
    if (lastStatus !== statusKey(net)) render();
  } catch {}
}, 10000);
render();
