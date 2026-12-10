function addDiagnostic(details, label, value) {
  const term = document.createElement("dt");
  term.textContent = label;
  const description = document.createElement("dd");
  description.textContent = value == null || value === "" ? "—" : String(value);
  details.append(term, description);
}

async function loadValidation() {
  const [summary, state] = await Promise.all([
    window.StrateAdmin.json("/api/explorer/summary"),
    window.StrateAdmin.json("/api/state"),
  ]);
  const errors = window.StrateAdmin.requireArray(state, "errors");
  const isValid = state.valid === true && errors.length === 0;
  const isInvalid = state.valid === false || errors.length > 0;
  const stateLabel = isValid ? "Valide" : isInvalid ? "Invalide" : "Non vérifiée";
  const stateKey = isValid ? "success" : isInvalid ? "error" : "warning";
  document.querySelector("#admin-validation-kpi").textContent = stateLabel;
  document.querySelector("#admin-validation-kpi").dataset.state = stateKey;
  document.querySelector("#admin-checked-block-count").textContent =
    String(summary.block_count);
  document.querySelector("#admin-validation-error-count").textContent =
    String(errors.length);
  const details = document.querySelector("#admin-validation-details");
  details.replaceChildren();
  addDiagnostic(details, "Validité de la chaîne", stateLabel);
  addDiagnostic(details, "Blocs", summary.block_count);
  addDiagnostic(details, "Difficulté", state.difficulty ?? summary.difficulty);
  addDiagnostic(details, "Travail cumulé", state.total_work);
  addDiagnostic(details, "Transactions en attente", state.pending_count);
  const validationState = document.querySelector("#admin-validation-state");
  validationState.textContent = isValid
    ? "CHAÎNE VALIDE"
    : isInvalid ? "INCOHÉRENCE DÉTECTÉE" : "RÉSULTAT INDISPONIBLE";
  validationState.dataset.state = stateKey;
  const errorList = document.querySelector("#admin-validation-errors");
  errorList.replaceChildren();
  if (!errors.length) {
    const item = document.createElement("li");
    item.textContent = isValid
      ? "Aucune erreur de validation signalée."
      : isInvalid
        ? "La chaîne est invalide, mais le serveur ne publie pas le détail des erreurs."
        : "Le serveur ne publie pas de résultat de validation exploitable.";
    errorList.append(item);
  } else {
    for (const error of errors) {
      const item = document.createElement("li");
      item.textContent = String(error);
      errorList.append(item);
    }
  }
  window.StrateAdmin.showMessage("Diagnostic de validation actualisé.");
}

document.querySelector("#admin-refresh").addEventListener("click", () => {
  void window.StrateAdmin.run(loadValidation);
});

void window.StrateAdmin.run(loadValidation);
