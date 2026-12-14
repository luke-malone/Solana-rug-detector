// Popup for the Solana Rug Detector extension.
// It only talks to our own FastAPI backend, so no API keys ever live in the extension.

const API_URL = "http://localhost:8000";

// Pages where the token's mint address is in the URL
const URL_PATTERNS = [
  /solscan\.io\/token\/([1-9A-HJ-NP-Za-km-z]{32,44})/,
  /birdeye\.so\/token\/([1-9A-HJ-NP-Za-km-z]{32,44})/,
  /pump\.fun\/coin\/([1-9A-HJ-NP-Za-km-z]{32,44})/,
  /rugcheck\.xyz\/tokens\/([1-9A-HJ-NP-Za-km-z]{32,44})/,
];

const $ = (id) => document.getElementById(id);

function mintFromUrl(url) {
  for (const pattern of URL_PATTERNS) {
    const match = url.match(pattern);
    if (match) return match[1];
  }
  return null;
}

function showError(message) {
  $("result").hidden = true;
  $("error").hidden = false;
  $("error").className = "error";
  $("error").textContent = message;
}

// Everything is added with textContent so data from the API can't inject HTML
function render(data) {
  $("error").hidden = true;
  $("result").hidden = false;
  $("score").textContent = Math.round(data.score);
  $("band").textContent = data.allowlisted_as ? `allowlisted: ${data.allowlisted_as}` : data.band;
  $("band").className = `band ${data.band}`;
  $("confidence").textContent = `Confidence: ${Math.round(data.confidence * 100)}% of checks available`;

  $("warnings").replaceChildren(
    ...data.floors_applied.map((reason) => {
      const li = document.createElement("li");
      li.textContent = reason;
      return li;
    })
  );

  renderContext(data.context || {});

  $("features").replaceChildren(
    ...data.contributions.map((c) => {
      const row = document.createElement("tr");
      const name = document.createElement("td");
      const value = document.createElement("td");
      const label = document.createElement("div");
      const detail = document.createElement("div");
      label.textContent = c.feature.replaceAll("_", " ");
      detail.textContent = c.detail;
      detail.className = "detail";
      name.append(label, detail);
      value.className = "num";
      value.textContent = c.indicator === null ? "unknown" : `${Math.round(c.indicator)} / 100`;
      if (c.indicator !== null && c.indicator >= 65) value.classList.add("risky");
      row.append(name, value);
      return row;
    })
  );
}

const CONTEXT_LABELS = {
  venue: "Where it trades",
  bonding_curve_progress_pct: "Bonding curve",
  curve_sol: "SOL in curve",
  creator: "Creator",
  launch_time: "Launched",
};

function formatContext(key, value) {
  if (key === "bonding_curve_progress_pct") return `${value}% to graduation`;
  if (key === "creator") return `${value.slice(0, 4)}…${value.slice(-4)}`;
  if (key === "launch_time") return new Date(value).toLocaleString();
  return String(value);
}

function renderContext(context) {
  const rows = [];
  for (const [key, label] of Object.entries(CONTEXT_LABELS)) {
    if (context[key] === undefined || context[key] === null) continue;
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = formatContext(key, context[key]);
    if (key === "creator") dd.title = context[key];
    rows.push(dt, dd);
  }
  $("context").replaceChildren(...rows);
}

async function check(mint) {
  $("error").hidden = false;
  $("error").className = "muted";
  $("error").textContent = "Checking… the first check of a new token can take up to ~30 seconds.";
  try {
    const response = await fetch(`${API_URL}/score/${encodeURIComponent(mint)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Something went wrong");
    render(data);
  } catch (err) {
    showError(err.message === "Failed to fetch" ? "Can't reach the backend – is it running on localhost:8000?" : err.message);
  }
}

$("form").addEventListener("submit", (event) => {
  event.preventDefault();
  const mint = $("mint").value.trim();
  if (mint) check(mint);
});

// If the current tab is a token page, fill in the address and check it straight away
chrome.tabs.query({ active: true, currentWindow: true }, ([tab]) => {
  const mint = tab && tab.url ? mintFromUrl(tab.url) : null;
  if (mint) {
    $("mint").value = mint;
    check(mint);
  }
});
