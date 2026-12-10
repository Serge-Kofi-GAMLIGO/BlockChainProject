function renderMempool(transactions) {
  const body = document.querySelector("#admin-mempool-rows");
  body.replaceChildren();
  if (!transactions.length) {
    window.StrateAdmin.showEmptyRow(body, 5, "La mempool est vide.");
    return;
  }
  for (const transaction of transactions) {
    const row = body.insertRow();
    window.StrateAdmin.addCell(row, transaction.operation);
    window.StrateAdmin.addCell(row, transaction.sender);
    window.StrateAdmin.addCell(row, transaction.receiver);
    window.StrateAdmin.addCell(row, `${transaction.amount ?? "—"} ${transaction.currency ?? ""}`.trim());
    const statusCell = window.StrateAdmin.addCell(row, "En attente");
    statusCell.classList.add("admin-state-cell");
    statusCell.dataset.state = "pending";
  }
}

async function loadMempool() {
  const body = document.querySelector("#admin-mempool-rows");
  const status = document.querySelector("#admin-mempool-status");
  const mine = document.querySelector("#admin-mine");
  status.textContent = "Chargement…";
  status.dataset.state = "loading";
  mine.disabled = true;
  try {
    const state = await window.StrateAdmin.json("/api/state");
    const transactions = window.StrateAdmin.requireArray(state, "mempool");
    document.querySelector("#admin-pending-count").textContent =
      String(state.pending_count ?? transactions.length);
    status.textContent = transactions.length ? "Active" : "Vide";
    status.dataset.state = transactions.length ? "active" : "empty";
    renderMempool(transactions);
    mine.disabled = transactions.length === 0;
    mine.textContent = `Miner la mempool${transactions.length ? ` (${transactions.length})` : ""}`;
    window.StrateAdmin.showMessage("État de la mempool actualisé.");
  } catch (error) {
    status.textContent = "Erreur";
    status.dataset.state = "error";
    window.StrateAdmin.showEmptyRow(body, 5, "Impossible de charger la mempool.");
    throw error;
  }
}

document.querySelector("#admin-refresh").addEventListener("click", () => {
  void window.StrateAdmin.run(loadMempool);
});

document.querySelector("#admin-mine").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const result = await window.StrateAdmin.json("/api/mine", { method: "POST" });
    window.StrateAdmin.showToast(`${result.transactions_mined} transaction(s) minée(s).`);
    await loadMempool();
  } catch (error) {
    window.StrateAdmin.showMessage(error instanceof Error ? error.message : "Minage impossible.", true);
    button.disabled = document.querySelector("#admin-mempool-status").dataset.state !== "active";
  }
});

void window.StrateAdmin.run(loadMempool);
