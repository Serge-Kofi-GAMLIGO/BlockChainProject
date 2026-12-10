const userFeedback = document.querySelector("#user-feedback");
const toast = document.querySelector("#toast");
const unlockDialog = document.querySelector("#wallet-unlock-dialog");
const unlockForm = document.querySelector("#wallet-unlock-form");
const backupDialog = document.querySelector("#wallet-backup-dialog");
const backupForm = document.querySelector("#wallet-backup-form");
const backupPasswordInput = document.querySelector("#backup-password");
const backupConfirmInput = document.querySelector("#backup-confirm");
const backupError = document.querySelector("#backup-error");
const backupFormat = "strate-wallet-backup";
const backupVersion = 1;
const backupIterations = 600000;
const minimumBackupPasswordLength = 12;
const transactionLabels = {
  transfer: "Transfert",
  payment: "Paiement",
  refund: "Remboursement",
  deposit: "Dépôt",
  withdrawal: "Retrait",
  faucet: "Crédit de démonstration",
};

let user = null;
let activeWallet = null;
let nextHistoryCursor = null;
let toastTimer;
let unlockResolver = null;
let backupResolver = null;

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("is-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("is-visible"), 3200);
}

function setFeedback(message, isError = false) {
  userFeedback.textContent = message;
  userFeedback.classList.toggle("is-error", isError);
}

async function fetchJson(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options });
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error(`Réponse invalide du serveur (${response.status}).`);
  }
  if (!response.ok) {
    if (response.status === 401) {
      location.replace("/explorer?login=1&next=/user");
    }
    throw new Error(result.error ?? `Erreur HTTP ${response.status}.`);
  }
  return result;
}

function walletStorageKey(email) {
  return `strate-wallet-v1:${email.toLowerCase()}`;
}

function bytesToBase64(bytes) {
  return btoa(String.fromCharCode(...bytes));
}

function base64ToBytes(value) {
  if (typeof value !== "string") throw new Error("Sauvegarde invalide.");
  return Uint8Array.from(atob(value), (character) => character.charCodeAt(0));
}

async function deriveWalletKey(password, salt, iterations = 310000) {
  const material = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(password),
    "PBKDF2",
    false,
    ["deriveKey"]
  );
  password = "";
  return crypto.subtle.deriveKey(
    { name: "PBKDF2", salt, iterations, hash: "SHA-256" },
    material,
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"]
  );
}

async function encryptLocalWallet(wallet, password) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const key = await deriveWalletKey(password, salt);
  password = "";
  const ciphertext = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv },
    key,
    new TextEncoder().encode(JSON.stringify(wallet))
  );
  return {
    salt: bytesToBase64(salt),
    iv: bytesToBase64(iv),
    cipher: bytesToBase64(new Uint8Array(ciphertext)),
  };
}

async function restoreLocalWallet(password) {
  const encoded = localStorage.getItem(walletStorageKey(user.email));
  if (!encoded) return null;
  const record = JSON.parse(encoded);
  if (!record || typeof record !== "object") throw new Error("Coffre local invalide.");
  const salt = base64ToBytes(record.salt);
  const iv = base64ToBytes(record.iv);
  const cipher = base64ToBytes(record.cipher);
  if (salt.length !== 16 || iv.length !== 12 || cipher.length < 17) {
    throw new Error("Coffre local invalide.");
  }
  const key = await deriveWalletKey(password, salt);
  password = "";
  const plaintext = await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, cipher);
  return validateWallet(JSON.parse(new TextDecoder().decode(plaintext)));
}

async function validateWallet(wallet) {
  if (
    !wallet ||
    typeof wallet !== "object" ||
    typeof wallet.address !== "string" ||
    !/^[0-9a-f]{64}$/i.test(wallet.address) ||
    typeof wallet.public_key !== "string" ||
    !/^04[0-9a-f]{128}$/i.test(wallet.public_key) ||
    !wallet.private_jwk ||
    wallet.private_jwk.kty !== "EC" ||
    wallet.private_jwk.crv !== "P-256" ||
    typeof wallet.private_jwk.d !== "string"
  ) {
    throw new Error("Fichier de portefeuille invalide.");
  }
  const rawPublicKey = Uint8Array.from(
    wallet.public_key.match(/.{2}/g),
    (byte) => Number.parseInt(byte, 16)
  );
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", rawPublicKey));
  const derivedAddress = Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
  if (derivedAddress !== wallet.address.toLowerCase()) {
    throw new Error("La clé publique ne correspond pas à l’adresse de sauvegarde.");
  }
  const privateKey = await crypto.subtle.importKey(
    "jwk",
    wallet.private_jwk,
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign"]
  );
  const publicKey = await crypto.subtle.importKey(
    "raw",
    rawPublicKey,
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["verify"]
  );
  const challenge = new TextEncoder().encode("STRATE wallet backup integrity check v1");
  const signature = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" },
    privateKey,
    challenge
  );
  if (!(await crypto.subtle.verify(
    { name: "ECDSA", hash: "SHA-256" },
    publicKey,
    signature,
    challenge
  ))) {
    throw new Error("La clé privée ne correspond pas à la clé publique de sauvegarde.");
  }
  return {
    address: derivedAddress,
    public_key: wallet.public_key.toLowerCase(),
    private_jwk: wallet.private_jwk,
  };
}

async function createWallet() {
  const pair = await crypto.subtle.generateKey(
    { name: "ECDSA", namedCurve: "P-256" },
    true,
    ["sign", "verify"]
  );
  const privateJwk = await crypto.subtle.exportKey("jwk", pair.privateKey);
  const rawPublicKey = new Uint8Array(await crypto.subtle.exportKey("raw", pair.publicKey));
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", rawPublicKey));
  return validateWallet({
    address: Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join(""),
    public_key: Array.from(rawPublicKey, (byte) => byte.toString(16).padStart(2, "0")).join(""),
    private_jwk: privateJwk,
  });
}

async function encryptBackup(wallet, password) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const key = await deriveWalletKey(password, salt, backupIterations);
  password = "";
  const ciphertext = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv },
    key,
    new TextEncoder().encode(JSON.stringify(wallet))
  );
  return JSON.stringify({
    format: backupFormat,
    version: backupVersion,
    kdf: {
      name: "PBKDF2",
      hash: "SHA-256",
      iterations: backupIterations,
      salt: bytesToBase64(salt),
    },
    encryption: { name: "AES-GCM", iv: bytesToBase64(iv) },
    ciphertext: bytesToBase64(new Uint8Array(ciphertext)),
  }, null, 2);
}

async function readBackup(parsed, password = "") {
  if (!parsed || typeof parsed !== "object") throw new Error("Fichier de portefeuille invalide.");
  let wallet = parsed;
  if (parsed.format === backupFormat) {
    if (
      parsed.version !== backupVersion ||
      parsed.kdf?.name !== "PBKDF2" ||
      parsed.kdf?.hash !== "SHA-256" ||
      !Number.isInteger(parsed.kdf?.iterations) ||
      parsed.kdf.iterations < 310000 ||
      parsed.kdf.iterations > 1000000 ||
      parsed.encryption?.name !== "AES-GCM" ||
      typeof parsed.ciphertext !== "string" ||
      parsed.ciphertext.length > 100000
    ) {
      throw new Error("Format de sauvegarde chiffrée non pris en charge ou invalide.");
    }
    try {
      const salt = base64ToBytes(parsed.kdf.salt);
      const iv = base64ToBytes(parsed.encryption.iv);
      const ciphertext = base64ToBytes(parsed.ciphertext);
      if (salt.length !== 16 || iv.length !== 12 || ciphertext.length < 17) {
        throw new Error("Paramètres de chiffrement invalides.");
      }
      const key = await deriveWalletKey(password, salt, parsed.kdf.iterations);
      password = "";
      const plaintext = await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, ciphertext);
      wallet = JSON.parse(new TextDecoder().decode(plaintext));
    } catch {
      throw new Error("Sauvegarde altérée ou mot de passe incorrect.");
    }
  } else if (Object.hasOwn(parsed, "format")) {
    throw new Error("Format de sauvegarde non pris en charge.");
  }
  return validateWallet(wallet);
}

function requestUnlockPassword() {
  unlockForm.elements.password.value = "";
  document.querySelector("#wallet-unlock-error").textContent = "";
  unlockDialog.showModal();
  unlockForm.elements.password.focus();
  return new Promise((resolve) => {
    unlockResolver = resolve;
  });
}

function settleUnlockPassword(password) {
  const resolve = unlockResolver;
  unlockResolver = null;
  unlockForm.elements.password.value = "";
  unlockDialog.close();
  resolve?.(password);
}

unlockForm.addEventListener("submit", (event) => {
  event.preventDefault();
  settleUnlockPassword(unlockForm.elements.password.value);
});
document.querySelector("#wallet-unlock-cancel").addEventListener("click", () => {
  settleUnlockPassword(null);
});
unlockDialog.addEventListener("cancel", (event) => {
  event.preventDefault();
  settleUnlockPassword(null);
});

function requestBackupPassword(mode) {
  const exporting = mode === "export";
  backupPasswordInput.value = "";
  backupConfirmInput.value = "";
  backupError.textContent = "";
  document.querySelector("#wallet-backup-title").textContent =
    exporting ? "Chiffrer la sauvegarde" : "Restaurer la sauvegarde";
  document.querySelector("#wallet-backup-copy").textContent = exporting
    ? "Choisissez un mot de passe distinct d’au moins 12 caractères et conservez-le séparément."
    : "Saisissez le mot de passe utilisé pour chiffrer cette sauvegarde.";
  document.querySelector("#backup-confirm-label").hidden = !exporting;
  backupConfirmInput.required = exporting;
  backupPasswordInput.minLength = exporting ? minimumBackupPasswordLength : 1;
  backupDialog.showModal();
  backupPasswordInput.focus();
  return new Promise((resolve) => {
    backupResolver = resolve;
  });
}

function settleBackupPassword(password) {
  const resolve = backupResolver;
  backupResolver = null;
  backupPasswordInput.value = "";
  backupConfirmInput.value = "";
  backupDialog.close();
  resolve?.(password);
}

backupForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const password = backupPasswordInput.value;
  const exporting = !document.querySelector("#backup-confirm-label").hidden;
  if (!password) {
    backupError.textContent = "Saisissez le mot de passe de sauvegarde.";
    return;
  }
  if (exporting && password.length < minimumBackupPasswordLength) {
    backupError.textContent = "Le mot de passe doit contenir au moins 12 caractères.";
    return;
  }
  if (exporting && password !== backupConfirmInput.value) {
    backupError.textContent = "Les mots de passe ne correspondent pas.";
    return;
  }
  settleBackupPassword(password);
});
document.querySelector("#backup-cancel").addEventListener("click", () => settleBackupPassword(null));
backupDialog.addEventListener("cancel", (event) => {
  event.preventDefault();
  settleBackupPassword(null);
});

async function verifyAccountPassword(password) {
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: user.email, password }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error ?? "Mot de passe incorrect.");
    user = result.user;
  } finally {
    password = "";
    unlockForm.elements.password.value = "";
  }
}

async function associateWallet(wallet) {
  const privateKey = await crypto.subtle.importKey(
    "jwk",
    wallet.private_jwk,
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign"]
  );
  const message = `STRATE wallet ownership v1\nuser_id=${user.id}\naddress=${wallet.address}`;
  const signature = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" },
    privateKey,
    new TextEncoder().encode(message)
  );
  const proof = Array.from(new Uint8Array(signature), (byte) => byte.toString(16).padStart(2, "0")).join("");
  const result = await fetchJson("/api/wallet", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      address: wallet.address,
      public_key: wallet.public_key,
      proof,
    }),
  });
  user.wallet_address = result.wallet_address;
  user.wallet_verified = result.wallet_verified;
}

function displayWallet() {
  const walletAddress = document.querySelector("#user-wallet-address");
  const status = document.querySelector("#wallet-state");
  const isVerified = Boolean(user?.wallet_address && user?.wallet_verified);
  walletAddress.textContent = user?.wallet_address ?? "Aucun portefeuille associé";
  document.querySelector("#wallet-verification").textContent = isVerified
    ? "PORTEFEUILLE VÉRIFIÉ"
    : "PORTEFEUILLE NON ASSOCIÉ";
  status.textContent = activeWallet
    ? "Portefeuille déverrouillé dans cet onglet."
    : isVerified
      ? "Portefeuille en lecture seule. Déverrouillez-le pour signer."
      : "Créez ou restaurez un portefeuille pour l’associer à votre compte.";
  document.querySelector("#copy-wallet").disabled = !user?.wallet_address;
  document.querySelector("#unlock-wallet").disabled = !isVerified;
  document.querySelector("#create-wallet").disabled = Boolean(user?.wallet_address);
  document.querySelector("#wallet-import").disabled = false;
  document.querySelector("#export-wallet").disabled = !activeWallet;
  document.querySelector("#faucet-credit").disabled = !activeWallet;
  document.querySelector("#send-submit").disabled = !activeWallet;
}

function formatDate(timestamp) {
  if (timestamp === null || timestamp === undefined) return "À confirmer";
  const numeric = Number(timestamp);
  const date = Number.isFinite(numeric) ? new Date(numeric * 1000) : new Date(String(timestamp));
  return Number.isNaN(date.getTime())
    ? "—"
    : new Intl.DateTimeFormat("fr-FR", { dateStyle: "short", timeStyle: "short" }).format(date);
}

function addCell(row, value) {
  const cell = document.createElement("td");
  cell.textContent = value == null ? "—" : String(value);
  row.append(cell);
  return cell;
}

function renderHistory(records, append = false) {
  const tbody = document.querySelector("#history-rows");
  if (!append) tbody.replaceChildren();
  if (!records.length && !append) {
    const row = tbody.insertRow();
    const cell = row.insertCell();
    cell.colSpan = 7;
    cell.className = "empty-transactions";
    cell.textContent = "Aucune opération associée à ce portefeuille.";
    return;
  }
  for (const record of records) {
    const row = tbody.insertRow();
    addCell(row, formatDate(record.timestamp));
    addCell(row, record.direction === "outgoing"
      ? "Sortante"
      : record.direction === "incoming" ? "Entrante" : "Auto-transfert");
    addCell(row, transactionLabels[record.transaction?.operation] ?? "Opération");
    addCell(row, record.counterparty);
    addCell(row, `${record.transaction?.amount ?? "—"} ${record.transaction?.currency ?? ""}`.trim());
    addCell(row, record.status === "confirmed" ? "Confirmée" : "En attente");
    const detailsCell = row.insertCell();
    const details = document.createElement("button");
    details.type = "button";
    details.className = "personal-history-more";
    details.textContent = "Détails";
    details.dataset.txid = record.txid;
    detailsCell.append(details);
  }
}

async function loadHistory(cursor = null, append = false) {
  const params = new URLSearchParams({ limit: "20" });
  if (cursor !== null) params.set("cursor", cursor);
  const result = await fetchJson(`/api/me/transactions?${params}`);
  renderHistory(result.transactions, append);
  nextHistoryCursor = result.next_cursor;
  document.querySelector("#history-more").hidden = !nextHistoryCursor;
}

async function loadUserData() {
  const summary = await fetchJson("/api/me/summary");
  const balance = Number(summary.balances?.EUR ?? "0").toLocaleString("fr-FR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  document.querySelector("#user-balance").textContent = balance;
  document.querySelector("#user-tx-count").textContent = String(summary.transaction_count);
  document.querySelector("#user-pending-count").textContent = String(summary.pending_count);
  document.querySelector("#user-tx-status").textContent =
    `${summary.confirmed_count} confirmée${summary.confirmed_count === 1 ? "" : "s"}`;
  document.querySelector("#history-count").textContent =
    `${summary.transaction_count} opération${summary.transaction_count === 1 ? "" : "s"}`;
  await loadHistory();
}

async function unlockExistingWallet() {
  let password = await requestUnlockPassword();
  if (!password) return false;
  try {
    await verifyAccountPassword(password);
    const wallet = await restoreLocalWallet(password);
    if (!wallet) {
      setFeedback("Aucun coffre local trouvé. Restaurez votre fichier de sauvegarde.", true);
      return false;
    }
    if (wallet.address !== user.wallet_address) {
      throw new Error("Le portefeuille local ne correspond pas au compte connecté.");
    }
    activeWallet = wallet;
    displayWallet();
    setFeedback("Portefeuille déverrouillé localement.");
    return true;
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Impossible de déverrouiller le portefeuille.", true);
    return false;
  } finally {
    password = "";
    unlockForm.elements.password.value = "";
  }
}

async function downloadEncryptedBackup() {
  if (!activeWallet) throw new Error("Déverrouillez d’abord votre portefeuille.");
  let password = await requestBackupPassword("export");
  if (!password) return;
  try {
    const contents = await encryptBackup(activeWallet, password);
    password = "";
    const blob = new Blob([contents], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `strate-wallet-${activeWallet.address.slice(0, 12)}.encrypted.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
    showToast("Sauvegarde chiffrée téléchargée.");
  } finally {
    password = "";
  }
}

async function importWalletFile(file) {
  if (file.size > 150000) throw new Error("Le fichier de sauvegarde dépasse la taille autorisée.");
  const parsed = JSON.parse(await file.text());
  let backupPassword = "";
  try {
    if (parsed?.format === backupFormat) {
      backupPassword = await requestBackupPassword("restore") ?? "";
      if (!backupPassword) return;
    }
    const wallet = await readBackup(parsed, backupPassword);
    backupPassword = "";
    if (user.wallet_address && user.wallet_address !== wallet.address) {
      throw new Error("Ce compte est déjà associé à un autre portefeuille.");
    }
    let accountPassword = await requestUnlockPassword();
    if (!accountPassword) return;
    try {
      await verifyAccountPassword(accountPassword);
      if (!user.wallet_verified) await associateWallet(wallet);
      const localRecord = await encryptLocalWallet(wallet, accountPassword);
      accountPassword = "";
      localStorage.setItem(walletStorageKey(user.email), JSON.stringify(localRecord));
      activeWallet = wallet;
      displayWallet();
      await loadUserData();
      setFeedback("Portefeuille restauré et associé au compte.");
    } finally {
      accountPassword = "";
      unlockForm.elements.password.value = "";
    }
  } finally {
    backupPassword = "";
  }
}

async function createAndAssociateWallet() {
  if (user.wallet_address) throw new Error("Un portefeuille est déjà associé à ce compte.");
  let password = await requestUnlockPassword();
  if (!password) return;
  try {
    await verifyAccountPassword(password);
    const wallet = await createWallet();
    await associateWallet(wallet);
    const localRecord = await encryptLocalWallet(wallet, password);
    password = "";
    localStorage.setItem(walletStorageKey(user.email), JSON.stringify(localRecord));
    activeWallet = wallet;
    displayWallet();
    await downloadEncryptedBackup();
    await loadUserData();
    setFeedback("Portefeuille créé et associé à votre compte.");
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Impossible de créer le portefeuille.", true);
  } finally {
    password = "";
    unlockForm.elements.password.value = "";
  }
}

async function submitSignedTransaction(transaction) {
  if (!activeWallet || !user) throw new Error("Déverrouillez votre portefeuille avant de signer.");
  const prepared = await fetchJson("/api/transactions/prepare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...transaction,
      sender: activeWallet.address,
      public_key: activeWallet.public_key,
    }),
  });
  const privateKey = await crypto.subtle.importKey(
    "jwk",
    activeWallet.private_jwk,
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign"]
  );
  const signature = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" },
    privateKey,
    new TextEncoder().encode(prepared.message)
  );
  const signatureHex = Array.from(new Uint8Array(signature), (byte) => byte.toString(16).padStart(2, "0")).join("");
  return fetchJson("/api/me/transactions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...prepared.transaction,
      public_key: activeWallet.public_key,
      signature: signatureHex,
    }),
  });
}

document.querySelector("#copy-wallet").addEventListener("click", async () => {
  if (!user?.wallet_address) return;
  try {
    await navigator.clipboard.writeText(user.wallet_address);
    showToast("Adresse du portefeuille copiée.");
  } catch {
    setFeedback("La copie est indisponible dans ce contexte.", true);
  }
});

document.querySelector("#unlock-wallet").addEventListener("click", () => {
  void unlockExistingWallet();
});
document.querySelector("#create-wallet").addEventListener("click", async () => {
  const button = document.querySelector("#create-wallet");
  button.disabled = true;
  try {
    await createAndAssociateWallet();
  } finally {
    displayWallet();
  }
});
document.querySelector("#export-wallet").addEventListener("click", async () => {
  try {
    await downloadEncryptedBackup();
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Impossible de chiffrer la sauvegarde.", true);
  }
});
document.querySelector("#wallet-import").addEventListener("change", async (event) => {
  const input = event.currentTarget;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  try {
    await importWalletFile(file);
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Fichier de portefeuille invalide.", true);
  }
});

document.querySelector("#send-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!activeWallet) {
    showToast("Déverrouillez votre portefeuille avant d’envoyer des fonds.");
    return;
  }
  const form = event.currentTarget;
  const submit = document.querySelector("#send-submit");
  submit.disabled = true;
  try {
    const data = new FormData(form);
    await submitSignedTransaction({
      receiver: String(data.get("receiver")).trim(),
      amount: Number(data.get("amount")),
      currency: String(data.get("currency")).trim(),
      operation: String(data.get("operation")),
    });
    form.reset();
    form.elements.currency.value = "EUR";
    await loadUserData();
    showToast("Transaction signée et ajoutée à la mempool.");
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Impossible d’envoyer la transaction.", true);
  } finally {
    submit.disabled = !activeWallet;
  }
});

document.querySelector("#faucet-credit").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await submitSignedTransaction({
      receiver: activeWallet.address,
      amount: 100,
      currency: "EUR",
      operation: "faucet",
    });
    await loadUserData();
    showToast("Crédit de démonstration ajouté à la mempool.");
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Impossible de créditer le portefeuille.", true);
  } finally {
    button.disabled = !activeWallet;
  }
});

document.querySelector("#history-more").addEventListener("click", async (event) => {
  if (!nextHistoryCursor) return;
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await loadHistory(nextHistoryCursor, true);
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Historique indisponible.", true);
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#history-rows").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-txid]");
  if (!button) return;
  try {
    const result = await fetchJson(`/api/me/transactions/${encodeURIComponent(button.dataset.txid)}`);
    const record = result.transaction;
    const fields = [
      ["Identifiant", record.txid],
      ["État", record.status === "confirmed" ? "Confirmée" : "En attente"],
      ["Date", formatDate(record.timestamp)],
      ["Bloc", record.block_index ?? "En attente de minage"],
      ["Hash du bloc", record.block_hash ?? "—"],
      ["Sens", record.direction === "outgoing" ? "Sortante" : record.direction === "incoming" ? "Entrante" : "Auto-transfert"],
      ["Type", transactionLabels[record.transaction.operation] ?? "Opération"],
      ["Expéditeur", record.transaction.sender],
      ["Destinataire", record.transaction.receiver],
      ["Montant", `${record.transaction.amount} ${record.transaction.currency}`],
    ];
    const details = document.querySelector("#transaction-details");
    details.replaceChildren(...fields.flatMap(([label, value]) => {
      const term = document.createElement("dt");
      term.textContent = label;
      const description = document.createElement("dd");
      description.textContent = String(value ?? "—");
      return [term, description];
    }));
    document.querySelector("#transaction-details-dialog").showModal();
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Détails indisponibles.", true);
  }
});

async function initializeUserSpace() {
  await window.StrateAuth.ready;
  user = window.StrateAuth.user;
  if (!user) {
    location.replace("/explorer?login=1&next=/user");
    return;
  }
  document.querySelector("#user-account-email").textContent = user.email;
  displayWallet();
  if (!user.wallet_address || !user.wallet_verified) {
    document.querySelector("#user-balance").textContent = "—";
    document.querySelector("#user-tx-count").textContent = "0";
    document.querySelector("#user-pending-count").textContent = "0";
    document.querySelector("#history-count").textContent = "0 opération";
    document.querySelector("#history-rows").replaceChildren();
    const row = document.querySelector("#history-rows").insertRow();
    const cell = row.insertCell();
    cell.colSpan = 7;
    cell.textContent = "Associez ou restaurez un portefeuille pour afficher votre historique.";
    document.querySelector("#history-note").textContent = "Aucun portefeuille vérifié n’est associé à ce compte.";
    setFeedback("Créez ou restaurez un portefeuille pour consulter vos données personnelles.");
    return;
  }
  try {
    await loadUserData();
    setFeedback(user.wallet_verified
      ? "Les données affichées proviennent du portefeuille vérifié de votre session."
      : "Associez ou restaurez un portefeuille pour consulter votre solde et votre historique.");
  } catch (error) {
    setFeedback(error instanceof Error ? error.message : "Données personnelles indisponibles.", true);
  }
}

void initializeUserSpace().catch((error) => {
  setFeedback(error instanceof Error ? error.message : "Espace personnel indisponible.", true);
});
