const els = {
  button: document.querySelector("#scan-button"),
  status: document.querySelector("#status"),
  scannedAt: document.querySelector("#scanned-at"),
  error: document.querySelector("#error"),
  trend: document.querySelector("#trend"),
  trendCopy: document.querySelector("#trend-copy"),
  score: document.querySelector("#score"),
  scoreRing: document.querySelector("#score-ring"),
  markets: document.querySelector("#markets"),
  topics: document.querySelector("#topics"),
  articles: document.querySelector("#articles"),
  disclaimer: document.querySelector("#disclaimer"),
  companyForm: document.querySelector("#company-form"),
  companyCode: document.querySelector("#company-code"),
  companyButton: document.querySelector("#company-button"),
  companyError: document.querySelector("#company-error"),
  companyLoading: document.querySelector("#company-loading"),
  companyDetail: document.querySelector("#company-detail"),
  companyName: document.querySelector("#company-name"),
  companyCodeLabel: document.querySelector("#company-code-label"),
  companyPrice: document.querySelector("#company-price"),
  companyChange: document.querySelector("#company-change"),
  companyRatios: document.querySelector("#company-ratios"),
  companyAbout: document.querySelector("#company-about"),
  companyPros: document.querySelector("#company-pros"),
  companyCons: document.querySelector("#company-cons"),
  companyQuarterly: document.querySelector("#company-quarterly"),
  companyPeers: document.querySelector("#company-peers"),
  companySource: document.querySelector("#company-source"),
  chatMessages: document.querySelector("#chat-messages"),
  chatSuggestions: document.querySelector("#chat-suggestions"),
  chatForm: document.querySelector("#chat-form"),
  chatQuestion: document.querySelector("#chat-question")
};

let activeCompanyCode = "";

function formatNumber(value) {
  return Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

function renderMarkets(markets) {
  els.markets.innerHTML = markets.map((market) => {
    if (market.error) {
      return `<article class="card"><p class="market-name">${market.name}</p>
        <p class="market-change down">Unavailable</p>
        <p class="market-source">${market.error}</p></article>`;
    }
    const direction = market.direction === "up" ? "up" : "down";
    const sign = market.changePercent >= 0 ? "+" : "";
    return `<article class="card">
      <p class="market-name">${market.name} · ${market.symbol}</p>
      <p class="market-price">${formatNumber(market.price)}</p>
      <p class="market-change ${direction}">${sign}${market.changePercent}% (${sign}${formatNumber(market.change)})</p>
      <p class="market-source">${market.source} · latest available close</p>
    </article>`;
  }).join("");
}

function renderTopics(topics) {
  if (!topics.length) {
    els.topics.innerHTML = '<p class="empty">No topic signals were returned.</p>';
    return;
  }
  els.topics.innerHTML = topics.map((topic) => {
    const className = topic.direction === "bullish" ? "up" : topic.direction === "bearish" ? "down" : "neutral";
    const sign = topic.sentiment > 0 ? "+" : "";
    return `<div class="topic">
      <span class="topic-name">${topic.topic}</span>
      <span class="topic-score ${className}">${sign}${topic.sentiment} · ${topic.direction}</span>
    </div>`;
  }).join("");
}

function renderArticles(articles) {
  if (!articles.length) {
    els.articles.innerHTML = '<p class="empty">No headlines were returned.</p>';
    return;
  }
  els.articles.innerHTML = articles.map((article) => `
    <div class="article">
      <a href="${article.url}" target="_blank" rel="noopener noreferrer">${article.title}</a>
      <div class="article-meta">${article.source} · ${article.topic} · ${article.published}</div>
    </div>
  `).join("");
}

function render(data) {
  const trendClass = data.trend.toLowerCase();
  els.trend.textContent = data.trend;
  els.trend.className = trendClass;
  els.score.textContent = data.score;
  els.scoreRing.style.borderColor = data.score > 15 ? "var(--green)" : data.score < -15 ? "var(--red)" : "var(--amber)";
  els.trendCopy.textContent = data.trend === "Bullish"
    ? "Positive index movement and news sentiment currently dominate."
    : data.trend === "Bearish"
      ? "Negative index movement and news sentiment currently dominate."
      : "Signals are mixed; no strong directional bias is visible.";
  els.scannedAt.textContent = `Scanned ${new Date(data.scannedAt).toLocaleString("en-IN")}`;
  els.disclaimer.textContent = data.disclaimer;
  renderMarkets(data.markets);
  renderTopics(data.topics);
  renderArticles(data.articles);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function renderTable(table) {
  if (!table || !table.headers || !table.rows) {
    return '<p class="empty">No table data was returned.</p>';
  }
  const headers = table.headers.map((header) => `<th>${escapeHtml(header)}</th>`).join("");
  const rows = table.rows.map((row) => `
    <tr>
      <td>${escapeHtml(row.label)}</td>
      ${row.values.map((value) => `<td>${escapeHtml(value)}</td>`).join("")}
    </tr>
  `).join("");
  return `<table><thead><tr>${headers}</tr></thead><tbody>${rows}</tbody></table>`;
}

function renderCompany(company) {
  activeCompanyCode = company.code;
  els.companyName.textContent = company.name || company.code;
  els.companyCodeLabel.textContent = company.code;
  els.companyPrice.textContent = company.price ? `₹ ${company.price}` : "--";
  els.companyChange.textContent = company.change || "";
  els.companyChange.className = company.change?.startsWith("-") ? "down" : "up";
  els.companyAbout.textContent = company.about || "No company profile summary was returned.";
  els.companySource.href = company.sourceUrl;
  els.companyRatios.innerHTML = company.ratios.slice(0, 8).map((ratio) => `
    <div class="ratio">
      <span>${escapeHtml(ratio.name)}</span>
      <strong>${escapeHtml(ratio.value)}</strong>
    </div>
  `).join("");
  els.companyPros.innerHTML = company.pros.length
    ? company.pros.map((item) => `<li>${escapeHtml(item)}</li>`).join("")
    : "<li>No pros were returned.</li>";
  els.companyCons.innerHTML = company.cons.length
    ? company.cons.map((item) => `<li>${escapeHtml(item)}</li>`).join("")
    : "<li>No cons were returned.</li>";
  els.companyQuarterly.innerHTML = renderTable(company.quarterly);
  els.companyPeers.innerHTML = renderTable(company.peers);
  els.companyDetail.hidden = false;
  els.chatMessages.innerHTML = '<div class="chat-message assistant">What would you like to understand about this company?</div>';
  renderSuggestions([
    "Why did margins change?",
    "Is the company debt free?",
    "How does it compare with peers?",
    "What are the main risks?"
  ]);
}

function renderSuggestions(suggestions) {
  els.chatSuggestions.innerHTML = suggestions.map((question) =>
    `<button type="button" data-question="${escapeHtml(question)}">${escapeHtml(question)}</button>`
  ).join("");
}

async function loadCompany(code) {
  els.companyButton.disabled = true;
  els.companyLoading.hidden = false;
  els.companyError.hidden = true;
  els.companyDetail.hidden = true;

  try {
    const response = await fetch(`/api/company?code=${encodeURIComponent(code)}`, { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || data.error || "Company lookup failed");
    }
    renderCompany(data);
  }
  catch (error) {
    els.companyError.textContent = `Company lookup failed: ${error.message}`;
    els.companyError.hidden = false;
  }
  finally {
    els.companyButton.disabled = false;
    els.companyLoading.hidden = true;
  }
}

async function askCompany(question) {
  const trimmed = question.trim();
  if (!trimmed || !activeCompanyCode) {
    return;
  }

  els.chatMessages.insertAdjacentHTML("beforeend", `<div class="chat-message user">${escapeHtml(trimmed)}</div>`);
  els.chatMessages.insertAdjacentHTML("beforeend", '<div class="chat-message assistant pending">Researching...</div>');
  els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
  els.chatQuestion.value = "";

  try {
    const response = await fetch("/api/company/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: activeCompanyCode, question: trimmed })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || data.error || "Question failed");
    }
    const pending = els.chatMessages.querySelector(".pending");
    pending.classList.remove("pending");
    pending.innerHTML = `${escapeHtml(data.answer)}<small>Sources: ${data.sources.map(escapeHtml).join(", ")}</small>`;
    renderSuggestions(data.suggestions || []);
  }
  catch (error) {
    const pending = els.chatMessages.querySelector(".pending");
    pending.classList.remove("pending");
    pending.textContent = `Could not answer: ${error.message}`;
  }
  els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
}

async function scan(force = false) {
  els.button.disabled = true;
  els.status.textContent = "Scanning live sources...";
  els.error.hidden = true;

  try {
    const response = await fetch(`/api/scan${force ? "?refresh=1" : ""}`, { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || data.error || "Scan failed");
    }
    render(data);
    els.status.textContent = "Scan complete";
  }
  catch (error) {
    els.error.textContent = `Scan failed: ${error.message}`;
    els.error.hidden = false;
    els.status.textContent = "Scan failed";
  }
  finally {
    els.button.disabled = false;
  }
}

els.button.addEventListener("click", () => scan(true));
els.companyForm.addEventListener("submit", (event) => {
  event.preventDefault();
  loadCompany(els.companyCode.value.trim());
});
els.chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  askCompany(els.chatQuestion.value);
});
els.chatSuggestions.addEventListener("click", (event) => {
  const button = event.target.closest("[data-question]");
  if (button) {
    askCompany(button.dataset.question);
  }
});
scan(false);
loadCompany("ZENSARTECH");
