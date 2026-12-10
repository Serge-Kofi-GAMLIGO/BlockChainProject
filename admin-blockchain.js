const adminBlockRows = document.querySelector("#admin-block-rows");
const adminLoadMore = document.querySelector("#admin-load-more");
let nextBlockBefore = null;

function renderBlockBatch(blocks, append) {
  if (!append) adminBlockRows.replaceChildren();
  if (!blocks.length && !adminBlockRows.childElementCount) {
    window.StrateAdmin.showEmptyRow(adminBlockRows, 7, "Aucun bloc disponible.");
  }
  for (const block of blocks) {
    const row = adminBlockRows.insertRow();
    window.StrateAdmin.addLinkCell(
      row,
      `/explorer/blocks/${encodeURIComponent(block.index)}`,
      `#${block.index}`
    );
    window.StrateAdmin.addHashCell(row, block.hash);
    window.StrateAdmin.addHashCell(row, block.previous_hash);
    window.StrateAdmin.addCell(row, block.transaction_count);
    window.StrateAdmin.addCell(row, window.StrateAdmin.formatDateTime(block.timestamp));
    window.StrateAdmin.addCell(row, block.difficulty);
    const checks = [
      ["Hash", block.hash_valid],
      ["Lien précédent", block.previous_link_valid],
      ["Preuve de travail", block.proof_of_work_valid],
    ];
    const failed = checks.filter(([, valid]) => valid === false).length;
    const passed = checks.filter(([, valid]) => valid === true).length;
    const label = failed
      ? `Échec · ${passed}/3`
      : passed === checks.length
        ? "Valide · 3/3"
        : "Partiel";
    const validationCell = window.StrateAdmin.addCell(row, label);
    validationCell.classList.add("admin-state-cell");
    validationCell.dataset.state = failed
      ? "error"
      : passed === checks.length ? "success" : "warning";
    validationCell.title = checks
      .map(([name, valid]) => `${name} : ${valid === true ? "valide" : valid === false ? "échec" : "non disponible"}`)
      .join(" · ");
  }
}

async function loadAdminBlocks(append = false) {
  const query = new URLSearchParams({ limit: "25" });
  if (append && nextBlockBefore !== null) query.set("before", String(nextBlockBefore));
  const result = await window.StrateAdmin.json(`/api/explorer/blocks?${query}`);
  nextBlockBefore = result.next_before;
  renderBlockBatch(window.StrateAdmin.requireArray(result, "blocks"), append);
  adminLoadMore.hidden = nextBlockBefore === null;
}

async function loadBlockchainPage() {
  const refresh = document.querySelector("#admin-refresh");
  refresh.disabled = true;
  try {
    const summary = await window.StrateAdmin.json("/api/explorer/summary");
    document.querySelector("#admin-block-count").textContent = String(summary.block_count);
    document.querySelector("#admin-transaction-count").textContent = String(summary.transaction_count);
    const chainValidity = document.querySelector("#admin-chain-validity");
    chainValidity.textContent = summary.valid ? "Valide" : "Invalide";
    chainValidity.dataset.state = summary.valid ? "success" : "error";
    document.querySelector("#admin-chain-difficulty").textContent = `Difficulté ${summary.difficulty ?? "—"}`;
    await loadAdminBlocks();
    window.StrateAdmin.showMessage("Données de la chaîne actualisées.");
  } finally {
    refresh.disabled = false;
  }
}

document.querySelector("#admin-refresh").addEventListener("click", () => {
  void window.StrateAdmin.run(loadBlockchainPage);
});
adminLoadMore.addEventListener("click", async () => {
  adminLoadMore.disabled = true;
  try {
    await loadAdminBlocks(true);
  } catch (error) {
    window.StrateAdmin.showMessage(error instanceof Error ? error.message : "Chargement impossible.", true);
  } finally {
    adminLoadMore.disabled = false;
  }
});

void window.StrateAdmin.run(loadBlockchainPage);
