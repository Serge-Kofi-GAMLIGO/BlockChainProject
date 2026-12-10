(function exposeAuthNavigation(root) {
  const ADMIN_DESTINATIONS = new Set([
    "/admin",
    "/admin/blockchain",
    "/admin/transactions",
    "/admin/mempool",
    "/admin/validation",
    "/admin/nodes",
    "/admin/users",
  ]);

  function destinationFor(user, requested) {
    const isAdminDestination = ADMIN_DESTINATIONS.has(requested);
    const next = ["/user", "/explorer"].includes(requested) || isAdminDestination
      ? requested
      : null;
    if (isAdminDestination && user?.role !== "admin") return "/user";
    return next ?? (user?.role === "admin" ? "/admin" : "/user");
  }

  const navigation = { destinationFor };
  root.StrateAuthNavigation = navigation;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = navigation;
  }
})(globalThis);
