const rows = document.querySelector("#transaction-rows");
const searchInput = document.querySelector("#search-input");
const graphStage = document.querySelector("#graph-stage");
const graphViewport = document.querySelector("#graph-viewport");
const graphStageFrame = document.querySelector("#graph-stage-frame");
const geoMap = document.querySelector("#geo-map");
const geoMapTiles = document.querySelector("#geo-map-tiles");
const geoMapLeaders = document.querySelector("#geo-map-leaders");
const geoMapMarkers = document.querySelector("#geo-map-markers");
const geoMapMessage = document.querySelector("#geo-map-message");
const geoMapPlaceholder = document.querySelector("#geo-map-placeholder");
const geoMapUnlocated = document.querySelector("#geo-map-unlocated");
const geoMapAttribution = document.querySelector("#geo-map-attribution");
const blockTopology = document.querySelector("#block-topology");
const blockTopologyCanvas = document.querySelector("#block-topology-canvas");
const blockTopologyLinks = document.querySelector("#block-topology-links");
const blockTopologyNodes = document.querySelector("#block-topology-nodes");
const mapLocateButton = document.querySelector("#map-locate");
const backToNodesButton = document.querySelector("#back-to-nodes");
const mapConsentDialog = document.querySelector("#map-consent-dialog");
const mapConsentForm = document.querySelector("#map-consent-form");
const mapConsentCheckbox = document.querySelector("#map-consent-checkbox");
const mapConsentConfirm = document.querySelector("#confirm-map-consent");
const inspectorContent = document.querySelector("#inspector-content");
const toast = document.querySelector("#toast");

let chainState = null;
let nodeMap = null;
const connectionQualityHistory = [];
let selectedNodeId = null;
let selectedNodeChain = null;
let selectedNodeChainId = null;
let selectedNodeChainLoading = false;
let selectedNodeChainError = null;
let activeGraphMode = "nodes";
let selectedBlockIndex = null;
let activePanel = "details";
let activeView = "map";
let zoom = 15;
let blockScale = 1;
let dataVisible = false;
let geoMapState = null;
let mapRenderFrame = 0;
let mapDrag = null;
let transactionTypeFilter = "all";
let toastTimer;
const tileSize = 256;
const defaultMapZoom = 15;
const tileServer = "https://tile.openstreetmap.org";
localStorage.removeItem("strate.maptiler.apiKey");

const transactionOperationLabels = {
  node_created: "Création d’un nœud",
  genesis: "Création du registre",
  transfer: "Transfert",
  payment: "Paiement",
  refund: "Remboursement",
  deposit: "Dépôt",
  withdrawal: "Retrait",
  faucet: "Crédit de démonstration",
  other: "Autres données"
};

const transactionOperationDescriptions = {
  node_created: "Création d’un nœud dans le réseau P2P.",
  genesis: "Création du registre et initialisation de la réserve.",
  transfer: "Transfert de fonds entre deux comptes.",
  payment: "Paiement de biens ou de services.",
  refund: "Remboursement d’une transaction antérieure.",
  deposit: "Dépôt de fonds sur un compte.",
  withdrawal: "Retrait de fonds d’un compte.",
  other: "Enregistrement de données dans le registre."
};

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[character]);
}

function blocks() {
  return chainState?.chain ?? [];
}

function displayedChainState() {
  if (!selectedNodeId || selectedNodeId === nodeMap?.local_id) return chainState;
  return selectedNodeChainId === selectedNodeId ? selectedNodeChain : null;
}

function displayedBlocks() {
  return displayedChainState()?.chain ?? [];
}

function transactionsForBlock(block) {
  const data = block.data ?? {};
  if (Array.isArray(data.transactions)) return data.transactions;
  return data.type === "transaction" ? [data] : [];
}

function difficultyForTransactionCount(height, transactionCount) {
  const schedule = chainState?.difficulty_schedule ?? [
    { from_height: 1, difficulty: chainState?.difficulty ?? 0 }
  ];
  const baseDifficulty = [...schedule].reverse().find((rule) => height >= rule.from_height)?.difficulty
    ?? chainState?.difficulty
    ?? 0;
  return Math.min(
    baseDifficulty + Math.max(0, transactionCount - 1),
    Math.max(baseDifficulty, 4)
  );
}

function blockAlias(block) {
  return block.index === 0 ? "GENESIS" : `BLOC-${String(block.index).padStart(4, "0")}`;
}

function hashAlias(hash) {
  return hash ? `0x${hash.slice(0, 8).toUpperCase()}` : "—";
}

function shortDate(timestamp) {
  return new Date(timestamp * 1000).toLocaleString("fr-FR", {
    dateStyle: "short",
    timeStyle: "medium"
  });
}

function countUp(element, finalText) {
  const text = String(finalText);
  const numeric = text.match(/^([^0-9-]*)(-?\d+(?:[.,]\d+)?)(.*)$/);
  if (!numeric) {
    element.textContent = text;
    delete element.dataset.countUpValue;
    return;
  }

  const [, prefix, numberText, suffix] = numeric;
  const target = Number(numberText.replace(",", "."));
  const decimals = (numberText.split(/[.,]/)[1] ?? "").length;
  const start = Number(element.dataset.countUpValue ?? 0);
  const duration = 800;
  const previousFrame = Number(element.dataset.countUpFrame);
  if (previousFrame) cancelAnimationFrame(previousFrame);

  const render = (value) => {
    const formatted = value.toFixed(decimals).replace(".", numberText.includes(",") ? "," : ".");
    element.textContent = `${prefix}${formatted}${suffix}`;
  };

  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || start === target) {
    render(target);
    element.dataset.countUpValue = String(target);
    return;
  }

  const startedAt = performance.now();
  const step = (now) => {
    const progress = Math.min((now - startedAt) / duration, 1);
    const eased = 1 - (1 - progress) ** 3;
    render(start + (target - start) * eased);
    if (progress < 1) {
      element.dataset.countUpFrame = String(requestAnimationFrame(step));
    } else {
      element.dataset.countUpValue = String(target);
      delete element.dataset.countUpFrame;
    }
  };
  element.dataset.countUpFrame = String(requestAnimationFrame(step));
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("is-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("is-visible"), 2800);
}

function formatValue(alias, raw = alias) {
  const displayed = dataVisible ? raw : alias;
  return `<span class="sensitive-value" data-alias="${escapeHtml(alias)}" data-raw="${escapeHtml(raw)}">${escapeHtml(displayed)}</span>`;
}

function detailRow(label, alias, raw = alias, copy = false, rowClass = "") {
  const value = formatValue(alias, raw);
  const content = copy
    ? `<span class="copy-value">${value}<button type="button" data-copy-alias="${escapeHtml(alias)}" data-copy-raw="${escapeHtml(raw)}" aria-label="Copier ${escapeHtml(label)}"><img src="./assets/copy.svg" alt="" /></button></span>`
    : value;
  return `<div class="detail-row${rowClass ? ` ${rowClass}` : ""}"><span>${escapeHtml(label)}</span><strong>${content}</strong></div>`;
}

function nodeMapIssueText() {
  if (!nodeMap?.error) return "";
  if (nodeMap.error.includes("404") && nodeMap.error.includes("/api/nodes")) {
    return "La supervision des nœuds est indisponible; leur état n’est pas vérifié.";
  }
  return `Impossible de vérifier les pairs : ${nodeMap.error}`;
}

function recordConnectionQuality(nodes) {
  const onlineNodes = nodes.slice(0, 3).filter((node) => node.status === "online");
  const readings = onlineNodes.map((node) => Number(node.latency_ms)).filter(Number.isFinite);
  const averageLatency = readings.length
    ? readings.reduce((sum, reading) => sum + reading, 0) / readings.length
    : null;
  connectionQualityHistory.push({ onlineCount: Math.min(onlineNodes.length, 3), averageLatency });
  if (connectionQualityHistory.length > 48) connectionQualityHistory.shift();
}

function renderConnectionQuality() {
  const valueElement = document.querySelector("#latency-value");
  const statusElement = document.querySelector("#latency-status");
  const valuesElement = document.querySelector("#latency-values");
  const chart = document.querySelector("#latency-chart");
  if (!valueElement || !statusElement || !valuesElement || !chart) return;

  const nodes = (nodeMap?.nodes ?? []).slice(0, 3);
  const online = nodes.filter((node) => node.status === "online");
  const level = Math.min(online.length, 3);
  const levels = ["Indisponible", "Faible", "Moyenne", "Élevée"];
  valueElement.textContent = levels[level];
  valueElement.dataset.level = String(level);
  statusElement.textContent = nodes.length
    ? "Signal basé sur les nœuds actifs"
    : "En attente des nœuds";

  const readings = online.map((node) => Number(node.latency_ms)).filter(Number.isFinite);
  const average = readings.length ? readings.reduce((sum, item) => sum + item, 0) / readings.length : null;
  const count = document.createElement("span");
  count.className = "latency-stat";
  const countValue = document.createElement("strong");
  countValue.textContent = `${online.length}/${nodes.length}`;
  const countLabel = document.createElement("span");
  countLabel.textContent = "nœuds en ligne";
  count.append(countValue, countLabel);
  const latency = document.createElement("span");
  latency.className = "latency-stat";
  const latencyValue = document.createElement("strong");
  latencyValue.textContent = average === null
    ? "— ms"
    : `${average.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} ms`;
  const latencyLabel = document.createElement("span");
  latencyLabel.textContent = "latence moyenne";
  latency.append(latencyValue, latencyLabel);
  valuesElement.replaceChildren(count, latency);

  const path = chart.querySelector("[data-quality-line]");
  const point = chart.querySelector("[data-quality-point]");
  const timeAxis = chart.querySelector("[data-time-axis]");
  const samples = connectionQualityHistory.slice(-7);
  const yForSample = (sample, index) => {
    const baseline = samples
      .slice(Math.max(0, index - 6), index)
      .map((item) => item.averageLatency)
      .filter(Number.isFinite);
    const reference = baseline.length
      ? baseline.reduce((sum, reading) => sum + reading, 0) / baseline.length
      : sample.averageLatency;
    const spread = Number.isFinite(reference) ? Math.max(0.06, Math.abs(reference) * 0.02) : 1;
    const deviation = Number.isFinite(sample.averageLatency) && Number.isFinite(reference)
      ? Math.max(-1, Math.min(1, (sample.averageLatency - reference) / spread))
      : 0;
    return Math.max(10, Math.min(44, 27 + deviation * 17));
  };
  const points = samples.map((sample, index) => ({
    x: samples.length < 2 ? 220 : (index / (samples.length - 1)) * 220,
    y: yForSample(sample, index),
  }));
  let curve = points.length ? `M${points[0].x.toFixed(1)},${points[0].y.toFixed(1)}` : "";
  for (let index = 1; index < points.length - 1; index += 1) {
    const current = points[index];
    const next = points[index + 1];
    const midpointX = (current.x + next.x) / 2;
    const midpointY = (current.y + next.y) / 2;
    curve += ` Q${current.x.toFixed(1)},${current.y.toFixed(1)} ${midpointX.toFixed(1)},${midpointY.toFixed(1)}`;
  }
  if (points.length > 1) {
    const last = points.at(-1);
    curve += ` T${last.x.toFixed(1)},${last.y.toFixed(1)}`;
  }
  path.setAttribute("d", curve);
  chart.dataset.level = String(level);
  timeAxis.replaceChildren();
  samples.forEach((sample, index) => {
    const x = samples.length < 2 ? 220 : (index / (samples.length - 1)) * 220;
    const secondsAgo = (samples.length - index - 1) * 5;
    const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
    label.classList.add("latency-time-label");
    label.setAttribute("x", x.toFixed(1));
    label.setAttribute("y", "61");
    label.setAttribute("text-anchor", index === 0 ? "start" : index === samples.length - 1 ? "end" : "middle");
    label.textContent = secondsAgo === 0 ? "0s" : `-${secondsAgo}s`;
    timeAxis.append(label);
  });
  if (samples.length) {
    point.setAttribute("cx", "220");
    point.setAttribute("cy", yForSample(samples.at(-1), samples.length - 1).toFixed(1));
    point.removeAttribute("display");
  } else {
    point.setAttribute("display", "none");
  }
}

function renderMetrics() {
  document.querySelector(".metrics").classList.toggle("is-block-view", activeGraphMode === "blocks");
  const allBlocks = blocks();
  const transactionCount = allBlocks.reduce(
    (count, block) => count + transactionsForBlock(block).length,
    0
  );
  const nodes = nodeMap?.nodes ?? [];
  const onlineNodes = nodes.filter((node) => node.status === "online");
  const allNodesValid = nodes.length > 0 && onlineNodes.length === nodes.length &&
    nodes.every((node) => node.valid);
  const tipHashes = new Set(onlineNodes.map((node) => node.tip_hash));
  const synchronized = allNodesValid && tipHashes.size === 1 &&
    nodes.every((node) => node.block_count === onlineNodes[0]?.block_count);
  const discoveryIssue = nodeMapIssueText();
  const networkStatus = nodeMap?.error
    ? "Pairs inconnus"
    : nodes.length <= 1
      ? "Isolé"
      : !allNodesValid
        ? "Partiel"
        : synchronized
          ? "Cohérent"
          : "Divergent";

  if (activeGraphMode === "blocks") {
    const currentChain = displayedChainState();
    const currentBlocks = displayedBlocks();
    const selectedBlock = currentBlocks.find((block) => block.index === selectedBlockIndex)
      ?? currentBlocks.at(-1);
    const blockTransactions = selectedBlock ? transactionsForBlock(selectedBlock).length : 0;
    const currentNode = nodes.find((node) => node.id === selectedNodeId);
    document.querySelector("#metric-blocks-label").textContent = "BLOCS DANS LA CHAÎNE";
    document.querySelector("#metric-transactions-label").textContent = "BLOC SÉLECTIONNÉ";
    document.querySelector("#metric-interval-label").textContent = "TRANSACTIONS DU BLOC";
    document.querySelector("#metric-validity-label").textContent = "VALIDITÉ DE LA CHAÎNE";
    countUp(document.querySelector("#metric-blocks"), String(currentBlocks.length));
    document.querySelector("#metric-blocks-note").textContent = currentNode?.name ?? "Nœud sélectionné";
    document.querySelector("#metric-transactions").textContent = selectedBlock ? blockAlias(selectedBlock) : "—";
    document.querySelector("#metric-transactions-note").textContent = selectedBlock
      ? `Hauteur ${selectedBlock.index}` : selectedNodeChainLoading ? "Chargement de la chaîne" : "Aucun bloc";
    countUp(document.querySelector("#metric-interval"), String(blockTransactions));
    document.querySelector("#metric-local-chain-note").textContent = "Opérations incluses";
    document.querySelector("#metric-validity").textContent = currentChain
      ? currentChain.valid ? "Valide" : "À vérifier"
      : selectedNodeChainLoading ? "Chargement" : "Indisponible";
    document.querySelector("#metric-validity-note").textContent = currentChain
      ? `${currentChain.difficulty ?? 0} zéro${currentChain.difficulty === 1 ? "" : "s"} de difficulté`
      : selectedNodeChainError ?? "État du nœud indisponible";
    document.querySelector("#validation-title").textContent = selectedBlock
      ? `Bloc ${blockAlias(selectedBlock)}` : "Chaîne du nœud";
    document.querySelector("#validation-note").textContent = selectedBlock
      ? `${blockTransactions} transaction${blockTransactions === 1 ? "" : "s"} · nonce ${selectedBlock.nonce ?? 0} · ${currentChain?.valid ? "chaîne validée" : "chaîne à vérifier"}`
      : selectedNodeChainError ?? (selectedNodeChainLoading ? "Chargement des blocs du nœud…" : "Aucune donnée disponible.");
    return;
  }

  document.querySelector("#metric-blocks-label").textContent = "NŒUDS CONFIGURÉS";
  document.querySelector("#metric-transactions-label").textContent = "NŒUDS EN LIGNE";
  document.querySelector("#metric-interval-label").textContent = "BLOCS DU NŒUD LOCAL";
  document.querySelector("#metric-validity-label").textContent = "COHÉRENCE DU RÉSEAU";

  countUp(document.querySelector("#metric-blocks"), discoveryIssue ? "—" : String(nodes.length));
  document.querySelector("#metric-blocks-note").textContent =
    discoveryIssue
      ? "Nombre de nœuds non vérifiable"
      : `${nodeMap?.configured_peer_count ?? 0} pair${nodeMap?.configured_peer_count === 1 ? "" : "s"} configuré${nodeMap?.configured_peer_count === 1 ? "" : "s"}`;
  countUp(document.querySelector("#metric-transactions"), discoveryIssue ? "—" : String(onlineNodes.length));
  document.querySelector("#metric-transactions-note").textContent =
    discoveryIssue
      ? "Le nœud répond; état des pairs inconnu"
      : `${nodes.length} nœud${nodes.length === 1 ? "" : "s"} répertorié${nodes.length === 1 ? "" : "s"}`;
  countUp(document.querySelector("#metric-interval"), String(allBlocks.length));
  document.querySelector("#metric-local-chain-note").textContent =
    `Tête · ${hashAlias(allBlocks.at(-1)?.hash)}`;
  document.querySelector("#metric-validity").textContent = chainState.valid
    ? networkStatus
    : "Chaîne invalide";
  document.querySelector("#metric-validity-note").textContent = discoveryIssue
    ? "Pairs non vérifiés (/api/nodes)"
    : `${onlineNodes.length}/${nodes.length} API accessibles · ${transactionCount} transaction${transactionCount === 1 ? "" : "s"} locale${transactionCount === 1 ? "" : "s"}`;
  document.querySelector("#node-count").textContent =
    discoveryIssue ? "Pairs non vérifiés" : `${nodes.length} nœud${nodes.length === 1 ? "" : "s"}`;
  document.querySelector("#validation-title").textContent =
    discoveryIssue ? "Détection des pairs indisponible" : `Réseau ${networkStatus.toLowerCase()}`;
  document.querySelector("#validation-note").textContent = discoveryIssue
    || (nodes.length <= 1
      ? "Aucun pair configuré sur ce nœud."
      : synchronized
        ? "Les nœuds joignables annoncent la même chaîne valide."
        : `${onlineNodes.length} nœud${onlineNodes.length === 1 ? "" : "s"} joignable${onlineNodes.length === 1 ? "" : "s"} sur ${nodes.length}; vérifiez les pairs hors ligne ou divergents.`);
  const connection = document.querySelector("#connection-status");
  connection.classList.toggle("is-error", !chainState.valid || Boolean(nodeMap?.error) ||
    (nodeMap?.configured_peer_count > 0 && onlineNodes.length !== nodes.length));
  connection.innerHTML = `<i></i>${discoveryIssue
    ? "Pairs non vérifiés"
    : `${onlineNodes.length}/${nodes.length} nœuds en ligne`}`;
}

function renderNetworkMap(query = "") {
  const blockView = activeGraphMode === "blocks";
  const graphTitle = document.querySelector("#graph-title");
  const graphViewSwitch = document.querySelector(".view-switch");
  const sortLabel = document.querySelector(".sort-label");
  geoMap.classList.toggle("is-block-view", blockView);
  blockTopology.hidden = !blockView;
  backToNodesButton.hidden = !blockView;
  mapLocateButton.hidden = blockView;
  graphViewSwitch.hidden = blockView;
  sortLabel.textContent = blockView ? "SÉLECTIONNEZ UN BLOC" : "NŒUDS LOCAUX";

  if (blockView) {
    const node = nodeMap?.nodes.find((item) => item.id === selectedNodeId);
    const currentBlocks = displayedBlocks();
    const currentChain = displayedChainState();
    const selectedBlock = currentBlocks.find((block) => block.index === selectedBlockIndex)
      ?? currentBlocks.at(-1);
    graphTitle.textContent = `Chaîne de blocs · ${node?.name ?? "Nœud sélectionné"}`;
    geoMap.setAttribute("aria-label", `Chaîne de blocs du ${node?.name ?? "nœud sélectionné"}`);
    document.querySelector("#graph-filter-count").textContent = selectedNodeChainLoading
      ? "Chargement de la chaîne du nœud…"
      : selectedNodeChainError ?? `${currentBlocks.length} bloc${currentBlocks.length === 1 ? "" : "s"} · ${currentChain?.valid ? "chaîne valide" : "à vérifier"}`;
    document.querySelector("#node-count").textContent = node?.address ?? "Nœud sélectionné";
    document.querySelector("#map-status").textContent = selectedBlock
      ? `Bloc sélectionné · ${blockAlias(selectedBlock)} · ${shortDate(selectedBlock.timestamp)}`
      : selectedNodeChainLoading ? "Lecture des blocs du nœud…" : "Chaîne indisponible";
    document.querySelector("#graph-legend-items").innerHTML = `
      <span><i class="legend-line"></i>Liaison parent → enfant</span>
      <span><i class="dot dot-online"></i>Bloc validé</span>
      <span><i class="dot" style="background:var(--accent)"></i>Bloc sélectionné</span>`;
    document.querySelector("#scale-label").textContent = "CHAÎNE · GENESIS → TÊTE";
    geoMapPlaceholder.hidden = true;
    geoMapAttribution.hidden = true;
    geoMapMessage.hidden = true;
    setZoom(zoom);
    renderAlternateView(query);
    return;
  }

  graphTitle.textContent = "Carte des nœuds";
  geoMap.setAttribute("aria-label", "Carte géographique des nœuds locaux");
  document.querySelector("#graph-legend-items").innerHTML = `
    <span><i class="dot dot-online"></i>Nœud en ligne</span>
    <span><i class="dot dot-offline"></i>Nœud hors ligne</span>
    <span><i class="legend-line"></i>Position commune au PC</span>`;
  document.querySelector("#scale-label").textContent = activeGraphMode === "blocks"
    ? `ÉCHELLE · ${blockTopologyCanvas.style.zoom || "1"}×`
    : `ZOOM · ${zoom}`;
  geoMapMessage.hidden = false;
  const allNodes = nodeMap?.nodes ?? [];
  const normalized = query.trim().toLocaleLowerCase("fr");
  const visibleNodes = normalized
    ? allNodes.filter((node) =>
      [node.name, node.address, node.host, node.port, node.status, node.role]
        .some((value) => String(value ?? "").toLocaleLowerCase("fr").includes(normalized)))
    : allNodes;
  const localNodes = visibleNodes.filter(isLocalNode);
  const localNodeLabel = localNodes.length === 1
    ? "1 nœud local"
    : `${localNodes.length} nœuds locaux`;
  const discoveryIssue = nodeMapIssueText();
  const onlineNodes = allNodes.filter((node) => node.status === "online").length;
  document.querySelector("#graph-filter-count").textContent = discoveryIssue
    ? "Pairs non vérifiés · le nœud local répond"
    : `${onlineNodes}/${allNodes.length} nœuds en ligne`;
  document.querySelector("#map-status").textContent = geoMapState
    ? `${localNodeLabel} · position du navigateur`
    : discoveryIssue || `${allNodes.length} nœud${allNodes.length === 1 ? "" : "s"} détecté${allNodes.length === 1 ? "" : "s"} · localisation requise`;
  geoMapPlaceholder.hidden = Boolean(geoMapState);
  geoMapAttribution.hidden = !geoMapState;
  geoMapMessage.textContent = geoMapState
    ? `${localNodeLabel} · même position physique`
    : "Cliquez sur « Ma position » pour autoriser la localisation et afficher la carte.";
  renderGeographicMap();
  renderGeographicMarkers(visibleNodes);
  setZoom(zoom);
  renderAlternateView(query);
}

function renderBlockTopology() {
  if (selectedNodeChainLoading || selectedNodeChainError || !displayedChainState()) {
    blockTopologyNodes.innerHTML = `<p class="block-topology-message">${escapeHtml(
      selectedNodeChainError ?? (selectedNodeChainLoading ? "Chargement des blocs du nœud…" : "Sélectionnez un nœud en ligne pour charger sa chaîne.")
    )}</p>`;
    blockTopologyLinks.replaceChildren();
    return;
  }

  const chainBlocks = displayedBlocks();
  if (!chainBlocks.length) {
    blockTopologyNodes.innerHTML = '<p class="block-topology-message">Cette chaîne ne contient aucun bloc.</p>';
    blockTopologyLinks.replaceChildren();
    return;
  }

  if (!chainBlocks.some((block) => block.index === selectedBlockIndex)) {
    selectedBlockIndex = chainBlocks.at(-1).index;
  }
  const cardWidth = 168;
  const cardHeight = window.matchMedia("(max-width: 760px)").matches ? 100 : 112;
  const ringGap = 28;
  const maxLayerCounts = [1, 6];
  while (maxLayerCounts.at(-1) < chainBlocks.length) {
    maxLayerCounts.push(maxLayerCounts.at(-1) * 2);
  }
  const layers = [];
  let nextBlock = 0;
  let depth = 0;
  while (nextBlock < chainBlocks.length) {
    const capacity = depth === 0 ? 1 : depth === 1 ? 6 : maxLayerCounts[depth];
    const count = Math.min(capacity, chainBlocks.length - nextBlock);
    layers.push({ depth, start: nextBlock, count, capacity });
    nextBlock += count;
    depth += 1;
  }
  const layerRadii = layers.map((layer) => layer.depth === 0
    ? 0
    : Math.max(layer.depth * 245, layer.capacity * (cardWidth + ringGap) / (2 * Math.PI)));
  const outerRadius = layerRadii.at(-1) ?? 0;
  const margin = cardWidth / 2 + 72;
  const canvasWidth = Math.max(blockTopology.clientWidth, Math.ceil((outerRadius + margin) * 2));
  const canvasHeight = Math.max(blockTopology.clientHeight, Math.ceil((outerRadius + margin) * 2));
  const center = { x: canvasWidth / 2, y: canvasHeight / 2 };
  blockTopologyCanvas.style.width = `${canvasWidth}px`;
  blockTopologyCanvas.style.height = `${canvasHeight}px`;
  blockTopologyNodes.innerHTML = chainBlocks.map((block, position) => {
    const transactions = transactionsForBlock(block);
    const previous = block.index === 0
      ? "GEN-ROOT"
      : hashAlias(block.previous_hash);
    const selected = block.index === selectedBlockIndex;
    const layer = layers.find((item) => position >= item.start && position < item.start + item.count);
    const ordinal = position - layer.start;
    let angle = -Math.PI / 2;
    if (layer.depth === 1) angle += ordinal * (2 * Math.PI / 6);
    if (layer.depth > 1) {
      const parentOrdinal = Math.floor(ordinal / 2);
      const parentAngle = layers[layer.depth - 1].angles[parentOrdinal];
      angle = parentAngle + (ordinal % 2 === 0 ? -1 : 1) * Math.PI / layer.capacity;
    }
    layer.angles ??= [];
    layer.angles[ordinal] = angle;
    const radius = layerRadii[layer.depth];
    const x = center.x + Math.cos(angle) * radius - cardWidth / 2;
    const y = center.y + Math.sin(angle) * radius - cardHeight / 2;
    return `<button class="block-node${selected ? " is-current" : ""}" style="left:${x}px;top:${y}px" type="button" data-block-position="${position}" data-block-index="${escapeHtml(block.index)}" aria-pressed="${selected}">
      <span class="block-node-topline"><span>${block.index === 0 ? "BLOC 0 · GENESIS" : `BLOC ${escapeHtml(block.index)}${selected ? " · ACTIF" : ""}`}</span><i></i></span>
      <strong title="${escapeHtml(block.hash ?? "")}">${escapeHtml(hashAlias(block.hash))}</strong>
      <span class="block-node-meta"><span>${escapeHtml(previous)}</span><span>${transactions.length} tx</span></span>
    </button>`;
  }).join("");

  blockTopologyLinks.setAttribute("viewBox", `0 0 ${canvasWidth} ${canvasHeight}`);
  blockTopologyLinks.setAttribute("width", String(canvasWidth));
  blockTopologyLinks.setAttribute("height", String(canvasHeight));
  blockTopologyLinks.replaceChildren();
  const svgNs = "http://www.w3.org/2000/svg";
  const marker = document.createElementNS(svgNs, "marker");
  marker.setAttribute("id", "block-link-arrow");
  marker.setAttribute("viewBox", "0 0 10 10");
  marker.setAttribute("refX", "8");
  marker.setAttribute("refY", "5");
  marker.setAttribute("markerWidth", "5");
  marker.setAttribute("markerHeight", "5");
  marker.setAttribute("orient", "auto-start-reverse");
  const arrow = document.createElementNS(svgNs, "path");
  arrow.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
  arrow.setAttribute("fill", "currentColor");
  marker.append(arrow);
  const defs = document.createElementNS(svgNs, "defs");
  defs.append(marker);
  blockTopologyLinks.append(defs);
  const buttons = [...blockTopologyNodes.querySelectorAll("[data-block-index]")];
  for (let index = 1; index < buttons.length; index += 1) {
    const blockPosition = Number(buttons[index].dataset.blockPosition);
    const layer = layers.find((item) => blockPosition >= item.start && blockPosition < item.start + item.count);
    const parentPosition = layer.depth === 1
      ? 0
      : layer.start - layers[layer.depth - 1].count + Math.floor((blockPosition - layer.start) / 2);
    const parent = buttons[parentPosition];
    if (!parent) continue;
    const x1 = Number.parseFloat(parent.style.left) + cardWidth / 2;
    const y1 = Number.parseFloat(parent.style.top) + cardHeight / 2;
    const x2 = Number.parseFloat(buttons[index].style.left) + cardWidth / 2;
    const y2 = Number.parseFloat(buttons[index].style.top) + cardHeight / 2;
    const dx = x2 - x1;
    const dy = y2 - y1;
    const edgeScale = Math.max(Math.abs(dx) / (cardWidth / 2), Math.abs(dy) / (cardHeight / 2));
    const startX = x1 + dx / edgeScale;
    const startY = y1 + dy / edgeScale;
    const endX = x2 - dx / edgeScale;
    const endY = y2 - dy / edgeScale;
    const path = document.createElementNS(svgNs, "path");
    path.setAttribute("d", `M ${startX} ${startY} L ${endX} ${endY}`);
    path.classList.toggle("is-selected-link", Number(buttons[index].dataset.blockIndex) === selectedBlockIndex);
    path.setAttribute("marker-end", "url(#block-link-arrow)");
    blockTopologyLinks.append(path);
  }
}

function isLocalNode(node) {
  const host = String(node.host ?? "").toLocaleLowerCase("en").replace(/^\[|\]$/g, "");
  const currentHost = window.location.hostname.toLocaleLowerCase("en");
  return node.role === "local" ||
    ["localhost", "127.0.0.1", "::1"].includes(host) ||
    (currentHost && host === currentHost);
}

function projectMapPosition(latitude, longitude, zoomLevel) {
  const safeLatitude = Math.max(-85.05112878, Math.min(85.05112878, latitude));
  const scale = tileSize * 2 ** zoomLevel;
  const latitudeRadians = safeLatitude * Math.PI / 180;
  return {
    x: (longitude + 180) / 360 * scale,
    y: (1 - Math.log(Math.tan(latitudeRadians) + 1 / Math.cos(latitudeRadians)) / Math.PI) / 2 * scale
  };
}

function renderGeographicMap() {
  if (activeGraphMode === "blocks") return;
  if (!geoMapState) return;
  const bounds = geoMap.getBoundingClientRect();
  if (!bounds.width || !bounds.height) return;

  const worldTiles = 2 ** zoom;
  const firstTileX = Math.floor((geoMapState.centerX - bounds.width / 2) / tileSize);
  const lastTileX = Math.floor((geoMapState.centerX + bounds.width / 2) / tileSize);
  const firstTileY = Math.max(0, Math.floor((geoMapState.centerY - bounds.height / 2) / tileSize));
  const lastTileY = Math.min(worldTiles - 1, Math.floor((geoMapState.centerY + bounds.height / 2) / tileSize));
  const existingTiles = new Map(
    [...geoMapTiles.children].map((tile) => [tile.dataset.tileKey, tile])
  );
  const offsetX = geoMapState.centerX - bounds.width / 2;
  const offsetY = geoMapState.centerY - bounds.height / 2;

  for (let tileY = firstTileY; tileY <= lastTileY; tileY += 1) {
    for (let tileX = firstTileX; tileX <= lastTileX; tileX += 1) {
      const wrappedX = (tileX % worldTiles + worldTiles) % worldTiles;
      const key = `${zoom}/${wrappedX}/${tileY}`;
      let tile = existingTiles.get(key);
      if (!tile) {
        tile = document.createElement("img");
        tile.className = "geo-map-tile";
        tile.dataset.tileKey = key;
        tile.alt = "";
        tile.draggable = false;
        tile.referrerPolicy = "strict-origin-when-cross-origin";
        tile.addEventListener("error", () => {
         geoMapMessage.textContent = "Le fournisseur de cartes a refusé les tuiles ou la connexion est indisponible. Réessayez plus tard.";
        }, { once: true });
        tile.src = `${tileServer}/${key}.png`;
        geoMapTiles.append(tile);
      }
      tile.style.left = `${tileX * tileSize - offsetX}px`;
      tile.style.top = `${tileY * tileSize - offsetY}px`;
      existingTiles.delete(key);
    }
  }

  for (const tile of existingTiles.values()) tile.remove();
  renderGeographicMarkers(
    (nodeMap?.nodes ?? []).filter((node) =>
      !searchInput.value.trim() ||
      [node.name, node.address, node.host, node.port, node.status, node.role]
        .some((value) => String(value ?? "").toLocaleLowerCase("fr")
          .includes(searchInput.value.trim().toLocaleLowerCase("fr"))))
  );
}

function renderGeographicMarkers(visibleNodes) {
  geoMapMarkers.replaceChildren();
  geoMapLeaders.replaceChildren();
  const localNodes = visibleNodes.filter(isLocalNode);
  const remoteNodes = visibleNodes.filter((node) => !isLocalNode(node));
  geoMapUnlocated.replaceChildren();
  geoMapUnlocated.hidden = !remoteNodes.length || !geoMapState;

  if (remoteNodes.length && geoMapState) {
    const heading = document.createElement("strong");
    heading.textContent = "Position géographique inconnue";
    geoMapUnlocated.append(heading);
    for (const node of remoteNodes) {
      const item = document.createElement("button");
      item.type = "button";
      item.dataset.nodeId = node.id;
      item.textContent = `${node.name} · ${node.address ?? "Adresse masquée"}`;
      geoMapUnlocated.append(item);
    }
  }
  if (!geoMapState) return;

  const bounds = geoMap.getBoundingClientRect();
  if (!bounds.width || !bounds.height) return;
  const userPosition = projectMapPosition(geoMapState.latitude, geoMapState.longitude, zoom);
  const toScreen = (point) => ({
    x: bounds.width / 2 + point.x - geoMapState.centerX,
    y: bounds.height / 2 + point.y - geoMapState.centerY
  });
  const userScreen = toScreen(userPosition);
  const marker = document.createElement("div");
  marker.className = "geo-user-marker";
  marker.setAttribute("aria-label", "Position accordée par le navigateur");
  marker.title = "Position de cet appareil";
  marker.style.left = `${userScreen.x}px`;
  marker.style.top = `${userScreen.y}px`;
  geoMapMarkers.append(marker);

  geoMapLeaders.setAttribute("viewBox", `0 0 ${bounds.width} ${bounds.height}`);
  geoMapLeaders.setAttribute("width", String(bounds.width));
  geoMapLeaders.setAttribute("height", String(bounds.height));
  localNodes.forEach((node, index) => {
    const angle = -Math.PI / 2 + index * 2 * Math.PI / Math.max(localNodes.length, 1);
    const position = {
      x: userScreen.x + Math.cos(angle) * 48,
      y: userScreen.y + Math.sin(angle) * 48
    };
    const leader = document.createElementNS("http://www.w3.org/2000/svg", "line");
    leader.setAttribute("x1", String(userScreen.x));
    leader.setAttribute("y1", String(userScreen.y));
    leader.setAttribute("x2", String(position.x));
    leader.setAttribute("y2", String(position.y));
    geoMapLeaders.append(leader);

    const nodeMarker = document.createElement("button");
    const isOnline = node.status === "online";
    nodeMarker.type = "button";
    nodeMarker.className = `geo-node-marker ${isOnline ? "is-online" : "is-offline"}${node.id === selectedNodeId ? " is-current" : ""}`;
    nodeMarker.dataset.nodeId = node.id;
    nodeMarker.setAttribute("aria-pressed", String(node.id === selectedNodeId));
    nodeMarker.setAttribute("aria-label", `${node.name}, ${node.address ?? "adresse masquée"}, ${isOnline ? "en ligne" : "hors ligne"}`);
    nodeMarker.title = `${node.name} · ${node.status === "online" ? "En ligne" : "Hors ligne"}`;
    nodeMarker.style.left = `${position.x}px`;
    nodeMarker.style.top = `${position.y}px`;
    nodeMarker.innerHTML = `<i></i><span>${escapeHtml(node.port)}</span>`;
    geoMapMarkers.append(nodeMarker);
  });
}

function scheduleMapRender() {
  if (mapRenderFrame) return;
  mapRenderFrame = requestAnimationFrame(() => {
    mapRenderFrame = 0;
    renderGeographicMap();
  });
}

function renderTransactions(query = "") {
  const selectedChainState = displayedChainState();
  const operations = displayedBlocks().flatMap((block) => {
    const data = block.data ?? {};
    if (data.type === "genesis") {
      return [{
        block,
        data,
        operation: "genesis",
        description: transactionOperationDescriptions.genesis
      }];
    }

    const transactions = transactionsForBlock(block);
    const items = transactions.length ? transactions : [data];
    return items.map((transaction) => {
      const operation = transactions.length
        ? transaction.operation ?? "transfer"
        : data.type === "node_created" ? "node_created" : "other";
      const description = operation === "node_created"
        ? transaction.description ?? transactionOperationDescriptions.node_created
        : operation === "other"
          ? transaction.description ?? transaction.message ?? transaction.note ?? transactionOperationDescriptions.other
          : transactionOperationDescriptions[operation] ?? transactionOperationDescriptions.other;
      return { block, data: transaction, operation, description };
    });
  });
  const normalized = query.trim().toLocaleLowerCase("fr");
  const visible = operations.filter(({ block: itemBlock, data, operation, description }) =>
    (transactionTypeFilter === "all" || operation === transactionTypeFilter) &&
    [blockAlias(itemBlock), itemBlock.hash, description, data.node_id, data.name, data.port, data.sender, data.receiver, data.amount, data.currency,
      transactionOperationLabels[operation]]
      .some((value) => String(value ?? "").toLocaleLowerCase("fr").includes(normalized))
  );
  rows.innerHTML = visible.length
    ? visible.map(({ block: itemBlock, data, operation, description }) => {
      const ordinal = String(itemBlock.index).padStart(4, "0");
      const amount = data.amount !== undefined
        ? `${data.amount} ${data.currency ?? ""}`.trim()
        : data.reserve !== undefined
          ? `Réserve : ${data.reserve}`
          : "—";
      const status = operation === "genesis" ? "Initialisé" : selectedChainState?.valid ? "Validée" : "À vérifier";
      const statusIcon = selectedChainState?.valid ? "indicateurDetat.svg" : "indicateur.svg";
      const operationTimestamp = operation === "node_created"
        ? data.created_at
        : itemBlock.timestamp;
      return `
        <tr>
          <td>${escapeHtml(blockAlias(itemBlock))}</td>
          <td>${escapeHtml(shortDate(operationTimestamp))}</td>
          <td>${escapeHtml(transactionOperationLabels[operation] ?? transactionOperationLabels.other)}</td>
          <td class="operation-description">${escapeHtml(description)}</td>
          <td>${data.sender ? formatValue(`EXP-${ordinal}`, data.sender) : "—"}</td>
          <td>${data.receiver ? formatValue(`DEST-${ordinal}`, data.receiver) : "—"}</td>
          <td>${formatValue(`MONTANT-${ordinal}`, amount)}</td>
          <td><span class="transaction-status"><img src="./assets/${statusIcon}" alt="" />${status}</span></td>
        </tr>`;
    }).join("")
    : `<tr><td class="empty-transactions" colspan="8">${selectedNodeChainLoading ? "Chargement de la chaîne du nœud…" : selectedNodeChainError ? escapeHtml(selectedNodeChainError) : normalized ? "Aucune opération ne correspond à la recherche." : "Aucune opération de ce type dans la chaîne."}</td></tr>`;

  const count = operations.length;
  document.querySelector("#block-transaction-count").textContent =
    `${count} opération${count === 1 ? "" : "s"}`;
  document.querySelector("#transaction-count").textContent =
    selectedChainState
      ? `${visible.length} affichée${visible.length === 1 ? "" : "s"} · ${count} dans la chaîne de ${nodeMap?.nodes.find((node) => node.id === selectedNodeId)?.name ?? "ce nœud"}`
      : selectedNodeChainLoading ? "Chargement de la chaîne du nœud sélectionné…" : "Chaîne du nœud indisponible";
  document.querySelector("#transaction-source").textContent = activeGraphMode === "blocks"
    ? `DONNÉES DE ${nodeMap?.nodes.find((node) => node.id === selectedNodeId)?.name ?? "LA CHAÎNE SÉLECTIONNÉE"}`
    : "DONNÉES DU REGISTRE LOCAL";
}

function renderInspector() {
  if (activeGraphMode === "blocks") {
    renderSelectedBlockInspector();
    return;
  }
  document.querySelector("#inspector-title").textContent = "Inspecteur de nœud";
  document.querySelector("#inspector-eyebrow").textContent = "NŒUD SÉLECTIONNÉ";
  document.querySelector("#inspector-summary").textContent = "Sélectionnez un nœud pour consulter son état et ses connexions.";
  document.querySelector('[data-panel="details"]').textContent = "Détails";
  document.querySelector('[data-panel="links"]').textContent = "Connexions";
  document.querySelector('[data-panel="raw"]').textContent = "Réponse JSON";
  const node = nodeMap?.nodes.find((item) => item.id === selectedNodeId);
  if (!node) {
    document.querySelector("#inspector-alias").textContent = "Aucun nœud";
    document.querySelector(".validated-pill").hidden = true;
    document.querySelector(".selected-block > p").textContent =
      "Aucun nœud ne correspond à la sélection.";
    inspectorContent.textContent = "Aucune donnée de nœud à afficher.";
    return;
  }
  const isOnline = node.status === "online";
  const statusLabel = isOnline ? (node.valid ? "En ligne · valide" : "En ligne · invalide") : "Hors ligne";
  const pill = document.querySelector(".validated-pill");
  document.querySelector("#inspector-alias").textContent = node.name;
  pill.hidden = false;
  pill.classList.toggle("is-offline", !isOnline);
  pill.classList.toggle("is-invalid", isOnline && !node.valid);
  pill.lastChild.textContent = statusLabel;
  document.querySelector(".selected-block > p").textContent =
    node.role === "local"
      ? "Nœud auquel cette interface est connectée."
      : "Pair déclaré dans la configuration P2P de ce nœud.";

  if (activePanel === "raw") {
    inspectorContent.innerHTML = `<pre class="raw-data">${escapeHtml(JSON.stringify(node, null, 2))}</pre>`;
    return;
  }

  const nodeLinks = (nodeMap?.links ?? []).filter(
    (link) => link.source === node.id || link.target === node.id
  );
  const linkDetails = nodeLinks.length
    ? nodeLinks.map((link) => {
      const peerId = link.source === node.id ? link.target : link.source;
      const peer = nodeMap.nodes.find((item) => item.id === peerId);
      return `<div class="node-connection"><i class="${link.status === "online" ? "is-online" : "is-offline"}"></i><span>${escapeHtml(peer?.name ?? peerId)}</span><strong>${link.status === "online" ? "En ligne" : "Hors ligne"}</strong></div>`;
    }).join("")
    : `<p class="empty-node-links">${node.role === "local" ? "Aucune connexion P2P configurée." : "Aucun lien direct fourni pour ce pair."}</p>`;

  if (activePanel === "links") {
    inspectorContent.innerHTML = `
      <span class="eyebrow">CONNEXIONS P2P</span>
      ${detailRow("Rôle", node.role === "local" ? "Nœud local" : "Pair")}
      ${detailRow("Pairs déclarés", String(nodeLinks.length))}
      <div class="node-connections">${linkDetails}</div>`;
    return;
  }

  inspectorContent.innerHTML = `
    ${detailRow("Adresse", node.address ?? "Supervision réservée aux administrateurs")}
    ${detailRow("Créé le", node.created_at ? shortDate(node.created_at) : "Non enregistré")}
    ${detailRow("État de l’API", statusLabel)}
    ${detailRow("Blocs", String(node.block_count))}
    ${detailRow("Difficulté", String(node.difficulty ?? "—"))}
    ${detailRow("Mempool", String(node.pending_count))}
    ${detailRow("Hash de tête", hashAlias(node.tip_hash), node.tip_hash ?? "—", Boolean(node.tip_hash), "detail-row-hash")}`;
}

function renderSelectedBlockInspector() {
  const selectedChain = displayedChainState();
  const chainBlocks = displayedBlocks();
  const block = chainBlocks.find((item) => item.index === selectedBlockIndex);
  const node = nodeMap?.nodes.find((item) => item.id === selectedNodeId);
  const title = document.querySelector("#inspector-title");
  const eyebrow = document.querySelector("#inspector-eyebrow");
  const summary = document.querySelector("#inspector-summary");
  const pill = document.querySelector(".validated-pill");
  title.textContent = "Inspecteur de bloc";
  eyebrow.textContent = "BLOC SÉLECTIONNÉ";
  document.querySelector('[data-panel="details"]').textContent = "Détails";
  document.querySelector('[data-panel="links"]').textContent = "Liaisons";
  document.querySelector('[data-panel="raw"]').textContent = "Données brutes";

  if (!block) {
    document.querySelector("#inspector-alias").textContent = node?.name ?? "Chaîne du nœud";
    pill.hidden = true;
    summary.textContent = selectedNodeChainLoading
      ? "Chargement des blocs de ce nœud."
      : selectedNodeChainError ?? "Aucun bloc à afficher.";
    inspectorContent.textContent = summary.textContent;
    return;
  }

  const blockHash = block.hash ?? "";
  const parent = chainBlocks.find((item) => item.hash === block.previous_hash);
  const child = chainBlocks.find((item) => item.previous_hash === block.hash);
  const transactions = transactionsForBlock(block);
  const blockSize = new TextEncoder().encode(JSON.stringify(block.data ?? {})).length;
  const statusLabel = selectedChain?.valid ? "Validé" : "À vérifier";
  document.querySelector("#inspector-alias").textContent = blockAlias(block);
  pill.hidden = false;
  pill.classList.toggle("is-offline", false);
  pill.classList.toggle("is-invalid", !selectedChain?.valid);
  pill.lastChild.textContent = statusLabel;
  summary.textContent = `Bloc de ${node?.name ?? "ce nœud"}. Son empreinte relie cette donnée à la chaîne.`;
  document.querySelector("#validation-title").textContent = `Validation ${statusLabel.toLowerCase()}`;
  document.querySelector("#validation-note").textContent = `${transactions.length} transaction${transactions.length === 1 ? "" : "s"} · nonce ${block.nonce ?? 0} · ${parent ? `parent ${blockAlias(parent)}` : "racine du registre"}`;

  if (activePanel === "raw") {
    inspectorContent.innerHTML = `<pre class="raw-data">${escapeHtml(JSON.stringify(block, null, 2))}</pre>`;
    return;
  }

  if (activePanel === "links") {
    const relationCard = (relation, label, exists, emptyText) => exists
      ? `<button class="continuity-card block-relation" type="button" data-block-index="${escapeHtml(relation.index)}"><span>${label}<strong>↗</strong></span><strong>${escapeHtml(blockAlias(relation))}</strong><small>Empreinte masquée · ${escapeHtml(hashAlias(relation.hash))}</small></button>`
      : `<div class="continuity-card"><span>${label}</span><strong>—</strong><small>${emptyText}</small></div>`;
    inspectorContent.innerHTML = `
      <span class="eyebrow">CONTINUITÉ DE LA CHAÎNE</span>
      <div class="continuity-cards">
        ${relationCard(parent, "Parent", Boolean(parent), "Bloc racine")}
        ${relationCard(child, "Enfant", Boolean(child), "Bloc le plus récent")}
      </div>
      <p class="consistency">${selectedChain?.valid ? "Liaisons cohérentes dans la chaîne." : "Les liaisons sont à vérifier."}</p>`;
    return;
  }

  inspectorContent.innerHTML = `
    ${detailRow("Hash du bloc · alias", hashAlias(blockHash), blockHash, Boolean(blockHash), "detail-row-hash")}
    ${detailRow("Hash précédent · alias", block.previous_hash ? hashAlias(block.previous_hash) : "GEN-ROOT", block.previous_hash ?? "GEN-ROOT", true, "detail-row-hash")}
    ${detailRow("Identifiant · alias", blockAlias(block))}
    ${detailRow("Horodatage · alias", shortDate(block.timestamp))}
    ${detailRow("Nombre de transactions", String(transactions.length))}
    ${detailRow("Taille des données", `${blockSize} octets`)}
    ${detailRow("Nonce", String(block.nonce ?? 0))}
    ${detailRow("Nœud", node?.name ?? selectedNodeId ?? "—")}`;
}

function renderAlternateView(query = "") {
  const alternate = document.querySelector("#alternate-view");
  const normalized = query.trim().toLocaleLowerCase("fr");
  const nodes = (nodeMap?.nodes ?? []).filter((node) =>
    !normalized ||
    [node.name, node.address, node.host, node.port, node.status, node.role]
      .some((value) => String(value ?? "").toLocaleLowerCase("fr").includes(normalized))
  );
  if (activeView === "map") {
    alternate.hidden = true;
    graphStage.hidden = false;
    graphViewport.hidden = false;
    scheduleMapRender();
    return;
  }

  graphStage.hidden = true;
  graphViewport.hidden = true;
  alternate.hidden = false;
  const items = nodes.map((node) => {
    const isSelected = node.id === selectedNodeId;
    return `<button type="button" class="${isSelected ? "is-current" : ""}" data-node-id="${escapeHtml(node.id)}" aria-pressed="${isSelected}"><span>${escapeHtml(node.name)} · ${escapeHtml(node.address ?? "Adresse masquée")}</span><span>${node.status === "online" ? "En ligne" : "Hors ligne"} · ${node.block_count} blocs</span></button>`;
  }).join("");
  const warning = nodeMapIssueText();
  alternate.innerHTML = `${warning ? `<p class="network-discovery-note">${escapeHtml(warning)}</p>` : ""}${items
    ? `<div class="list-view">${items}</div>`
    : `<p class="empty-node-links">${escapeHtml(warning || "Aucun nœud ne correspond à la recherche.")}</p>`}`;
}

function render() {
  if (!chainState) return;
  const nodes = nodeMap?.nodes ?? [];
  if (!nodes.some((node) => node.id === selectedNodeId)) {
    selectedNodeId = nodeMap?.local_id ?? nodes[0]?.id ?? null;
  }
  renderMetrics();
  renderConnectionQuality();
  renderNetworkMap(searchInput.value);
  renderTransactions(searchInput.value);
  renderInspector();
  renderMempool();
}

function renderMempool() {
  const pendingCount = chainState.pending_count ?? chainState.mempool?.length ?? 0;
  const nextBlockDifficulty = difficultyForTransactionCount(blocks().length, pendingCount);
  const mineButton = document.querySelector("#mine-mempool");
  mineButton.hidden = activeGraphMode === "blocks" && selectedNodeId !== nodeMap?.local_id;
  mineButton.textContent = `Miner la mempool (${pendingCount})`;
  mineButton.disabled = pendingCount === 0;
  document.querySelector("#mempool-status").textContent =
    pendingCount
      ? `${pendingCount} en attente · difficulté ${nextBlockDifficulty} (${ "0".repeat(nextBlockDifficulty) } en tête)`
      : `${pendingCount} en attente · difficulté de base ${chainState.difficulty}`;
}

function selectNode(id) {
  if (!nodeMap?.nodes.some((node) => node.id === id)) return;
  selectedNodeId = id;
  activeGraphMode = "blocks";
  activeView = "map";
  activePanel = "details";
  selectedNodeChainError = null;
  if (id === nodeMap.local_id) {
    selectedNodeChain = chainState;
    selectedNodeChainId = id;
    selectedNodeChainLoading = false;
    selectedBlockIndex = chainState?.chain?.at(-1)?.index ?? null;
    renderWithMorph();
    return;
  }
  selectedNodeChain = null;
  selectedNodeChainId = null;
  selectedNodeChainLoading = true;
  renderWithMorph();
  loadSelectedNodeChain(id);
}

async function loadSelectedNodeChain(id) {
  try {
    const response = await fetch(`/api/node-state?node_id=${encodeURIComponent(id)}`, { cache: "no-store" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error ?? `Erreur HTTP ${response.status}`);
    if (!Array.isArray(payload.chain) || payload.chain.length === 0) {
      throw new Error("Le nœud n’a pas renvoyé de chaîne de blocs valide.");
    }
    if (selectedNodeId !== id) return;
    selectedNodeChain = payload;
    selectedNodeChainId = id;
    selectedBlockIndex = payload.chain.at(-1)?.index ?? null;
    selectedNodeChainError = null;
  } catch (error) {
    if (selectedNodeId !== id) return;
    selectedNodeChainError = error instanceof Error ? error.message : "Impossible de charger la chaîne de ce nœud.";
  } finally {
    if (selectedNodeId === id) {
      selectedNodeChainLoading = false;
      renderWithMorph();
    }
  }
}

function selectBlock(index) {
  const blockIndex = Number(index);
  if (!displayedBlocks().some((block) => block.index === blockIndex)) return;
  selectedBlockIndex = blockIndex;
  renderWithMorph();
}

geoMapMarkers.addEventListener("click", (event) => {
  const node = event.target.closest("[data-node-id]");
  if (node) selectNode(node.dataset.nodeId);
});

geoMapUnlocated.addEventListener("click", (event) => {
  const node = event.target.closest("[data-node-id]");
  if (node) selectNode(node.dataset.nodeId);
});

blockTopologyNodes.addEventListener("click", (event) => {
  const block = event.target.closest("[data-block-index]");
  if (block) selectBlock(block.dataset.blockIndex);
});

inspectorContent.addEventListener("click", (event) => {
  const block = event.target.closest("[data-block-index]");
  if (block) selectBlock(block.dataset.blockIndex);
});

backToNodesButton.addEventListener("click", () => {
  activeGraphMode = "nodes";
  activePanel = "details";
  renderWithMorph();
});

function renderWithMorph() {
  withMorphTransition(render);
}

function withMorphTransition(update) {
  if (!document.startViewTransition || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    update();
    return;
  }
  document.startViewTransition(update);
}

function setBlockScale(nextScale, anchorX, anchorY) {
  const previousScale = blockScale;
  const next = Math.max(0.45, Math.min(2.4, nextScale));
  const viewport = blockTopology;
  const x = anchorX ?? viewport.clientWidth / 2;
  const y = anchorY ?? viewport.clientHeight / 2;
  const logicalX = (viewport.scrollLeft + x) / previousScale;
  const logicalY = (viewport.scrollTop + y) / previousScale;
  blockScale = next;
  blockTopologyCanvas.style.zoom = String(next);
  viewport.scrollLeft = logicalX * next - x;
  viewport.scrollTop = logicalY * next - y;
  document.querySelector("#scale-label").textContent = `ÉCHELLE · ${Math.round(next * 100)}%`;
}

function setZoom(nextZoom) {
  const isStandaloneGraph = document.documentElement.dataset.graphView === "true";
  const next = Math.max(3, Math.min(19, Math.round(nextZoom)));
  if (activeGraphMode !== "blocks" && geoMapState && next !== zoom) {
    const zoomFactor = 2 ** (next - zoom);
    geoMapState.centerX *= zoomFactor;
    geoMapState.centerY *= zoomFactor;
  }
  zoom = next;
  graphStage.style.width = "100%";
  graphStage.style.height = "100%";
  graphStage.style.transform = "none";
  graphStageFrame.style.width = "100%";
  graphStageFrame.style.height = "100%";
  graphViewport.style.height = isStandaloneGraph
    ? `${Math.max(240, window.innerHeight - document.querySelector(".graph-toolbar").offsetHeight)}px`
    : `${Math.max(320, Math.min(window.innerWidth <= 760 ? 420 : 560, Math.floor(window.innerHeight * 0.56)))}px`;
  graphViewport.style.overflow = "hidden";
  graphViewport.scrollLeft = 0;
  graphViewport.scrollTop = 0;
  if (activeGraphMode === "blocks") {
    blockTopologyCanvas.style.zoom = String(blockScale);
    renderBlockTopology();
  } else {
    blockTopologyCanvas.style.zoom = "";
  }
  document.querySelector("#scale-label").textContent = activeGraphMode === "blocks"
    ? `ÉCHELLE · ${Math.round(blockScale * 100)}%`
    : `ZOOM · ${zoom}`;
  scheduleMapRender();
}

function setView(view) {
  withMorphTransition(() => {
    activeGraphMode = "nodes";
    activeView = view;
    document.querySelectorAll(".view-tab").forEach((tab) => {
      const active = tab.dataset.view === view;
      tab.classList.toggle("is-selected", active);
      tab.setAttribute("aria-selected", String(active));
    });
    renderAlternateView(searchInput.value);
    scheduleMapRender();
  });
}

function localOnlyNodeMap(state, error) {
  const localId = "local";
  return {
    local_id: localId,
    p2p_enabled: false,
    configured_peer_count: null,
    nodes: [{
      id: localId,
      name: "Nœud local",
      role: "local",
      status: "online",
      valid: state?.valid === true,
      block_count: Array.isArray(state?.chain) ? state.chain.length : 0,
      tip_hash: state?.chain?.at(-1)?.hash ?? null,
      pending_count: state?.pending_count ?? 0,
      difficulty: state?.difficulty ?? null
    }],
    links: [],
    error
  };
}

async function loadState({ render: shouldRender = true } = {}) {
  const stateRequestStartedAt = performance.now();
  const response = await fetch("/api/state", { cache: "no-store" });
  if (!response.ok) throw new Error(`Le nœud a répondu avec le statut ${response.status}.`);
  const nextState = await response.json();
  const localLatency = performance.now() - stateRequestStartedAt;
  if (!Array.isArray(nextState.chain) || nextState.chain.length === 0) {
    throw new Error("Le nœud a retourné une chaîne vide ou invalide.");
  }
  chainState = nextState;
  try {
    const nodesResponse = await fetch("/api/nodes", { cache: "no-store" });
    if (!nodesResponse.ok) {
      throw new Error(`Le nœud a répondu avec le statut ${nodesResponse.status} à /api/nodes.`);
    }
    const nextNodeMap = await nodesResponse.json();
    if (!Array.isArray(nextNodeMap.nodes) || !Array.isArray(nextNodeMap.links)) {
      throw new Error("Le nœud a retourné une carte réseau invalide.");
    }
    nodeMap = nextNodeMap;
  } catch (error) {
    const restricted = error instanceof Error && /HTTP (401|403)\b/.test(error.message);
    nodeMap = localOnlyNodeMap(
      nextState,
      restricted
        ? "La supervision détaillée est réservée aux administrateurs."
        : "La supervision des nœuds est indisponible."
    );
    selectedNodeChain = null;
    selectedNodeChainId = null;
    selectedNodeChainLoading = false;
    selectedNodeChainError = null;
  }
  const localNode = nodeMap.nodes.find((node) => node.id === nodeMap.local_id);
  if (localNode && localNode.status === "online") localNode.latency_ms = localLatency;
  recordConnectionQuality(nodeMap.nodes);
  if (shouldRender) render();
}

function refreshDashboardAfterAuthChange() {
  loadState({ render: false })
    .then(() => renderWithMorph())
    .catch(() => {
      const connection = document.querySelector("#connection-status");
      connection.classList.add("is-error");
      connection.innerHTML = "<i></i>Nœud indisponible";
    });
}

document.querySelectorAll(".view-tab").forEach((tab) => {
  tab.addEventListener("click", () => setView(tab.dataset.view));
});

document.querySelectorAll(".inspector-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    activePanel = tab.dataset.panel;
    document.querySelectorAll(".inspector-tab").forEach((item) => {
      const active = item === tab;
      item.classList.toggle("is-active", active);
      item.setAttribute("aria-selected", String(active));
    });
    renderInspector();
  });
});

document.querySelector("#alternate-view").addEventListener("click", (event) => {
  const item = event.target.closest("[data-node-id]");
  if (item) selectNode(item.dataset.nodeId);
});

searchInput.addEventListener("input", () => {
  const query = searchInput.value.trim().toLocaleLowerCase("fr");
  renderNetworkMap(query);
  renderTransactions(query);
});

document.querySelector("#visibility-toggle").addEventListener("click", () => {
  dataVisible = !dataVisible;
  const button = document.querySelector("#visibility-toggle");
  button.setAttribute("aria-pressed", String(dataVisible));
  button.querySelector(".visibility-state").textContent =
    dataVisible ? "Données visibles" : "Données masquées";
  button.querySelector("span:first-of-type").textContent =
    dataVisible ? "Masquer les données" : "Afficher les données";
  renderTransactions(searchInput.value);
  renderInspector();
});

document.querySelector("#transaction-filter").addEventListener("change", (event) => {
  transactionTypeFilter = event.currentTarget.value;
  renderTransactions(searchInput.value);
});

document.querySelector("#zoom-in").addEventListener("click", () => {
  if (activeGraphMode === "blocks") setBlockScale(blockScale * 1.2);
  else setZoom(zoom + 1);
});
document.querySelector("#zoom-out").addEventListener("click", () => {
  if (activeGraphMode === "blocks") setBlockScale(blockScale / 1.2);
  else setZoom(zoom - 1);
});
document.querySelector("#zoom-reset").addEventListener("click", () => {
  if (activeGraphMode === "blocks") {
    setBlockScale(1);
    return;
  }
  if (!geoMapState) {
    setZoom(defaultMapZoom);
    return;
  }
  zoom = defaultMapZoom;
  const center = projectMapPosition(geoMapState.latitude, geoMapState.longitude, zoom);
  geoMapState.centerX = center.x;
  geoMapState.centerY = center.y;
  setZoom(zoom);
});

let mapPinchDelta = 0;
graphViewport.addEventListener("wheel", (event) => {
  if (activeGraphMode === "blocks") {
    if (!event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    const bounds = blockTopology.getBoundingClientRect();
    const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? bounds.height : 1);
    setBlockScale(blockScale * Math.exp(-delta * 0.002), event.clientX - bounds.left, event.clientY - bounds.top);
    return;
  }
  if (!geoMapState || (!event.ctrlKey && !event.metaKey)) return;
  event.preventDefault();
  mapPinchDelta += event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? graphViewport.clientHeight : 1);
  const steps = Math.trunc(mapPinchDelta / 70);
  if (steps) {
    mapPinchDelta -= steps * 70;
    setZoom(zoom - steps);
  }
}, { passive: false });

mapLocateButton.addEventListener("click", () => mapConsentDialog.showModal());
mapConsentCheckbox.addEventListener("change", () => {
  mapConsentConfirm.disabled = !mapConsentCheckbox.checked;
});
document.querySelector("#cancel-map-consent").addEventListener("click", () => {
  mapConsentDialog.close();
});
mapConsentDialog.addEventListener("close", () => {
  mapConsentCheckbox.checked = false;
  mapConsentConfirm.disabled = true;
});
mapConsentForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!mapConsentCheckbox.checked) return;
  mapConsentDialog.close();
  if (!navigator.geolocation) {
    geoMapMessage.textContent = "La géolocalisation n’est pas prise en charge par ce navigateur.";
    return;
  }
  geoMapMessage.textContent = "Autorisez la localisation dans la fenêtre du navigateur…";
  navigator.geolocation.getCurrentPosition((position) => {
    const latitude = position.coords.latitude;
    const longitude = position.coords.longitude;
    const center = projectMapPosition(latitude, longitude, defaultMapZoom);
    zoom = defaultMapZoom;
    geoMapState = {
      latitude,
      longitude,
      centerX: center.x,
      centerY: center.y
    };
    geoMapPlaceholder.hidden = true;
    geoMapAttribution.hidden = false;
    geoMapMessage.textContent = "Position obtenue. Les tuiles OpenStreetMap sont chargées selon votre consentement.";
    setZoom(zoom);
    renderNetworkMap(searchInput.value);
  }, (error) => {
    const messages = {
      1: "Accès à la position refusé. La carte et ses tuiles n’ont pas été chargées.",
      2: "La position de cet appareil est indisponible.",
      3: "La demande de localisation a expiré. Réessayez."
    };
    geoMapMessage.textContent = messages[error.code] ?? "Impossible d’obtenir la position de cet appareil.";
    document.querySelector("#map-status").textContent = geoMapMessage.textContent;
  }, {
    enableHighAccuracy: true,
    timeout: 15000,
    maximumAge: 60000
  });
});

geoMap.addEventListener("pointerdown", (event) => {
  if (activeGraphMode === "blocks" || !geoMapState || event.target.closest("button, a")) return;
  mapDrag = {
    pointerId: event.pointerId,
    x: event.clientX,
    y: event.clientY,
    centerX: geoMapState.centerX,
    centerY: geoMapState.centerY
  };
  geoMap.setPointerCapture(event.pointerId);
  geoMap.classList.add("is-dragging");
});
geoMap.addEventListener("pointermove", (event) => {
  if (!mapDrag || event.pointerId !== mapDrag.pointerId) return;
  geoMapState.centerX = mapDrag.centerX - (event.clientX - mapDrag.x);
  geoMapState.centerY = mapDrag.centerY - (event.clientY - mapDrag.y);
  scheduleMapRender();
});
const finishMapDrag = (event) => {
  if (!mapDrag || event.pointerId !== mapDrag.pointerId) return;
  mapDrag = null;
  geoMap.classList.remove("is-dragging");
};
geoMap.addEventListener("pointerup", finishMapDrag);
geoMap.addEventListener("pointercancel", finishMapDrag);

const themeToggle = document.querySelector("#theme-toggle");
const themeColor = document.querySelector('meta[name="theme-color"]');

function updateThemeControl() {
  const isDark = document.documentElement.dataset.theme === "dark";
  themeToggle.setAttribute("aria-pressed", String(isDark));
  themeToggle.setAttribute("aria-label", `Activer le thème ${isDark ? "clair" : "sombre"}`);
  themeToggle.title = `Activer le thème ${isDark ? "clair" : "sombre"}`;
  themeColor.content = isDark ? "#18191d" : "#ffffff";
}

updateThemeControl();
themeToggle.addEventListener("click", () => {
  const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = nextTheme;
  updateThemeControl();
  try {
    localStorage.setItem("strate-theme", nextTheme);
  } catch {
    showToast("Thème appliqué, mais non mémorisé par le navigateur.");
  }
});

document.querySelector("#export-transactions").addEventListener("click", () => {
  const headings = ["bloc", "type_operation", "description", "expediteur", "destinataire", "montant", "devise", "horodatage", "empreinte"];
  const data = blocks().flatMap((block) => {
    const blockData = block.data ?? {};
    if (blockData.type === "genesis") {
      return [[
        block.index,
        transactionOperationLabels.genesis,
        transactionOperationDescriptions.genesis,
        "",
        "",
        blockData.reserve ?? "",
        "",
        new Date(block.timestamp * 1000).toISOString(),
        block.hash
      ]];
    }
    const transactions = transactionsForBlock(block);
    const items = transactions.length ? transactions : [blockData];
    return items.map((transaction) => {
      const operation = transactions.length
        ? transaction.operation ?? "transfer"
        : blockData.type === "node_created" ? "node_created" : "other";
      const description = operation === "node_created"
        ? transaction.description ?? transactionOperationDescriptions.node_created
        : operation === "other"
          ? transaction.description ?? transaction.message ?? transaction.note ?? transactionOperationDescriptions.other
          : transactionOperationDescriptions[operation] ?? transactionOperationDescriptions.other;
      return [
        block.index,
        transactionOperationLabels[operation] ?? transactionOperationLabels.other,
        description,
        transaction.sender ?? "",
        transaction.receiver ?? "",
        transaction.amount ?? "",
        transaction.currency ?? "",
        new Date((operation === "node_created" ? transaction.created_at : block.timestamp) * 1000).toISOString(),
        block.hash
      ];
    });
  });
  const csv = [headings, ...data]
    .map((row) => row.map((field) => `"${String(field).replaceAll('"', '""')}"`).join(","))
    .join("\r\n");
  const blob = new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "historique-blockchain.csv";
  link.click();
  URL.revokeObjectURL(url);
  showToast("Historique complet téléchargé");
});

void loadState().catch((error) => {
  const connection = document.querySelector("#connection-status");
  connection.classList.add("is-error");
  connection.innerHTML = "<i></i>Nœud indisponible";
  showToast(error instanceof Error ? error.message : "Supervision indisponible.");
});

document.querySelector("#mine-mempool").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch("/api/mine", { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error ?? `Erreur HTTP ${response.status}`);
    await loadState({ render: false });
    renderWithMorph();
    showToast(
      `${result.transactions_mined} opération${result.transactions_mined === 1 ? "" : "s"} minée${result.transactions_mined === 1 ? "" : "s"} dans ${blockAlias(result.block)}.`
    );
  } catch (error) {
    if (chainState) renderMempool();
    showToast(error instanceof Error ? error.message : "Impossible de miner la mempool.");
  }
});

document.addEventListener("click", async (event) => {
  const copyButton = event.target.closest("[data-copy-alias]");
  if (!copyButton) return;
  try {
    await navigator.clipboard.writeText(dataVisible ? copyButton.dataset.copyRaw : copyButton.dataset.copyAlias);
    showToast("Valeur copiée");
  } catch {
    showToast("Copie indisponible dans ce contexte");
  }
});

document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => {
    if (button instanceof HTMLAnchorElement) return;
    document.querySelectorAll(".nav-item").forEach((item) => {
      const active = item === button;
      item.classList.toggle("is-active", active);
      if (active) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    });
    if (button.dataset.nav === "Chaîne") {
      document.querySelector(".transaction-card").scrollIntoView({ behavior: "smooth", block: "start" });
    } else if (button.dataset.nav === "Réseau") {
      document.querySelector(".graph-card").scrollIntoView({ behavior: "smooth", block: "start" });
    } else if (button.dataset.nav === "Transactions") {
      document.querySelector(".transaction-card").scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      document.querySelector(".metrics").scrollIntoView({ behavior: "smooth", block: "start" });
      if (button.dataset.nav === "Mesures") showToast("Indicateurs calculés à partir de la chaîne locale");
    }
  });
});

document.querySelectorAll(".lab-select, .settings-button, .help-button, .inspector-header .icon-button").forEach((button) => {
  button.addEventListener("click", () => showToast("Aucun filtre supplémentaire n’est configuré."));
});

document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    searchInput.focus();
  }
  if (event.key === "Escape" && document.activeElement === searchInput) {
    searchInput.value = "";
    searchInput.dispatchEvent(new Event("input"));
    searchInput.blur();
  }
});

// Dashboard visit counts stay in this browser and never enter the blockchain API.
const activityStorageKey = "strate-dashboard-activity-v1";
const localDateKey = (date) => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};
const today = new Date();
const visitDates = Array.from({ length: 7 }, (_, index) =>
  new Date(today.getFullYear(), today.getMonth(), today.getDate() - (6 - index))
);
const firstVisitDate = localDateKey(visitDates[0]);
const todayKey = localDateKey(today);
let visitCounts = {};
try {
  visitCounts = JSON.parse(localStorage.getItem(activityStorageKey) ?? "{}");
  if (!visitCounts || typeof visitCounts !== "object" || Array.isArray(visitCounts)) visitCounts = {};
} catch { visitCounts = {}; }
for (const key of Object.keys(visitCounts)) {
  if (key < firstVisitDate || key > todayKey) delete visitCounts[key];
}
visitCounts[todayKey] = (Number(visitCounts[todayKey]) || 0) + 1;
try { localStorage.setItem(activityStorageKey, JSON.stringify(visitCounts)); } catch { /* The display still works for this visit. */ }

function renderDashboardActivity() {
  const clock = document.querySelector("#activity-clock");
  const days = document.querySelector("#activity-days");
  if (!clock || !days) return;
  clock.textContent = new Intl.DateTimeFormat("fr-FR", {
    hour: "2-digit", minute: "2-digit", hour12: false
  }).format(new Date());
  const counts = visitDates.map((date) => Number(visitCounts[localDateKey(date)]) || 0);
  const total = counts.reduce((sum, count) => sum + count, 0);
  document.querySelector("#activity-total").textContent = `${total} VISITE${total === 1 ? "" : "S"} · 7 JOURS`;
  days.replaceChildren(...visitDates.map((date) => {
    const key = localDateKey(date);
    const count = Number(visitCounts[key]) || 0;
    const filled = count >= 150 ? 5 : Math.min(4, Math.ceil(count / 25));
    const item = document.createElement("div");
    item.className = `activity-day${key === todayKey ? " is-today" : ""}`;
    item.setAttribute("role", "listitem");
    item.title = `${date.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })} : ${count} visite${count === 1 ? "" : "s"}`;
    const meter = document.createElement("span");
    meter.className = "activity-meter";
    meter.setAttribute("aria-hidden", "true");
    for (let segment = 0; segment < 5; segment += 1) {
      const bar = document.createElement("i");
      if (segment < filled) bar.className = "is-filled";
      meter.append(bar);
    }
    const dayName = document.createElement("span");
    dayName.className = "activity-day-name";
    dayName.textContent = date.toLocaleDateString("fr-FR", { weekday: "short" }).replace(".", "");
    const dayDate = document.createElement("span");
    dayDate.className = "activity-day-date";
    dayDate.textContent = String(date.getDate());
    item.append(meter, dayName, dayDate);
    return item;
  }));
}
renderDashboardActivity();
setInterval(renderDashboardActivity, 60_000);

window.addEventListener("resize", () => setZoom(zoom));

loadState().catch((error) => {
  const connection = document.querySelector("#connection-status");
  connection.classList.add("is-error");
  connection.innerHTML = "<i></i>Nœud indisponible";
  document.querySelector("#metric-validity").textContent = "Hors ligne";
  document.querySelector("#metric-validity-note").textContent =
    error instanceof Error ? error.message : "Connexion impossible.";
  showToast("Impossible de charger le registre local.");
});

setInterval(() => {
  loadState().catch(() => {
    document.querySelector("#connection-status").classList.add("is-error");
    document.querySelector("#connection-status").innerHTML = "<i></i>Nœud indisponible";
  });
}, 5000);
