// Status filter: one status at a time; pressing it again shows every source.
document.addEventListener("DOMContentLoaded", () => {
  const buttons = [...document.querySelectorAll(".filter")];
  const cards = [...document.querySelectorAll(".source")];
  for (const button of buttons) button.addEventListener("click", () => {
    const on = button.getAttribute("aria-pressed") !== "true";
    for (const other of buttons) other.setAttribute("aria-pressed", String(on && other === button));
    for (const card of cards) card.hidden = on && card.dataset.status !== button.dataset.filter;
  });
});
