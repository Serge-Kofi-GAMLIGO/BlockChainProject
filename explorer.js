const feedback = document.querySelector("#explorer-feedback");
const overview = document.querySelector("#explorer-overview");
const detail = document.querySelector("#explorer-detail");
const searchResults = document.querySelector("#explorer-search-results");
const pageSize = 20;
let nextBlockBefore = null;
let nextTransactionCursor = null;

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[character]);
}

function shorten(value, start = 10, end = 8) {
  const text = String(value ?? "");
  return text.length > start + end + 3
    ? `${text.slice(0, start)}…${text.slice(-end)}`
    : text || "—";
}

function formatDate(value) {
  if (value === null || value === undefined || value === "") return "—";
  const timestamp = Number(value);
  if (!Number.isFinite(timestamp)) return "—";
  return new Intl.DateTimeFormat("fr-FR", {
    dateStyle: "medium",
    timeStyle: "medium"
  }).format(new Date(timestamp * 1000));
}

function hashCode(value, title = value) {
  return `<code class="explorer-hash" title="${escapeHtml(title)}">${escapeHtml(shorten(value))}</code>`;
}

function fullCode(value) {
  return `<code class="explorer-full-hash">${escapeHtml(value || "—")}</code>`;
}

function hashLink(path, value) {
  return `<a class="explorer-hash-link" href="${escapeHtml(path)}" title="${escapeHtml(value)}">${hashCode(value)}</a>`;
}

function fullHashLink(path, value) {
  return `<a class="explorer-hash-link" href="${escapeHtml(path)}">${fullCode(value)}</a>`;
}

function transactionLabel(transaction) {
  const labels = {
    transfer: "Transfert",
    payment: "Paiement",
    refund: "Remboursement",
    deposit: "Dépôt",
    withdrawal: "Retrait",
    faucet: "Crédit de démonstration"
  };
  return labels[transaction?.operation] ?? "Transaction";
}

async function fetchJson(path) {
  const response = await fetch(path, {
    cache: "no-store",
    credentials: "omit"
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error(`Réponse invalide du serveur (${response.status}).`);
  }
  if (!response.ok) {
    throw new Error(payload.error ?? `Erreur HTTP ${response.status}.`);
  }
  return payload;
}

function showFeedback(message, isError = false) {
  feedback.textContent = message;
  feedback.classList.toggle("is-error", isError);
  feedback.hidden = !message;
}

function renderSummary(summary) {
  document.querySelector("#explorer-block-count").textContent = summary.block_count;
  document.querySelector("#explorer-transaction-count").textContent = summary.transaction_count;
  const latest = summary.latest_block;
  document.querySelector("#explorer-latest-block").textContent =
    latest ? `#${latest.index}` : "—";
  document.querySelector("#explorer-latest-hash").textContent =
    latest ? shorten(latest.hash) : "Empreinte indisponible";
  document.querySelector("#explorer-chain-status").textContent =
    summary.valid ? "Valide" : "À vérifier";
  document.querySelector("#explorer-chain-status").classList.toggle("is-invalid", !summary.valid);
  document.querySelector("#explorer-chain-difficulty").textContent =
    `Difficulté actuelle · ${summary.difficulty}`;
  document.querySelector("#explorer-blocks-meta").textContent =
    `${summary.block_count} bloc${summary.block_count === 1 ? "" : "s"}`;
  document.querySelector("#explorer-transactions-meta").textContent =
    `${summary.transaction_count} transaction${summary.transaction_count === 1 ? "" : "s"}`;
  document.querySelector("#explorer-integrity-title").textContent =
    summary.valid ? "Chaîne valide" : "À vérifier";
  document.querySelector("#explorer-integrity-copy").textContent = summary.valid
    ? "Le nœud a vérifié la cohérence de la chaîne locale."
    : "Le nœud a détecté une incohérence dans la chaîne locale.";
  const pill = document.querySelector("#explorer-integrity-pill");
  pill.textContent = summary.valid ? "VÉRIFIÉE" : "ALERTE";
  pill.classList.toggle("is-invalid", !summary.valid);
}

function renderBlocks(blocks) {
  const rows = document.querySelector("#explorer-block-rows");
  if (!blocks.length) {
    rows.innerHTML = '<tr><td colspan="6">Aucun bloc disponible.</td></tr>';
    return;
  }
  rows.innerHTML = blocks.map((block) => `
    <tr>
      <td><a class="explorer-height-link" href="/explorer/blocks/${encodeURIComponent(block.index)}">#${escapeHtml(block.index)}</a></td>
      <td>${hashLink(`/explorer/blocks/${encodeURIComponent(block.index)}`, block.hash)}</td>
      <td>${block.index === 0 ? '<span class="explorer-muted">Genesis</span>' : hashLink(`/explorer/blocks/${encodeURIComponent(block.index - 1)}`, block.previous_hash)}</td>
      <td>${escapeHtml(block.transaction_count)}</td>
      <td>${escapeHtml(block.nonce)}</td>
      <td>${escapeHtml(block.difficulty)}</td>
    </tr>
  `).join("");
}

function renderTransactions(transactions) {
  const rows = document.querySelector("#explorer-transaction-rows");
  if (!transactions.length) {
    rows.innerHTML = '<tr><td colspan="6">Aucune transaction publique dans les blocs.</td></tr>';
    return;
  }
  rows.innerHTML = transactions.map((record) => {
    const transaction = record.transaction ?? {};
    const amount = transaction.amount
      ? `${transaction.amount} ${transaction.currency ?? ""}`.trim()
      : "—";
    return `
      <tr>
        <td>${hashLink(`/explorer/transactions/${encodeURIComponent(record.txid)}`, record.txid)}</td>
        <td>${escapeHtml(transactionLabel(transaction))}</td>
        <td>${transaction.sender ? hashCode(transaction.sender) : "—"}</td>
        <td>${transaction.receiver ? hashCode(transaction.receiver) : "—"}</td>
        <td>${escapeHtml(amount)}</td>
        <td><a class="explorer-height-link" href="/explorer/blocks/${encodeURIComponent(record.block_index)}">#${escapeHtml(record.block_index)}</a></td>
      </tr>
    `;
  }).join("");
}

function renderNodes(payload) {
  const nodes = payload.nodes ?? [];
  document.querySelector("#explorer-node-count").textContent =
    `${nodes.length} configuré${nodes.length === 1 ? "" : "s"}`;
  const container = document.querySelector("#explorer-node-list");
  if (!nodes.length) {
    container.innerHTML = '<p class="empty-node-links">Aucune information de nœud disponible.</p>';
    return;
  }
  container.innerHTML = nodes.map((node) => `
    <div class="explorer-node">
      <i class="${node.status === "online" ? "is-online" : ""}" aria-hidden="true"></i>
      <div>
        <strong>${escapeHtml(node.name)}</strong>
        <span>${node.status === "online" ? "En ligne" : node.status === "offline" ? "Hors ligne" : "État inconnu"} · ${escapeHtml(node.block_count)} blocs</span>
      </div>
      <span class="explorer-node-validity">${node.valid ? "Valide" : "—"}</span>
    </div>
  `).join("");
}

async function loadBlocks() {
  const query = new URLSearchParams({ limit: String(pageSize) });
  const result = await fetchJson(`/api/explorer/blocks?${query}`);
  nextBlockBefore = result.next_before;
  document.querySelector("#load-more-blocks").hidden = nextBlockBefore === null;
  renderBlocks(result.blocks);
}

async function loadTransactions(cursor = null, append = false) {
  const query = new URLSearchParams({ limit: String(pageSize) });
  if (cursor !== null) query.set("cursor", cursor);
  const result = await fetchJson(`/api/explorer/transactions?${query}`);
  nextTransactionCursor = result.next_cursor;
  document.querySelector("#load-more-transactions").hidden = nextTransactionCursor === null;
  const rows = document.querySelector("#explorer-transaction-rows");
  const priorRows = append
    ? Array.from(rows.querySelectorAll("tr"))
      .filter((row) => row.querySelector("td[colspan]") === null)
      .map((row) => row.outerHTML)
      .join("")
    : "";
  renderTransactions(result.transactions);
  if (priorRows) rows.innerHTML = `${priorRows}${rows.innerHTML}`;
}

function renderBlockDetail(result) {
  const block = result.block;
  const integrityValid = result.chain_valid && block.hash_valid
    && block.previous_link_valid && block.proof_of_work_valid;
  document.querySelector("#explorer-detail-title").textContent = `Bloc #${block.index}`;
  document.querySelector("#explorer-detail-content").innerHTML = `
    <div class="explorer-detail-grid">
      <div class="explorer-detail-field explorer-detail-wide"><span>Hash du bloc</span>${fullCode(block.hash)}</div>
      <div class="explorer-detail-field explorer-detail-wide"><span>Hash précédent</span>${block.index === 0 ? "Bloc genesis" : fullHashLink(`/explorer/blocks/${encodeURIComponent(block.index - 1)}`, block.previous_hash)}</div>
      <div class="explorer-detail-field"><span>Horodatage</span><strong>${escapeHtml(formatDate(block.timestamp))}</strong></div>
      <div class="explorer-detail-field"><span>Nonce</span><strong>${escapeHtml(block.nonce)}</strong></div>
      <div class="explorer-detail-field"><span>Difficulté</span><strong>${escapeHtml(block.difficulty)}</strong></div>
      <div class="explorer-detail-field"><span>Transactions</span><strong>${escapeHtml(block.transaction_count)}</strong></div>
    </div>
    <div class="explorer-integrity-checks">
      <span class="${block.hash_valid ? "is-valid" : "is-invalid"}">Hash ${block.hash_valid ? "conforme" : "invalide"}</span>
      <span class="${block.previous_link_valid ? "is-valid" : "is-invalid"}">Lien précédent ${block.previous_link_valid ? "conforme" : "invalide"}</span>
      <span class="${block.proof_of_work_valid ? "is-valid" : "is-invalid"}">Preuve de travail ${block.proof_of_work_valid ? "conforme" : "invalide"}</span>
      ${block.payload_redacted ? '<span class="explorer-redacted-note">Certains champs non publics ont été exclus.</span>' : ""}
    </div>
    <h3 class="explorer-subheading">Données publiques du bloc</h3>
    <pre class="raw-data">${escapeHtml(JSON.stringify(block.data, null, 2))}</pre>
    <h3 class="explorer-subheading">Transactions</h3>
    ${result.transactions.length
      ? `<div class="explorer-detail-transactions">${result.transactions.map((record) => `
        <a class="explorer-detail-transaction" href="/explorer/transactions/${encodeURIComponent(record.txid)}">
          <span>${escapeHtml(transactionLabel(record.transaction))}</span>
          ${hashCode(record.txid)}
          <strong>${record.transaction.amount ? `${escapeHtml(record.transaction.amount)} ${escapeHtml(record.transaction.currency ?? "")}` : "Détails"}</strong>
        </a>`).join("")}</div>`
      : '<p class="empty-node-links">Aucune transaction dans ce bloc.</p>'}
  `;
  document.querySelector("#explorer-detail-validation").innerHTML = `
    <div class="detail-row"><span>Chaîne complète</span><strong>${result.chain_valid ? "Valide" : "À vérifier"}</strong></div>
    <div class="detail-row"><span>Empreinte</span><strong>${block.hash_valid ? "Conforme" : "Invalide"}</strong></div>
    <div class="detail-row"><span>Chaînage</span><strong>${block.previous_link_valid ? "Conforme" : "Invalide"}</strong></div>
    <div class="detail-row"><span>Preuve de travail</span><strong>${block.proof_of_work_valid ? "Conforme" : "Invalide"}</strong></div>
    <div class="detail-row"><span>Payload filtré</span><strong>${block.payload_redacted ? "Oui" : "Non"}</strong></div>
    <p class="consistency ${integrityValid ? "is-valid" : "is-invalid"}">${integrityValid ? "Vérifications réussies." : "Une ou plusieurs vérifications ont échoué."}</p>
  `;
}

function renderTransactionDetail(result) {
  const record = result.transaction;
  const transaction = record.transaction ?? {};
  document.querySelector("#explorer-detail-title").textContent = "Détail de la transaction";
  document.querySelector("#explorer-detail-content").innerHTML = `
    <div class="explorer-detail-grid">
      <div class="explorer-detail-field explorer-detail-wide"><span>Identifiant explorateur</span>${fullCode(record.txid)}</div>
      <div class="explorer-detail-field"><span>Type</span><strong>${escapeHtml(transactionLabel(transaction))}</strong></div>
      <div class="explorer-detail-field"><span>Bloc</span><a class="explorer-height-link" href="/explorer/blocks/${encodeURIComponent(record.block_index)}">#${escapeHtml(record.block_index)}</a></div>
      <div class="explorer-detail-field"><span>Date</span><strong>${escapeHtml(formatDate(record.timestamp))}</strong></div>
      <div class="explorer-detail-field"><span>Montant</span><strong>${escapeHtml(transaction.amount ? `${transaction.amount} ${transaction.currency ?? ""}` : "—")}</strong></div>
      <div class="explorer-detail-field explorer-detail-wide"><span>Hash du bloc</span>${fullHashLink(`/explorer/blocks/${encodeURIComponent(record.block_index)}`, record.block_hash)}</div>
      <div class="explorer-detail-field explorer-detail-wide"><span>Adresse expéditeur</span>${fullCode(transaction.sender)}</div>
      <div class="explorer-detail-field explorer-detail-wide"><span>Adresse destinataire</span>${fullCode(transaction.receiver)}</div>
      ${transaction.public_key ? `<div class="explorer-detail-field explorer-detail-wide"><span>Clé publique</span>${fullCode(transaction.public_key)}</div>` : ""}
      ${transaction.signature ? `<div class="explorer-detail-field explorer-detail-wide"><span>Signature</span>${fullCode(transaction.signature)}</div>` : ""}
    </div>
    ${record.redacted ? '<p class="explorer-redacted-note">Les champs non publics ou non reconnus ont été exclus.</p>' : ""}
    <p class="explorer-id-note">Cet identifiant est calculé par l’explorateur à partir de données publiques et de la position de la transaction. Il n’est pas inscrit dans la blockchain.</p>
  `;
  document.querySelector("#explorer-detail-validation").innerHTML = `
    <div class="detail-row"><span>Bloc d’inclusion</span><strong>#${escapeHtml(record.block_index)}</strong></div>
    <div class="detail-row"><span>Position dans le bloc</span><strong>${escapeHtml(record.transaction_index)}</strong></div>
    <div class="detail-row"><span>Portée</span><strong>Lecture seule</strong></div>
    <p class="consistency is-valid">La transaction est présentée sans modifier le registre.</p>
  `;
}

async function loadDetailRoute() {
  const blockMatch = location.pathname.match(/^\/explorer\/blocks\/([^/]+)$/);
  const transactionMatch = location.pathname.match(/^\/explorer\/transactions\/([^/]+)$/);
  if (!blockMatch && !transactionMatch) return false;
  overview.hidden = true;
  document.querySelector(".explorer-metrics").hidden = true;
  detail.hidden = false;
  try {
    if (blockMatch) {
      const response = await fetchJson(`/api/explorer/blocks/${encodeURIComponent(decodeURIComponent(blockMatch[1]))}`);
      renderBlockDetail(response);
    } else {
      const response = await fetchJson(`/api/explorer/transactions/${encodeURIComponent(decodeURIComponent(transactionMatch[1]))}`);
      renderTransactionDetail(response);
    }
  } catch (error) {
    document.querySelector("#explorer-detail-title").textContent = "Détail indisponible";
    document.querySelector("#explorer-detail-content").textContent = error.message;
    document.querySelector("#explorer-detail-validation").textContent =
      "Aucune donnée de détail n’a pu être chargée.";
    showFeedback(error.message, true);
  }
  return true;
}

async function searchExplorer(event) {
  event.preventDefault();
  const input = document.querySelector("#explorer-query");
  const query = input.value.trim();
  if (!query) {
    showFeedback("Saisissez un numéro de bloc, un hash ou un identifiant de transaction.", true);
    input.focus();
    return;
  }
  try {
    const result = await fetchJson(`/api/explorer/search?q=${encodeURIComponent(query)}`);
    const container = document.querySelector("#explorer-result-list");
    if (!result.matches.length) {
      container.innerHTML = '<p class="empty-node-links">Aucun bloc ou identifiant de transaction correspondant.</p>';
    } else {
      container.innerHTML = result.matches.map((match) => {
        const href = match.kind === "block"
          ? `/explorer/blocks/${encodeURIComponent(match.id)}`
          : `/explorer/transactions/${encodeURIComponent(match.id)}`;
        return `<a class="explorer-search-result" href="${href}">
          <span><strong>${escapeHtml(match.label)}</strong><small>${match.kind === "block" ? "Bloc" : "Transaction publique"}</small></span>
          ${match.hash ? hashCode(match.hash) : hashCode(match.id)}
        </a>`;
      }).join("");
    }
    searchResults.hidden = false;
    showFeedback("");
  } catch (error) {
    showFeedback(error.message, true);
  }
}

async function loadOverview() {
  const results = await Promise.allSettled([
    fetchJson("/api/explorer/summary"),
    loadBlocks(),
    loadTransactions(),
    fetchJson("/api/explorer/nodes")
  ]);
  const errors = [];
  if (results[0].status === "fulfilled") {
    renderSummary(results[0].value);
  } else {
    errors.push(`Statistiques : ${results[0].reason.message}`);
  }
  if (results[1].status === "rejected") errors.push(`Blocs : ${results[1].reason.message}`);
  if (results[2].status === "rejected") errors.push(`Transactions : ${results[2].reason.message}`);
  if (results[3].status === "fulfilled") {
    renderNodes(results[3].value);
  } else {
    document.querySelector("#explorer-node-list").innerHTML =
      '<p class="empty-node-links">Les informations publiques des nœuds sont indisponibles.</p>';
    errors.push(`Nœuds : ${results[3].reason.message}`);
  }
  if (errors.length) showFeedback(errors.join(" "), true);
}

document.querySelector("#explorer-search-form").addEventListener("submit", searchExplorer);
document.querySelector("#close-search-results").addEventListener("click", () => {
  searchResults.hidden = true;
});
document.querySelector("#load-more-blocks").addEventListener("click", async () => {
  if (nextBlockBefore === null) return;
  try {
    const result = await fetchJson(`/api/explorer/blocks?limit=${pageSize}&before=${nextBlockBefore}`);
    const existing = document.querySelector("#explorer-block-rows");
    const previousRows = Array.from(existing.querySelectorAll("tr")).map((row) => row.outerHTML);
    renderBlocks(result.blocks);
    const olderRows = existing.innerHTML;
    existing.innerHTML = `${previousRows.join("")}${olderRows}`;
    nextBlockBefore = result.next_before;
    document.querySelector("#load-more-blocks").hidden = nextBlockBefore === null;
  } catch (error) {
    showFeedback(error.message, true);
  }
});
document.querySelector("#load-more-transactions").addEventListener("click", async () => {
  if (nextTransactionCursor === null) return;
  try {
    await loadTransactions(nextTransactionCursor, true);
  } catch (error) {
    showFeedback(error.message, true);
  }
});

loadDetailRoute()
  .then((isDetail) => {
    if (!isDetail) return loadOverview();
    return undefined;
  })
  .catch((error) => showFeedback(error.message, true));
