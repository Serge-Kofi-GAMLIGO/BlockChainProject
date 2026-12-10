const transactionRows = document.querySelector("#admin-transaction-rows");
const transactionLoadMore = document.querySelector("#admin-load-more");
const transactionSearchResults = document.querySelector("#admin-search-results");
let nextTransactionCursor = null;
let loadedTransactionCount = 0;
let totalTransactionCount = null;
let pendingTransactionCount = 0;

function appendTransactions(transactions) {
  const emptyRow = transactionRows.querySelector("tr td[colspan]");
  emptyRow?.parentElement.remove();
  if (!transactions.length && !transactionRows.childElementCount) {
    window.StrateAdmin.showEmptyRow(transactionRows, 8, "Aucune transaction disponible.");
    return;
  }
  for (const record of transactions) {
    const transaction = record.transaction ?? {};
    const row = transactionRows.insertRow();
    window.StrateAdmin.addLinkCell(
      row,
      `/explorer/transactions/${encodeURIComponent(record.txid)}`,
      window.StrateAdmin.formatHash(record.txid),
      record.txid
    );
    window.StrateAdmin.addCell(row, transaction.operation ?? transaction.type);
    window.StrateAdmin.addCell(row, transaction.sender);
    window.StrateAdmin.addCell(row, transaction.receiver);
    window.StrateAdmin.addCell(row, `${transaction.amount ?? "—"} ${transaction.currency ?? ""}`.trim());
    const statusCell = window.StrateAdmin.addCell(row, "Confirmée");
    statusCell.classList.add("admin-state-cell");
    statusCell.dataset.state = "success";
    window.StrateAdmin.addCell(row, window.StrateAdmin.formatDateTime(record.timestamp));
    window.StrateAdmin.addCell(row, record.block_index);
  }
}

function appendPendingTransactions(transactions) {
  for (const transaction of transactions) {
    const row = transactionRows.insertRow();
    window.StrateAdmin.addCell(row, "—");
    window.StrateAdmin.addCell(row, transaction.operation);
    window.StrateAdmin.addCell(row, transaction.sender);
    window.StrateAdmin.addCell(row, transaction.receiver);
    window.StrateAdmin.addCell(
      row,
      `${transaction.amount ?? "—"} ${transaction.currency ?? ""}`.trim()
    );
    const statusCell = window.StrateAdmin.addCell(row, "En attente");
    statusCell.classList.add("admin-state-cell");
    statusCell.dataset.state = "pending";
    window.StrateAdmin.addCell(row, "—");
    window.StrateAdmin.addCell(row, "—");
  }
}

async function loadTransactions(append = false) {
  const query = new URLSearchParams({ limit: "25" });
  if (append && nextTransactionCursor) query.set("cursor", nextTransactionCursor);
  const transactionRequest = window.StrateAdmin.json(`/api/explorer/transactions?${query}`);
  const [result, summary, state] = append
    ? [await transactionRequest, null, null]
    : await Promise.all([
      transactionRequest,
      window.StrateAdmin.json("/api/explorer/summary"),
      window.StrateAdmin.json("/api/state"),
    ]);
  nextTransactionCursor = result.next_cursor;
  if (!append) {
    transactionRows.replaceChildren();
    loadedTransactionCount = 0;
    totalTransactionCount = summary.transaction_count;
    const pendingTransactions = window.StrateAdmin.requireArray(state, "mempool");
    pendingTransactionCount =
      Number.isInteger(state.pending_count) && state.pending_count >= 0
        ? state.pending_count
        : pendingTransactions.length;
    appendPendingTransactions(pendingTransactions);
  }
  const transactions = window.StrateAdmin.requireArray(result, "transactions");
  appendTransactions(transactions);
  loadedTransactionCount += transactions.length;
  transactionLoadMore.hidden = nextTransactionCursor === null;
  document.querySelector("#admin-transaction-count").textContent =
    `${pendingTransactionCount} en attente · ${loadedTransactionCount} confirmée(s) affichée(s) sur ${totalTransactionCount ?? "—"}`;
}

document.querySelector("#admin-refresh").addEventListener("click", () => {
  void window.StrateAdmin.run(async () => {
    nextTransactionCursor = null;
    await loadTransactions();
    window.StrateAdmin.showMessage("Liste des transactions actualisée.");
  });
});

transactionLoadMore.addEventListener("click", async () => {
  transactionLoadMore.disabled = true;
  try {
    await loadTransactions(true);
  } catch (error) {
    window.StrateAdmin.showMessage(error instanceof Error ? error.message : "Chargement impossible.", true);
  } finally {
    transactionLoadMore.disabled = false;
  }
});

document.querySelector("#admin-transaction-search").addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = document.querySelector("#transaction-query").value.trim();
  if (!query) {
    window.StrateAdmin.showMessage("Saisissez un identifiant ou un hash.", true);
    return;
  }
  try {
    const result = await window.StrateAdmin.json(
      `/api/explorer/search?${new URLSearchParams({ q: query })}`
    );
    transactionSearchResults.replaceChildren();
    const matches = result.matches ?? [];
    if (!matches.length) {
      const item = document.createElement("li");
      item.textContent = "Aucun résultat.";
      transactionSearchResults.append(item);
    }
    for (const match of matches) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = match.kind === "block"
        ? `/explorer/blocks/${encodeURIComponent(match.id)}`
        : `/explorer/transactions/${encodeURIComponent(match.id)}`;
      link.textContent = match.label;
      item.append(link);
      transactionSearchResults.append(item);
    }
    window.StrateAdmin.showMessage(`${matches.length} résultat(s) de recherche.`);
  } catch (error) {
    window.StrateAdmin.showMessage(error instanceof Error ? error.message : "Recherche impossible.", true);
  }
});

document.querySelector("#admin-clear-search").addEventListener("click", () => {
  document.querySelector("#transaction-query").value = "";
  transactionSearchResults.replaceChildren();
  window.StrateAdmin.showMessage("Recherche effacée.");
});

void window.StrateAdmin.run(loadTransactions);
