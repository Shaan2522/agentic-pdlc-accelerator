// Patient portal: "Request a refill" form.
// Disables the submit button until the patient is inside the refill window, so they do not
// receive a server-side refusal for asking too early.

const EARLIEST_REQUEST_DAYS = 10; // days before the current supply runs out

function daysUntil(isoDate, today = new Date()) {
  const end = new Date(isoDate + "T00:00:00");
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((end - start) / 86400000);
}

export function refillWindowState(supplyEndsOn, today) {
  const remaining = daysUntil(supplyEndsOn, today);
  if (remaining > EARLIEST_REQUEST_DAYS) {
    return {
      canSubmit: false,
      hint: `You can request your refill up to ${EARLIEST_REQUEST_DAYS} days before you run out.`,
    };
  }
  return { canSubmit: true, hint: "" };
}

export function bindRefillForm(form, prescription) {
  const submit = form.querySelector("button[type=submit]");
  const hint = form.querySelector("[data-refill-hint]");
  const state = refillWindowState(prescription.supplyEndsOn);
  submit.disabled = !state.canSubmit;
  hint.textContent = state.hint;
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const dob = form.elements.dateOfBirth.value;
    fetch(`/prescriptions/${encodeURIComponent(prescription.rxNumber)}/refills`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dateOfBirth: dob }),
    }).then((response) => response.json().then((body) => form.dispatchEvent(
      new CustomEvent("refill-result", { detail: { status: response.status, body } }))));
  });
}
