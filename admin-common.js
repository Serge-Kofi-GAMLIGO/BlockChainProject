(function exposeAdminHelpers(root) {
  async function json(path, options = {}) {
    const response = await fetch(path, { cache: "no-store", ...options });
    let result;
    try {
      result = await response.json();
    } catch {
      throw new Error(`Réponse invalide du serveur (${response.status}).`);
    }
    if (!response.ok) {
      if (response.status === 401) {
        location.replace("/explorer?login=1&next=/admin");
      }
      throw new Error(result.error ?? `Erreur HTTP ${response.status}.`);
    }
    return result;
  }

  function requireArray(payload, key) {
    if (!Array.isArray(payload?.[key])) {
      throw new Error(`Réponse serveur invalide : ${key} doit être une liste.`);
    }
    return payload[key];
  }

  function showMessage(message, isError = false) {
    const feedback = document.querySelector("#admin-feedback");
    if (!feedback) return;
    feedback.textContent = message;
    feedback.classList.toggle("is-error", isError);
  }

  function showToast(message) {
    const toast = document.querySelector("#toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("is-visible");
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => toast.classList.remove("is-visible"), 3200);
  }

  function formatHash(value) {
    return typeof value === "string" && value.length > 18
      ? `${value.slice(0, 10)}…${value.slice(-6)}`
      : value ?? "—";
  }

  function formatDate(value) {
    if (value === null || value === undefined) return "—";
    const date = new Date(Number(value) * 1000);
    return Number.isNaN(date.getTime())
      ? "—"
      : new Intl.DateTimeFormat("fr-FR", { dateStyle: "short" }).format(date);
  }

  function formatDateTime(value) {
    if (value === null || value === undefined) return "—";
    const date = new Date(Number(value) * 1000);
    return Number.isNaN(date.getTime())
      ? "—"
      : new Intl.DateTimeFormat("fr-FR", {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(date);
  }

  function addCell(row, value) {
    const cell = document.createElement("td");
    cell.textContent = value == null || value === "" ? "—" : String(value);
    row.append(cell);
    return cell;
  }

  function addHashCell(row, value) {
    const cell = addCell(row, formatHash(value));
    if (typeof value === "string") {
      cell.title = value;
      cell.setAttribute("aria-label", value);
      cell.classList.add("admin-hash-cell");
    }
    return cell;
  }

  function addLinkCell(row, href, label, title = label) {
    const cell = row.insertCell();
    const link = document.createElement("a");
    link.href = href;
    link.className = "explorer-text-button";
    link.textContent = label;
    link.title = title;
    cell.append(link);
  }

  function showEmptyRow(body, columnCount, message) {
    body.replaceChildren();
    const row = body.insertRow();
    const cell = row.insertCell();
    cell.colSpan = columnCount;
    cell.textContent = message;
  }

  function renderBlocks(body, blocks) {
    body.replaceChildren();
    if (!blocks.length) {
      showEmptyRow(body, 5, "Aucun bloc disponible.");
      return;
    }
    for (const block of blocks) {
      const row = body.insertRow();
      addLinkCell(
        row,
        `/explorer/blocks/${encodeURIComponent(block.index)}`,
        `#${block.index}`
      );
      addHashCell(row, block.hash);
      addHashCell(row, block.previous_hash);
      addCell(row, block.transaction_count);
      addCell(row, block.difficulty);
    }
  }

  function renderTransactions(body, transactions) {
    body.replaceChildren();
    if (!transactions.length) {
      showEmptyRow(body, 6, "Aucune transaction confirmée.");
      return;
    }
    for (const record of transactions) {
      const transaction = record.transaction ?? {};
      const row = body.insertRow();
      addLinkCell(
        row,
        `/explorer/transactions/${encodeURIComponent(record.txid)}`,
        formatHash(record.txid),
        record.txid
      );
      addCell(row, transaction.operation ?? transaction.type);
      addCell(row, transaction.sender);
      addCell(row, transaction.receiver);
      addCell(row, `${transaction.amount ?? "—"} ${transaction.currency ?? ""}`.trim());
      addCell(row, record.block_index);
    }
  }

  function renderNodes(body, nodes, countElement) {
    body.replaceChildren();
    countElement.textContent = `${nodes.length} nœud${nodes.length === 1 ? "" : "s"}`;
    if (!nodes.length) {
      showEmptyRow(body, 5, "Aucun nœud configuré.");
      return;
    }
    for (const node of nodes) {
      const row = body.insertRow();
      addCell(row, node.name);
      addCell(row, node.status === "online" ? "En ligne" : "Hors ligne");
      addCell(row, node.block_count);
      addCell(row, node.valid ? "Valide" : "À vérifier");
      addCell(row, node.address ?? node.id);
    }
  }

  function renderUsers(body, users, countElement) {
    body.replaceChildren();
    countElement.textContent = `${users.length} compte${users.length === 1 ? "" : "s"}`;
    if (!users.length) {
      showEmptyRow(body, 4, "Aucun utilisateur.");
      return;
    }
    for (const user of users) {
      const row = body.insertRow();
      addCell(row, user.email);
      addCell(row, user.role);
      addCell(
        row,
        user.wallet_address
          ? `${formatHash(user.wallet_address)}${user.wallet_verified === false ? " · non vérifié" : ""}`
          : "Non associé"
      );
      addCell(row, formatDate(user.created_at));
    }
  }

  async function run(loader) {
    try {
      await root.StrateAuth.ready;
      if (root.StrateAuth.user?.role !== "admin") {
        location.replace(root.StrateAuth.user
          ? "/user?access=denied"
          : "/explorer?login=1&next=/admin");
        return;
      }
      await loader();
    } catch (error) {
      showMessage(error instanceof Error ? error.message : "Supervision indisponible.", true);
    }
  }

  root.StrateAdmin = {
    addCell,
    addLinkCell,
    formatDate,
    formatDateTime,
    formatHash,
    addHashCell,
    json,
    requireArray,
    renderBlocks,
    renderNodes,
    renderTransactions,
    renderUsers,
    run,
    showEmptyRow,
    showMessage,
    showToast,
  };
})(window);
