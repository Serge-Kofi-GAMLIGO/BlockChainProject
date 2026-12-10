async function loadUsers() {
  const result = await window.StrateAdmin.json("/api/admin/users");
  window.StrateAdmin.renderUsers(
    document.querySelector("#admin-user-rows"),
    window.StrateAdmin.requireArray(result, "users"),
    document.querySelector("#admin-user-count")
  );
  window.StrateAdmin.showMessage("Liste des comptes actualisée.");
}

document.querySelector("#admin-refresh").addEventListener("click", () => {
  void window.StrateAdmin.run(loadUsers);
});

void window.StrateAdmin.run(loadUsers);
