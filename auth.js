const accountButton = document.querySelector("#account-button");
const accountButtonLabel = accountButton.querySelector("[data-account-label]");
const accountDialog = document.createElement("dialog");
accountDialog.className = "account-dialog";
accountDialog.setAttribute("aria-labelledby", "auth-dialog-title");
accountDialog.innerHTML = `
  <form id="auth-form">
    <span class="eyebrow">COMPTE STRATE</span>
    <h2 id="auth-dialog-title">Connexion</h2>
    <p id="auth-dialog-copy">Connectez-vous pour accéder à votre espace.</p>
    <label>Adresse e-mail<input name="email" type="email" autocomplete="email" maxlength="254" required></label>
    <label>Mot de passe<input name="password" type="password" autocomplete="current-password" minlength="10" required></label>
    <p class="account-error" id="auth-error" role="alert"></p>
    <button class="new-transaction-button" id="auth-submit" type="submit">Se connecter</button>
    <button class="account-mode-toggle" id="auth-mode-toggle" type="button">Créer un compte</button>
    <button class="account-mode-toggle" id="auth-cancel" type="button">Annuler</button>
  </form>`;
document.body.append(accountDialog);

const authForm = accountDialog.querySelector("#auth-form");
const authError = accountDialog.querySelector("#auth-error");
let authenticatedUser = null;
let authMode = "login";

function setAccountButtonLabel(label) {
  if (accountButtonLabel) accountButtonLabel.textContent = label;
  else accountButton.textContent = label;
}

function destinationAfterAuth(user) {
  const requested = new URLSearchParams(location.search).get("next");
  return window.StrateAuthNavigation.destinationFor(user, requested);
}

function updateNavigation(user) {
  authenticatedUser = user;
  document.querySelectorAll('[data-auth-role="user"]').forEach((link) => {
    link.hidden = !user;
  });
  document.querySelectorAll('[data-auth-role="admin"]').forEach((link) => {
    link.hidden = user?.role !== "admin";
  });
  setAccountButtonLabel(user ? "Déconnexion" : "Connexion");
  accountButton.setAttribute(
    "aria-label",
    user ? "Déconnexion du compte" : "Ouvrir la connexion"
  );
  document.dispatchEvent(new CustomEvent("strate:auth", { detail: { user } }));
}

function setAuthMode(mode) {
  authMode = mode;
  const registering = mode === "register";
  accountDialog.querySelector("#auth-dialog-title").textContent =
    registering ? "Créer un compte" : "Connexion";
  accountDialog.querySelector("#auth-dialog-copy").textContent =
    registering
      ? "Créez un compte pour accéder à votre espace STRATE."
      : "Connectez-vous pour accéder à votre espace.";
  accountDialog.querySelector("#auth-submit").textContent =
    registering ? "Créer mon compte" : "Se connecter";
  accountDialog.querySelector("#auth-mode-toggle").textContent =
    registering ? "J’ai déjà un compte" : "Créer un compte";
  authForm.elements.password.autocomplete = registering
    ? "new-password"
    : "current-password";
  authError.textContent = "";
}

async function loadAuthenticatedUser() {
  const response = await fetch("/api/auth/me", { cache: "no-store" });
  if (!response.ok) throw new Error("Impossible de vérifier la session.");
  const result = await response.json();
  updateNavigation(result.user ?? null);
}

accountButton.addEventListener("click", async () => {
  if (!authenticatedUser) {
    setAuthMode("login");
    accountDialog.showModal();
    return;
  }
  accountButton.disabled = true;
  try {
    const response = await fetch("/api/auth/logout", { method: "POST" });
    if (!response.ok) throw new Error("La déconnexion n’a pas pu être confirmée.");
    location.assign("/explorer");
  } catch (error) {
    authError.textContent = error instanceof Error ? error.message : "Déconnexion impossible.";
  } finally {
    accountButton.disabled = false;
  }
});

accountDialog.querySelector("#auth-mode-toggle").addEventListener("click", () => {
  setAuthMode(authMode === "login" ? "register" : "login");
});
accountDialog.querySelector("#auth-cancel").addEventListener("click", () => {
  accountDialog.close();
});
authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = accountDialog.querySelector("#auth-submit");
  const email = authForm.elements.email.value.trim();
  const password = authForm.elements.password.value;
  submit.disabled = true;
  authError.textContent = "";
  try {
    const response = await fetch(`/api/auth/${authMode}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error ?? "Authentification impossible.");
    authForm.elements.password.value = "";
    updateNavigation(result.user);
    accountDialog.close();
    location.assign(destinationAfterAuth(result.user));
  } catch (error) {
    authError.textContent =
      error instanceof Error ? error.message : "Authentification impossible.";
  } finally {
    authForm.elements.password.value = "";
    submit.disabled = false;
  }
});

const themeToggle = document.querySelector("#theme-toggle");
const themeColor = document.querySelector('meta[name="theme-color"]');
function updateThemeControl() {
  const dark = document.documentElement.dataset.theme === "dark";
  themeToggle.setAttribute("aria-pressed", String(dark));
  themeToggle.setAttribute("aria-label", `Activer le thème ${dark ? "clair" : "sombre"}`);
  themeToggle.title = `Activer le thème ${dark ? "clair" : "sombre"}`;
  themeColor.content = dark ? "#18191d" : "#ffffff";
}
updateThemeControl();
themeToggle.addEventListener("click", () => {
  const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = nextTheme;
  updateThemeControl();
  try {
    localStorage.setItem("strate-theme", nextTheme);
  } catch {
    // Theme changes still apply for the current page when storage is unavailable.
  }
});

window.StrateAuth = {
  ready: loadAuthenticatedUser(),
  get user() {
    return authenticatedUser;
  },
};

const query = new URLSearchParams(location.search);
if (query.get("login") === "1") {
  window.StrateAuth.ready.then(() => {
    if (authenticatedUser) {
      location.replace(destinationAfterAuth(authenticatedUser));
      return;
    }
    setAuthMode("login");
    accountDialog.showModal();
  }).catch((error) => {
    authError.textContent = error instanceof Error ? error.message : "Connexion indisponible.";
    accountDialog.showModal();
  });
}
