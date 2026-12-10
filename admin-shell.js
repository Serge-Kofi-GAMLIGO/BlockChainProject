const adminShell = document.querySelector(".admin-shell");
const adminMain = adminShell?.querySelector(".admin-main");

if (adminShell && adminMain) {
  const pages = [
    { path: "/admin", label: "Tableau de bord", icon: "chartNoAxesCombined.svg" },
    { path: "/admin/blockchain", label: "Blockchain", icon: "boxes.svg" },
    { path: "/admin/transactions", label: "Transactions", icon: "arrowLeftRight.svg" },
    { path: "/admin/mempool", label: "Mempool", icon: "boxes.svg" },
    { path: "/admin/validation", label: "Validation", icon: "chartNoAxesCombined.svg" },
    { path: "/admin/nodes", label: "Nœuds", icon: "network.svg" },
    { path: "/admin/users", label: "Utilisateurs", icon: "settings2.svg" },
  ];
  const activePath = location.pathname === "/admin.html" ? "/admin" : location.pathname;
  const sidebar = document.createElement("aside");
  sidebar.className = "sidebar admin-sidebar";
  sidebar.setAttribute("aria-label", "Navigation d’administration");
  sidebar.innerHTML = `
    <a class="brand-mark" href="/explorer" aria-label="STRATE, explorateur">
      <img src="/assets/orbit.svg" alt="" />
    </a>
    <nav class="primary-nav">
      ${pages.map(({ path, label, icon }) => `
        <a class="nav-item${activePath === path ? " is-active" : ""}" href="${path}" title="${label}"${activePath === path ? ' aria-current="page"' : ""}>
          <span class="nav-icon"><img src="/assets/${icon}" alt="" /></span>
          <span>${label}</span>
        </a>
      `).join("")}
      <a class="nav-item" href="/explorer" title="Explorateur">
        <span class="nav-icon"><img src="/assets/search.svg" alt="" /></span>
        <span>Explorateur</span>
      </a>
      <a class="nav-item" href="/user" title="Mon espace">
        <span class="nav-icon"><img src="/assets/network.svg" alt="" /></span>
        <span>Mon espace</span>
      </a>
      <button class="nav-item admin-logout" id="account-button" type="button" aria-label="Déconnexion">
        <span class="nav-icon"><img src="/assets/arrowUpRight.svg" alt="" /></span>
        <span data-account-label>Déconnexion</span>
      </button>
    </nav>
    <div class="sidebar-divider"></div>
    <div class="sidebar-foot"><span>v0.1</span><span>ADMIN</span></div>
  `;

  const header = document.createElement("header");
  header.className = "topbar admin-topbar";
  header.innerHTML = `
    <div class="wordmark">STRATE</div>
    <span class="topbar-divider"></span>
    <span class="admin-section-label">${adminMain.dataset.pageTitle ?? "Administration"}</span>
    <div class="topbar-spacer"></div>
    <div class="admin-profile" aria-label="Compte administrateur">
      <span class="admin-profile-badge">ADMIN</span>
      <span class="admin-profile-email" id="admin-profile-email">Chargement du compte…</span>
    </div>
    <button class="theme-toggle" id="theme-toggle" type="button" aria-label="Activer le thème sombre" aria-pressed="false">
      <svg class="theme-icon theme-icon-moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M20.2 15.1A8.5 8.5 0 0 1 8.9 3.8 8.5 8.5 0 1 0 20.2 15.1Z" /></svg>
      <svg class="theme-icon theme-icon-sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42" /></svg>
    </button>
  `;

  adminShell.insertBefore(sidebar, adminMain);
  adminMain.prepend(header);
  document.addEventListener("strate:auth", (event) => {
    const profile = document.querySelector("#admin-profile-email");
    profile.textContent = event.detail.user?.email ?? "Administrateur";
  });
}
