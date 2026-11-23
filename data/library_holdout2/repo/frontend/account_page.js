// Online account page: current loans and renew buttons.
const MAX_LOANS = 10;
const RENEWALS_ALLOWED = 2;

function loanSummary(loans) {
  return `You have ${loans.length} of ${MAX_LOANS} items on loan.`;
}

function renewalsLeft(loan) {
  return Math.max(0, RENEWALS_ALLOWED - loan.renewals);
}

function renderLoanRow(loan) {
  const left = renewalsLeft(loan);
  const button = left > 0
    ? `<button type="button" data-barcode="${loan.barcode}">Renew (${left} left)</button>`
    : `<span>No renewals left</span>`;
  return `<tr><td>${loan.titleId}</td><td>${loan.dueDate}</td><td>${button}</td></tr>`;
}

async function renew(barcode) {
  const response = await fetch(`/api/loans/${barcode}/renew`, { method: "POST" });
  if (response.status === 409) {
    return { ok: false, message: "This item cannot be renewed right now." };
  }
  const loan = await response.json();
  return { ok: true, message: `Renewed until ${loan.dueDate}.` };
}

export { loanSummary, renewalsLeft, renderLoanRow, renew };
