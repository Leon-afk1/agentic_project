// Catalog text is untrusted: it is only ever inserted with textContent.
"use strict";

const PREVIEW_CHARS = 700;
const $ = (id) => document.getElementById(id);

let item = null;
let busy = false;
let expanded = false;

function remember(key, value) {
  try { localStorage.setItem(key, value); } catch (error) { /* private window */ }
}

function recall(key) {
  try { return localStorage.getItem(key); } catch (error) { return null; }
}

function applyPreferences() {
  const theme = recall("theme");
  if (theme) document.documentElement.dataset.theme = theme;
  const size = Number(recall("size")) || 18;
  document.documentElement.style.fontSize = `${size}px`;
}

function changeSize(step) {
  const current = parseFloat(getComputedStyle(document.documentElement).fontSize);
  const size = Math.min(26, Math.max(14, current + step));
  document.documentElement.style.fontSize = `${size}px`;
  remember("size", String(size));
}

function toggleTheme() {
  const root = document.documentElement;
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : window.matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  remember("theme", root.dataset.theme);
}

function showDescription() {
  const text = item.description || "(pas de description)";
  const long = text.length > PREVIEW_CHARS;
  $("description").textContent =
    long && !expanded ? `${text.slice(0, PREVIEW_CHARS)}…` : text;
  $("more").hidden = !long;
  $("more").textContent = expanded ? "Réduire (M)" : "Voir toute la description (M)";
}

function render(state) {
  const share = state.total ? (100 * state.graded) / state.total : 100;
  $("bar-fill").style.width = `${share}%`;
  const skipped = state.skipped ? ` · ${state.skipped} passée(s)` : "";
  $("progress-text").textContent =
    `${state.graded} / ${state.total} notées · ${state.graded_this_session} cette session${skipped}`;

  item = state.item;
  expanded = false;
  $("work").hidden = !item;
  $("done").hidden = Boolean(item);
  $("actions").hidden = false;
  document.querySelectorAll(".grade, #skip").forEach((button) => { button.hidden = !item; });
  $("undo").disabled = !state.can_undo;
  if (!item) {
    $("done-text").textContent = state.skipped
      ? "Il reste des fiches passées : relance la page de jugement pour les revoir."
      : "Tout est noté pour ce jeu. Tu peux arrêter le serveur (Ctrl+C dans le terminal).";
    return;
  }
  $("question-id").textContent = item.question_id;
  $("question-position").textContent =
    `${item.question_graded + 1} sur ${item.question_total} pour cette question`;
  $("question").textContent = item.question;
  $("title").textContent = item.title;
  $("organizations").textContent = item.organizations.join(", ") || "-";
  $("dates").textContent = item.dates.join(", ") || "-";
  $("formats").textContent = item.formats.join(", ") || "-";
  $("link").href = item.url;
  showDescription();
  window.scrollTo(0, 0);
}

function fail(message) {
  $("error").textContent = message;
  $("error").hidden = false;
}

async function call(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `erreur ${response.status}`);
  return data;
}

async function act(path, body) {
  if (busy) return; // one grade at a time: no double click, no key repeat
  busy = true;
  try {
    $("error").hidden = true;
    render(await call(path, body));
  } catch (error) {
    fail(`Non enregistré : ${error.message}. La page a été rechargée.`);
    try { render(await call("/api/state")); } catch (again) { fail("Serveur injoignable."); }
  } finally {
    busy = false;
  }
}

function grade(value) {
  if (!item) return;
  act("/api/grade", { question_id: item.question_id, uuid: item.uuid, grade: value });
}

function skip() {
  if (item) act("/api/skip", { question_id: item.question_id, uuid: item.uuid });
}

function undo() {
  if (!$("undo").disabled) act("/api/undo", {});
}

function toggleMore() {
  if (!item || $("more").hidden) return;
  expanded = !expanded;
  showDescription();
}

applyPreferences();
document.querySelectorAll(".grade").forEach((button) => {
  button.addEventListener("click", () => grade(Number(button.dataset.grade)));
});
$("undo").addEventListener("click", undo);
$("skip").addEventListener("click", skip);
$("more").addEventListener("click", toggleMore);
$("smaller").addEventListener("click", () => changeSize(-1));
$("bigger").addEventListener("click", () => changeSize(1));
$("theme").addEventListener("click", toggleTheme);
document.addEventListener("keydown", (event) => {
  if (event.repeat || event.ctrlKey || event.metaKey || event.altKey) return;
  const key = event.key.toLowerCase();
  // On an AZERTY keyboard the digit row gives these characters without Shift.
  const digits = { "0": 0, "1": 1, "2": 2, "à": 0, "&": 1, "é": 2 };
  if (key in digits) grade(digits[key]);
  else if (key === "u") undo();
  else if (key === "s") skip();
  else if (key === "m") toggleMore();
});
act("/api/state");
