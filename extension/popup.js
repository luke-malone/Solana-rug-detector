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

  $("features").replaceChildren(
    ...data.contributions.map((c) => {
      const row = document.createElement("tr");
      const name = document.createElement("td");
      const value = document.createElement("td");
      name.textContent = c.feature.replaceAll("_", " ");
      name.title = c.detail;
      value.className = "num";
      value.textContent = c.indicator === null ? "unknown" : `${Math.round(c.indicator)} / 100`;
      row.append(name, value);
      return row;
    })
  );
}

async function check(mint) {
  $("score").textContent = "…";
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
