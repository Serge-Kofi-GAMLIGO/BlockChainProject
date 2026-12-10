async function loadAdminOverview() {
  const refresh = document.querySelector("#admin-refresh");
  refresh.disabled = true;
  try {
    const [summary, blocks, transactions, nodes, state] = await Promise.all([
      window.StrateAdmin.json("/api/explorer/summary"),
      window.StrateAdmin.json("/api/explorer/blocks?limit=5"),
      window.StrateAdmin.json("/api/explorer/transactions?limit=5"),
      window.StrateAdmin.json("/api/nodes"),
      window.StrateAdmin.json("/api/state"),
    ]);
    const nodeList = window.StrateAdmin.requireArray(nodes, "nodes");
    const onlineNodes = nodeList.filter((node) => node.status === "online").length;
    document.querySelector("#admin-block-count").textContent = String(summary.block_count);
    document.querySelector("#admin-transaction-count").textContent = String(summary.transaction_count);
    const chainValidity = document.querySelector("#admin-chain-validity");
    chainValidity.textContent = summary.valid ? "Valide" : "Invalide";
    chainValidity.dataset.state = summary.valid ? "success" : "error";
    document.querySelector("#admin-chain-difficulty").textContent =
      `Difficulté ${summary.difficulty ?? "—"}`;
    document.querySelector("#admin-pending-count").textContent = String(state.pending_count ?? 0);
    document.querySelector("#admin-node-count-value").textContent =
      `${onlineNodes} / ${nodeList.length}`;
    const environment = nodes.simulation_mode === true
      ? "Simulation isolée"
      : nodes.simulation_mode === false ? "Serveur standard" : "Mode inconnu";
    const topology = nodes.p2p_enabled === true
      ? `${nodes.configured_peer_count ?? "—"} pair(s) P2P`
      : nodes.p2p_enabled === false && nodeList.length === 1 && nodeList[0].role === "local"
        ? "Nœud local seul"
        : nodes.p2p_enabled === false ? "P2P désactivé" : "Topologie inconnue";
    document.querySelector("#admin-network-status").textContent =
      `${environment} · ${topology} · ${onlineNodes} / ${nodeList.length} en ligne`;
    window.StrateAdmin.renderBlocks(
      document.querySelector("#admin-block-rows"),
      window.StrateAdmin.requireArray(blocks, "blocks")
    );
    window.StrateAdmin.renderTransactions(
      document.querySelector("#admin-transaction-rows"),
      window.StrateAdmin.requireArray(transactions, "transactions")
    );
    window.StrateAdmin.renderNodes(
      document.querySelector("#admin-node-rows"),
      nodeList,
      document.querySelector("#admin-node-count")
    );
    window.StrateAdmin.showMessage("Données de supervision actualisées.");
  } finally {
    refresh.disabled = false;
  }
}

document.querySelector("#admin-refresh").addEventListener("click", () => {
  void window.StrateAdmin.run(loadAdminOverview);
});

void window.StrateAdmin.run(loadAdminOverview);
