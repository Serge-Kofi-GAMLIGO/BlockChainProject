const networkFrame = document.querySelector("#admin-network-frame");

networkFrame.addEventListener("load", () => {
  const frameDocument = networkFrame.contentDocument;
  if (!frameDocument) return;
  const resizeFrame = () => {
    networkFrame.style.height = `${Math.max(800, frameDocument.documentElement.scrollHeight)}px`;
  };
  resizeFrame();
  if (window.ResizeObserver) {
    new ResizeObserver(resizeFrame).observe(frameDocument.documentElement);
  }
});

function addNodeDetail(details, label, value, options = {}) {
  const term = document.createElement("dt");
  term.textContent = label;
  const description = document.createElement("dd");
  description.textContent = value == null || value === "" ? "—" : String(value);
  if (options.monospaced) description.classList.add("is-monospaced");
  if (options.title) description.title = options.title;
  details.append(term, description);
}

function renderSupervisedNodes(nodes) {
  const container = document.querySelector("#admin-supervised-nodes");
  container.replaceChildren();
  const onlineCount = nodes.filter((node) => node.status === "online").length;
  document.querySelector("#admin-node-count").textContent =
    `${onlineCount} / ${nodes.length} en ligne`;
  if (!nodes.length) {
    const empty = document.createElement("p");
    empty.className = "admin-node-placeholder";
    empty.textContent = "Aucun nœud supervisé.";
    container.append(empty);
    return;
  }

  for (const node of nodes) {
    const card = document.createElement("article");
    card.className = "admin-node-card";
    const heading = document.createElement("header");
    const title = document.createElement("h3");
    title.textContent = node.name ?? (node.role === "local" ? "Nœud local" : "Nœud pair");
    const status = document.createElement("span");
    status.className = "admin-node-status";
    status.dataset.state = node.status === "online" ? "success" : "error";
    status.textContent = node.status === "online" ? "En ligne" : "Hors ligne";
    heading.append(title, status);
    card.append(heading);

    const details = document.createElement("dl");
    addNodeDetail(details, "Adresse", node.address ?? node.id, { monospaced: true });
    addNodeDetail(details, "Blocs", node.block_count);
    addNodeDetail(
      details,
      "Validité",
      node.valid === true ? "Valide" : node.valid === false ? "Invalide" : "Indisponible"
    );
    addNodeDetail(details, "En attente", node.pending_count);
    addNodeDetail(details, "Difficulté", node.difficulty);
    addNodeDetail(details, "Hash de tête", window.StrateAdmin.formatHash(node.tip_hash), {
      monospaced: true,
      title: node.tip_hash ?? "",
    });
    card.append(details);
    if (node.error) {
      const error = document.createElement("p");
      error.className = "admin-node-error";
      error.textContent = String(node.error);
      card.append(error);
    }
    container.append(card);
  }
}

function renderLocalConfiguration(result, nodes) {
  const configuration = document.querySelector("#admin-node-config");
  configuration.replaceChildren();
  const localNode = nodes.find((node) => node.role === "local");
  const topology = result.p2p_enabled === true
    ? `${result.configured_peer_count} pair(s) P2P`
    : nodes.length === 1 && localNode ? "Nœud local seul" : "P2P désactivé";
  addNodeDetail(
    configuration,
    "Mode serveur",
    result.simulation_mode === true
      ? "Simulation isolée"
      : result.simulation_mode === false ? "Serveur standard" : "Indisponible"
  );
  addNodeDetail(configuration, "Topologie", topology);
  addNodeDetail(configuration, "Identifiant", result.local_id, { monospaced: true });
  addNodeDetail(configuration, "Adresse", localNode?.address ?? result.local_id, {
    monospaced: true,
  });
  addNodeDetail(configuration, "Port", localNode?.port);
  addNodeDetail(
    configuration,
    "Réseau pair-à-pair",
    result.p2p_enabled === true
      ? "Activé"
      : result.p2p_enabled === false ? "Désactivé" : "Indisponible"
  );
  addNodeDetail(configuration, "Pairs configurés", result.configured_peer_count);
  addNodeDetail(configuration, "Nœud local", localNode?.name);
  addNodeDetail(configuration, "Créé le", window.StrateAdmin.formatDateTime(localNode?.created_at));
}

async function loadNodes() {
  const container = document.querySelector("#admin-supervised-nodes");
  try {
    const result = await window.StrateAdmin.json("/api/nodes");
    const nodes = window.StrateAdmin.requireArray(result, "nodes");
    renderSupervisedNodes(nodes);
    renderLocalConfiguration(result, nodes);
    window.StrateAdmin.showMessage("État des nœuds actualisé.");
  } catch (error) {
    container.replaceChildren();
    const message = document.createElement("p");
    message.className = "admin-node-placeholder is-error";
    message.textContent = error instanceof Error
      ? error.message
      : "Impossible de charger les nœuds.";
    container.append(message);
    throw error;
  }
}

document.querySelector("#admin-refresh").addEventListener("click", () => {
  void window.StrateAdmin.run(loadNodes);
});

void window.StrateAdmin.run(loadNodes);
