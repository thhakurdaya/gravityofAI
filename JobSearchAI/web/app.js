/* JobSearchAI dashboard — vanilla JS, no build step. */
(function () {
  "use strict";

  // ------------------------------------------------------------------ state
  const state = {
    tab: "dashboard",
    overview: null,
    settings: null,
    jobs: { items: [], total: 0, status: "active", q: "", source: "all", sort: "score", selectedId: null },
    detail: null,
    detailTab: "overview",
    detailVersion: null,
    detailDoc: "resume",
    rawDoc: false,
    lastContactSteps: null,
    outreachFilter: { kind: "", status: "" },
    approvals: [],
    followups: [],
    signals: [],
    companies: [],
    activity: [],
    digestResult: null,
    showOutreachBody: {},
    signalsLoaded: false,
    companiesLoaded: false,
  };

  const STATUS_META = {
    new: ["New", "gray"], shortlisted: ["Shortlisted", "blue"], tailored: ["Tailored", "purple"],
    approved: ["Approved", "teal"], sent: ["Sent", "green"], replied: ["Replied", "amber"],
    interview: ["Interview", "blue"], offer: ["Offer", "green"], rejected: ["Rejected", "red"],
    skipped: ["Skipped", "gray"], archived: ["Archived", "gray"],
  };
  const OUTREACH_META = {
    pending: ["Pending approval", "gray"], approved: ["Approved — ready", "teal"], sent: ["Sent", "green"],
    skipped: ["Skipped", "gray"], cancelled: ["Cancelled", "gray"], failed: ["Failed", "red"],
  };
  const ROLE_LABEL = { hiring_manager: "Hiring manager", recruiter: "Recruiter", founder: "Founder", other: "Other" };
  const SOURCE_LABEL = { jd: "from JD", hunter: "Hunter.io", hunter_finder: "Hunter finder", manual: "manual", pattern: "guess" };
  const JOB_BOARD_NAMES = { linkedin: "LinkedIn", wellfound: "Wellfound", indeed: "Indeed" };
  const VERDICT_LABEL = { strong_fit: "Strong fit", good_fit: "Good fit", partial_fit: "Partial fit", weak_fit: "Weak fit" };
  const JOB_FILTERS = [
    ["active", "Active"], ["all", "All"], ["new", "New"], ["tailored", "Tailored"], ["approved", "Approved"],
    ["sent", "Sent"], ["replied", "Replied"], ["interview", "Interview"], ["offer", "Offer"], ["rejected", "Rejected"],
  ];
  const DETAIL_TABS = [
    ["overview", "Overview"], ["documents", "Documents"], ["contacts", "Contacts"], ["outreach", "Outreach"], ["description", "Job description"],
  ];

  // ------------------------------------------------------------------ dom utils
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  function esc(v) {
    return String(v === null || v === undefined ? "" : v)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function safeUrl(u) {
    const s = String(u || "").trim();
    if (!s) return "";
    if (/^(https?:|mailto:)/i.test(s)) return s;
    if (/^[\w.-]+\.[a-z]{2,}(\/|$)/i.test(s)) return "https://" + s;
    return "";
  }
  function link(url, text, cls, title) {
    const u = safeUrl(url);
    if (!u) return esc(text || "");
    return `<a class="${cls || ""}" href="${esc(u)}" target="_blank" rel="noopener noreferrer"${title ? ` title="${esc(title)}"` : ""}>${esc(text || u)}</a>`;
  }
  function fmtDateTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  function fmtDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso).slice(0, 10);
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }
  function timeAgo(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    const s = Math.max(0, (Date.now() - d.getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + "m ago";
    if (s < 86400) return Math.floor(s / 3600) + "h ago";
    if (s < 86400 * 7) return Math.floor(s / 86400) + "d ago";
    return fmtDate(iso);
  }
  function scoreClass(score) {
    if (score === null || score === undefined) return "none";
    if (score >= 80) return "hi";
    if (score >= 60) return "mid";
    return "lo";
  }
  function scorePill(score) {
    if (score === null || score === undefined) return `<span class="score-pill none">unscored</span>`;
    return `<span class="score-pill ${scoreClass(score)}" title="AI/heuristic fit score">${esc(score)}</span>`;
  }
  function statusPill(status) {
    const m = STATUS_META[status] || [status || "unknown", "gray"];
    return `<span class="pill ${m[1]}">${esc(m[0])}</span>`;
  }
  function outreachPill(status) {
    const m = OUTREACH_META[status] || [status || "unknown", "gray"];
    return `<span class="pill ${m[1]}">${esc(m[0])}</span>`;
  }
  function emailPill(source) {
    if (!source) return "";
    const guess = source === "pattern";
    return `<span class="pill ${guess ? "amber" : "green"}" title="${guess ? "Unverified pattern guess — verify before sending" : "Public or manually verified source"}">${esc(SOURCE_LABEL[source] || source)}</span>`;
  }

  // ------------------------------------------------------------------ markdown
  function inlineMd(text) {
    let s = esc(text);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/__([^_]+)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    return s;
  }
  function mdToHtml(md) {
    const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let i = 0;
    let para = [];
    let listType = null;
    function flushPara() {
      if (para.length) { out.push("<p>" + para.map(inlineMd).join("<br>") + "</p>"); para = []; }
    }
    function closeList() {
      if (listType) { out.push(`</${listType}>`); listType = null; }
    }
    while (i < lines.length) {
      const raw = lines[i];
      const line = raw.trim();
      if (!line) { flushPara(); closeList(); i++; continue; }
      // table
      if (line.startsWith("|") && i + 1 < lines.length && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1]) && lines[i + 1].includes("-")) {
        flushPara(); closeList();
        const splitRow = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
        const head = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) { rows.push(splitRow(lines[i])); i++; }
        out.push('<table><thead><tr>' + head.map((c) => `<th>${inlineMd(c)}</th>`).join("") + "</tr></thead><tbody>" +
          rows.map((r) => "<tr>" + r.map((c) => `<td>${inlineMd(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>");
        continue;
      }
      let m = line.match(/^(#{1,6})\s+(.*)$/);
      if (m) { flushPara(); closeList(); const lvl = Math.min(m[1].length, 4); out.push(`<h${lvl}>${inlineMd(m[2])}</h${lvl}>`); i++; continue; }
      if (/^([-*_])\1{2,}$/.test(line.replace(/\s+/g, ""))) { flushPara(); closeList(); out.push("<hr>"); i++; continue; }
      if (line.startsWith(">")) {
        flushPara(); closeList();
        const buf = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) { buf.push(lines[i].trim().replace(/^>\s?/, "")); i++; }
        out.push("<blockquote>" + buf.map(inlineMd).join("<br>") + "</blockquote>");
        continue;
      }
      m = line.match(/^[-*+]\s+(.*)$/);
      if (m) {
        flushPara();
        if (listType !== "ul") { closeList(); out.push("<ul>"); listType = "ul"; }
        let item = m[1];
        // join wrapped continuation lines that are indented
        while (i + 1 < lines.length && /^\s{2,}\S/.test(lines[i + 1]) && !/^\s*[-*+]\s+/.test(lines[i + 1])) { i++; item += " " + lines[i].trim(); }
        out.push("<li>" + inlineMd(item) + "</li>"); i++; continue;
      }
      m = line.match(/^\d+[.)]\s+(.*)$/);
      if (m) {
        flushPara();
        if (listType !== "ol") { closeList(); out.push("<ol>"); listType = "ol"; }
        out.push("<li>" + inlineMd(m[1]) + "</li>"); i++; continue;
      }
      closeList();
      para.push(line);
      i++;
    }
    flushPara(); closeList();
    return out.join("\n");
  }

  // ------------------------------------------------------------------ toast / busy / modal
  function toast(msg, type, ms) {
    const root = $("#toast-root");
    const el = document.createElement("div");
    el.className = "toast " + (type || "");
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity .3s"; setTimeout(() => el.remove(), 350); }, ms || (type === "error" ? 7000 : 4200));
  }
  let busyCount = 0;
  function busy(on, text) {
    busyCount = Math.max(0, busyCount + (on ? 1 : -1));
    const el = $("#busy");
    if (on) { $("#busy-text").textContent = text || "Working…"; el.classList.remove("hidden"); }
    else if (busyCount === 0) { el.classList.add("hidden"); }
  }
  function openModal(title, html) {
    $("#modal-title").textContent = title;
    $("#modal-body").innerHTML = html;
    $("#modal-root").classList.remove("hidden");
  }
  function closeModal() { $("#modal-root").classList.add("hidden"); }

  // ------------------------------------------------------------------ api
  async function api(path, opts) {
    const o = opts || {};
    const init = { method: o.method || "GET", headers: {} };
    if (o.body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(o.body); }
    let res;
    try { res = await fetch(path, init); } catch (e) { throw new Error("Cannot reach the JobSearchAI server (" + e.message + ")"); }
    let data = null;
    try { data = await res.json(); } catch (e) { throw new Error("Unexpected server response (" + res.status + ")"); }
    if (!res.ok || data.ok === false) {
      const err = new Error(data && data.error ? data.error : "Request failed (" + res.status + ")");
      err.payload = data; throw err;
    }
    return data;
  }
  async function run(text, fn) {
    busy(true, text);
    try { return await fn(); }
    catch (e) { toast(e.message || String(e), "error"); return null; }
    finally { busy(false); }
  }
  function applyPayload(data) {
    if (!data) return;
    if (data.overview) state.overview = data.overview;
    if (data.settings) state.settings = data.settings;
    if (data.detail) state.detail = data.detail;
    renderHeader();
    updateBadges();
  }

  // ------------------------------------------------------------------ header / tabs / badges
  function modeDescription(mode, rt) {
    if (mode === "approve") return "You approve every application & follow-up before anything is sent.";
    if (mode === "hybrid") return `Auto-approve strong matches (score ≥ ${rt.hybrid_min_score || "—"}) and send via SMTP when configured; everything else waits for approval.`;
    return `Auto-approve & send up to ${rt.autopilot_daily_cap} application(s) per weekday (Mon–Fri); follow-ups auto-send when due.`;
  }
  function renderHeader() {
    const ov = state.overview;
    if (!ov) return;
    const rt = ov.runtime || {};
    const mode = rt.sending_mode || "approve";
    const pill = $("#mode-pill");
    pill.innerHTML = `<span class="mode-chip mode-${esc(mode)}" id="mode-chip-btn" title="Click to open sending-mode settings"><span class="mode-dot"></span>${esc(mode.toUpperCase())} mode${mode === "autopilot" ? ` · ${rt.autopilot_used_today || 0}/${rt.autopilot_daily_cap || 0} today` : ""}</span>`;
    const chip = $("#mode-chip-btn");
    if (chip) chip.onclick = () => setTab("settings");
    const name = (ov.integrations && ov.integrations.user_name) || "";
    $("#brand-sub").textContent = (name ? name + " · " : "") + "local-first job search copilot";
  }
  function updateBadges() {
    const ov = state.overview;
    if (!ov) return;
    const c = ov.counts || {};
    const t = ov.totals || {};
    $("#badge-jobs").textContent = (c.new || 0) + (c.tailored || 0) + (c.approved || 0) + (c.sent || 0) + (c.shortlisted || 0);
    $("#badge-approvals").textContent = (t.pending_approvals || 0) + (t.approved_ready || 0);
    $("#badge-followups").textContent = t.followups_due || 0;
    $("#badge-signals").textContent = t.signals || 0;
    $("#badge-companies").textContent = t.companies_total || 0;
  }
  function setTab(tab) {
    state.tab = tab;
    $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    $$(".panel").forEach((p) => p.classList.toggle("hidden", p.id !== "panel-" + tab));
    if (tab === "dashboard") loadDashboard();
    else if (tab === "jobs") loadJobs();
    else if (tab === "approvals") loadApprovals();
    else if (tab === "followups") loadFollowups();
    else if (tab === "signals") loadSignals();
    else if (tab === "companies") loadCompanies();
    else if (tab === "activity") loadActivity();
    else if (tab === "settings") loadSettings();
  }

  // ------------------------------------------------------------------ overview refresh
  async function loadOverview(silent) {
    try {
      const data = await fetch("/api/overview").then((r) => r.json());
      if (data.error) throw new Error(data.error);
      state.overview = data;
      renderHeader(); updateBadges();
    } catch (e) { if (!silent) toast(e.message, "error"); }
  }
  async function refreshCurrent(silent) {
    await loadOverview(silent);
    const tab = state.tab;
    if (tab === "dashboard") await loadDashboard(true);
    else if (tab === "jobs") await loadJobs(true);
    else if (tab === "approvals") await loadApprovals(true);
    else if (tab === "followups") await loadFollowups(true);
    else if (tab === "signals") await loadSignals(true);
    else if (tab === "companies") await loadCompanies(true);
    else if (tab === "activity") await loadActivity(true);
    else if (tab === "settings") await loadSettings(true);
  }

  // ------------------------------------------------------------------ dashboard
  async function loadDashboard(quiet) {
    const el = $("#panel-dashboard");
    if (!state.overview) await loadOverview();
    let top = { jobs: [] }, act = { activity: [] };
    try {
      [top, act] = await Promise.all([
        fetch("/api/jobs?status=active&sort=score&limit=8").then((r) => r.json()),
        fetch("/api/activity?limit=12").then((r) => r.json()),
      ]);
    } catch (e) { /* keep prior view */ }
    const ov = state.overview || {};
    const c = ov.counts || {}, t = ov.totals || {}, rt = ov.runtime || {}, integ = ov.integrations || {};
    const mode = rt.sending_mode || "approve";
    const name = integ.user_name ? `Hi ${esc(integ.user_name.split(" ")[0])}` : "Welcome back";
    const maxCount = Math.max(1, ...Object.values(c));
    const funnelOrder = ["new", "shortlisted", "tailored", "approved", "sent", "replied", "interview", "offer"];
    const statusKeys = ["new", "shortlisted", "tailored", "approved", "sent", "replied", "interview", "offer", "rejected", "skipped", "archived"];

    const checks = [
      ["Base resume", integ.base_resume ? "on" : "off", integ.base_resume ? `${integ.base_resume_chars} chars · sha ${integ.base_resume_sha256}` : "Import with: python run.py import-resume Resume_Mine/<file>.docx"],
      ["SMTP sending", integ.smtp ? "on" : "warn", integ.smtp ? `From ${integ.smtp_from || "configured sender"}` : "Not configured — drafts get 1-click Gmail links instead"],
      ["IMAP replies", integ.imap ? "on" : "warn", integ.imap ? "Reading #JOB_ID feedback replies" : "Set IMAP_HOST / IMAP_USER / IMAP_PASS to revise by email reply"],
      ["Telegram", integ.telegram ? "on" : "off", integ.telegram ? "Digest also sent to Telegram" : "Optional — set TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID"],
      ["Hunter.io", integ.hunter ? "on" : "off", integ.hunter ? "Domain search + email finder enabled" : "Optional — free JD extraction & patterns still work"],
      ["Serper.dev", integ.serper ? "on" : "off", integ.serper ? "LinkedIn people search enabled" : "Optional — manual LinkedIn/Google lookup links shown instead"],
      ["Gemini", integ.gemini ? "on" : "off", integ.gemini ? "Cloud LLM fallback available" : "No key — Ollama / OpenRouter / heuristic used"],
      ["OpenRouter", integ.openrouter ? "on" : "off", integ.openrouter ? "Free-tier fallback chain available" : "No key"],
      ["Playwright", integ.playwright ? "on" : "off", integ.playwright ? "PDF export + visible auto-fill available" : "Optional — pip install playwright"],
    ];
    const aiLabel = (ov.providers && ov.providers.active) ? ov.providers.active : "heuristic";

    let html = "";
    html += `<div class="hero">
      <div>
        <h2>${name} 👋</h2>
        <p>${esc(modeDescription(mode, rt))} <b>${esc(mode.toUpperCase())}</b> mode is active${mode === "autopilot" ? ` · ${rt.autopilot_used_today || 0} of ${rt.autopilot_daily_cap || 0} used today` : ""}.</p>
        <div class="row wrap mt12">
          <button class="btn primary sm" id="hero-scan" title="Fetch ATS boards, public job boards (LinkedIn, Wellfound, Indeed) and funding feeds">Scan all sources</button>
          <button class="btn sm" id="hero-tailor-all" title="Tailor every active job that doesn't have documents yet">Tailor top unscored</button>
          <button class="btn sm" id="hero-digest">Build &amp; send digest</button>
          <button class="btn sm" id="hero-preview">Preview digest</button>
        </div>
      </div>
      <div class="hero-stats">
        <div class="hero-stat"><div class="n">${c.new || 0}</div><div class="l">New roles</div></div>
        <div class="hero-stat"><div class="n">${(c.tailored || 0)}</div><div class="l">Tailored</div></div>
        <div class="hero-stat"><div class="n">${t.pending_approvals || 0}</div><div class="l">Awaiting approval</div></div>
        <div class="hero-stat"><div class="n">${t.followups_due || 0}</div><div class="l">Follow-ups due</div></div>
      </div>
    </div>`;

    html += `<div class="grid-4">
      <div class="card stat-card clickable" data-goto-tab="jobs" data-goto-status="active"><div class="label">Open roles</div><div class="value">${t.open_jobs || 0}</div><div class="hint">${c.tailored || 0} tailored · ${c.sent || 0} sent</div></div>
      <div class="card stat-card clickable" data-goto-tab="approvals"><div class="label">Awaiting approval</div><div class="value">${t.pending_approvals || 0}</div><div class="hint">${t.approved_ready || 0} approved · ${t.failed_apps || 0} failed</div></div>
      <div class="card stat-card clickable" data-goto-tab="followups"><div class="label">Follow-ups due</div><div class="value">${t.followups_due || 0}</div><div class="hint">+3 / +5 / +7 day cadence</div></div>
      <div class="card stat-card clickable" data-goto-tab="signals"><div class="label">Funding signals</div><div class="value">${t.signals || 0}</div><div class="hint">${t.companies_active || 0}/${t.companies_total || 0} boards active${t.companies_error ? ` · ${t.companies_error} error(s)` : ""}</div></div>
    </div>`;

    html += `<div class="grid-2 mt16">
      <div class="card">
        <div class="card-head"><h3>Pipeline</h3><span class="sub">Click a stage to open those jobs</span></div>
        <div class="card-body">
          <div class="funnel">${funnelOrder.map((s) => {
            const n = c[s] || 0;
            return `<div class="funnel-row" data-funnel-status="${s}"><div class="funnel-label">${esc(STATUS_META[s][0])}</div><div class="funnel-track"><div class="funnel-bar" style="width:${Math.round((n / maxCount) * 100)}%"></div></div><div class="funnel-n">${n}</div></div>`;
          }).join("")}</div>
          <div class="divider"></div>
          <div class="row wrap small muted">${statusKeys.filter((s) => !funnelOrder.includes(s)).map((s) => `<span class="pill gray">${esc(STATUS_META[s][0])}: ${c[s] || 0}</span>`).join(" ")}</div>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><h3>Setup &amp; integrations</h3><span class="sub">AI active: <b>${esc(aiLabel)}</b></span></div>
        <div class="card-body">
          <div class="check-grid">${checks.map(([label, dot, hint]) => `<div class="check-item" title="${esc(hint)}"><span class="check-dot ${dot}"></span><div><div><b>${esc(label)}</b></div><div class="small muted">${esc(hint)}</div></div></div>`).join("")}</div>
          <div class="small muted mt12">${ov.last_scan ? `Last scan: ${esc(fmtDateTime(ov.last_scan.finished_at))} — ${ov.last_scan.companies_ok || 0} ATS ok / ${ov.last_scan.companies_failed || 0} failed${(ov.last_scan.aggregators || []).length ? ` · job boards ${(ov.last_scan.aggregators || []).filter((a) => a.ok).length}/${ov.last_scan.aggregators.length} ok` : ""} · ${ov.last_scan.new_jobs || 0} new job(s), ${ov.last_scan.new_signals || 0} new signal(s)` : "No scan has run yet."}${ov.last_digest_at ? ` · Last digest: ${esc(fmtDateTime(ov.last_digest_at))}` : ""}</div>
        </div>
      </div>
    </div>`;

    html += `<div class="grid-2 mt16">
      <div class="card">
        <div class="card-head"><h3>Top roles to review</h3><button class="btn xs" id="dash-all-jobs">View all jobs →</button></div>
        <div class="card-body" style="padding-top:6px">`;
    if (!top.jobs || !top.jobs.length) {
      html += `<div class="empty-box">No open roles yet. Click <b>Scan all sources</b> to pull jobs from your ${t.companies_active || 0} ATS boards plus LinkedIn, Wellfound and Indeed, or add companies in the Companies tab.</div>`;
    } else {
      html += top.jobs.map((j) => jobCardHtml(j)).join("");
    }
    html += `</div></div>
      <div class="card">
        <div class="card-head"><h3>Recent activity</h3><button class="btn xs" id="dash-all-activity">Full log →</button></div>
        <div class="card-body"><div class="feed">${(act.activity || []).map(feedItemHtml).join("") || '<div class="empty-box">Nothing yet.</div>'}</div></div>
      </div>
    </div>`;
    el.innerHTML = html;

    // bind dashboard events
    $$("[data-goto-tab]", el).forEach((n) => n.addEventListener("click", () => {
      const target = n.dataset.gotoTab;
      if (target === "jobs" && n.dataset.gotoStatus) state.jobs.status = n.dataset.gotoStatus;
      setTab(target);
    }));
    $$("[data-funnel-status]", el).forEach((n) => n.addEventListener("click", () => { state.jobs.status = n.dataset.funnelStatus; setTab("jobs"); }));
    $$("[data-job-id]", el).forEach((n) => n.addEventListener("click", (ev) => {
      if (ev.target.closest("a,button")) return;
      openJob(Number(n.dataset.jobId));
    }));
    $$("[data-open-job]", el).forEach((n) => n.addEventListener("click", (ev) => { ev.stopPropagation(); openJob(Number(n.dataset.openJob)); }));
    const bindBtn = (id, fn) => { const b = $("#" + id, el); if (b) b.addEventListener("click", fn); };
    bindBtn("hero-scan", () => doScan());
    bindBtn("hero-digest", () => doDigest());
    bindBtn("hero-preview", () => window.open("/api/digest/preview", "_blank"));
    bindBtn("hero-tailor-all", () => tailorTopUnscored());
    bindBtn("dash-all-jobs", () => { state.jobs.status = "active"; setTab("jobs"); });
    bindBtn("dash-all-activity", () => setTab("activity"));
  }

  function feedItemHtml(a) {
    const icons = { scan: "🔍", new_job: "✨", score: "📊", tailor: "📝", outreach: "✉️", sent: "📤", followup: "⏰", digest: "📬", reply: "💬", contacts: "👤", error: "⚠️", status: "🏷️", settings: "⚙️", company: "🏢", setup: "🚀", pdf: "📄", autofill: "🖊️" };
    return `<div class="feed-item kind-${esc(a.kind)}">
      <div class="feed-icon">${icons[a.kind] || "•"}</div>
      <div><div class="feed-msg">${esc(a.message)}</div><div class="feed-ts">${esc(fmtDateTime(a.ts))}${a.job_id ? ` · <a href="#job-${a.job_id}" data-open-job="${a.job_id}">job #${a.job_id}</a>` : ""}</div></div>
    </div>`;
  }

  function jobCardHtml(j) {
    return `<div class="contact-card" style="cursor:pointer" data-job-id="${j.id}">
      <div class="contact-head">
        <div><div class="contact-name">${esc(j.title)}</div><div class="contact-title">${esc(j.company_name)} · ${esc(j.location || "Location N/A")}</div></div>
        <div class="row">${scorePill(j.score)}${statusPill(j.status)}</div>
      </div>
      <div class="row wrap" style="margin-top:8px">
        <button class="btn xs primary" data-open-job="${j.id}">Open</button>
        ${j.application_status ? `<span class="pill ${(OUTREACH_META[j.application_status] || ["", "gray"])[1]}">Application: ${esc((OUTREACH_META[j.application_status] || [j.application_status])[0])}</span>` : ""}
        ${j.contact_name || j.contact_email ? `<span class="pill outline">👤 ${esc(j.contact_name || j.contact_email)}</span>` : `<span class="pill outline">no contact yet</span>`}
      </div>
    </div>`;
  }

  // ------------------------------------------------------------------ quick global actions
  async function doScan(overrides) {
    const body = overrides || {};
    const boardsOnly = body.include_ats === false;
    const waitMsg = boardsOnly
      ? "Searching LinkedIn, Wellfound & Indeed for fresh roles… this can take 20–60s (public pages, polite pace)"
      : "Scanning ATS boards, funding feeds & public job boards (LinkedIn, Wellfound, Indeed)… this can take up to a minute";
    const res = await run(waitMsg, () => api("/api/scan", { method: "POST", body }));
    if (!res) return;
    applyPayload(res);
    const s = res.stats || {};
    const aggRows = s.aggregators || [];
    const failedBoards = aggRows.filter((r) => !r.ok).length;
    const errs = (s.errors || []).slice(0, 12).map((e) => `<li><b>${esc(e.company)}</b>: ${esc(e.error)}</li>`).join("");
    const boardRows = aggRows.map((r) => {
      if (r.ok) {
        const warns = (r.warnings || []).slice(0, 2).map((w) => `<div class="small muted">${esc(w)}</div>`).join("");
        return `<li><b>${esc(r.name)}</b>: ${r.fetched} listing(s) checked · ${r.passed} passed the local pre-filter${r.new ? ` · <b>${r.new} new</b>` : ""} · ${r.details_fetched} description(s) fetched${warns}</li>`;
      }
      return `<li><b>${esc(r.name)}</b>: <span class="muted">${esc(r.error || "failed")}</span></li>`;
    }).join("");
    toast(s.summary || "Scan complete", failedBoards && !s.new_jobs ? "warn" : "success", 7000);
    if (errs || boardRows) {
      openModal("Scan results", `<div class="callout info">${esc(s.summary || "")}</div>
        ${boardRows ? `<h4 class="mt12">Public job boards</h4><ul class="mt8">${boardRows}</ul>` : ""}
        ${errs ? `<h4 class="mt12">Notes &amp; errors</h4><ul class="mt8">${errs}</ul>${s.errors.length > 12 ? `<p class="muted small">…and ${s.errors.length - 12} more.</p>` : ""}` : ""}`);
    }
    await refreshCurrent(true);
  }
  async function doScanBoards() {
    await doScan({ include_ats: false, include_funding: false, include_aggregators: true, sources: ["linkedin", "wellfound", "indeed"] });
  }
  async function doDigest() {
    const res = await run("Processing due follow-ups and sending the digest…", () => api("/api/digest", { method: "POST", body: {} }));
    if (!res) return;
    applyPayload(res);
    state.digestResult = res.result;
    const r = res.result || {};
    toast(`Digest built: ${r.email_sent ? "email sent" : "saved as preview"}${r.telegram_sent ? " · Telegram sent" : ""}`, r.email_sent || r.telegram_sent ? "success" : "warn", 6000);
    const rows = (r.followups_processed || []).map((f) => `<li>Follow-up day <b>+${esc(f.day)}</b> · job #${esc(f.job_id)} → ${esc(f.action)}${f.error ? " — " + esc(f.error) : ""}</li>`).join("");
    openModal("Daily digest", `
      <div class="callout info"><b>${esc(r.subject || "")}</b><br>${esc(r.email_sent ? "Email sent to " + (r.recipients || []).join(", ") : (r.email_error || "Preview saved."))}${r.telegram_sent ? " · Telegram sent" : (r.telegram_error ? " · Telegram: " + esc(r.telegram_error) : "")}</div>
      ${rows ? `<h4 class="mt12">Follow-ups processed</h4><ul>${rows}</ul>` : `<p class="muted mt8">No follow-ups were due.</p>`}
      <div class="row mt12"><a class="btn primary" href="/api/digest/preview" target="_blank" rel="noopener">Open digest preview ↗</a><button class="btn" data-close-modal>Close</button></div>
      <p class="small muted mt8">Reply to the digest email with <code>#JOB_ID your feedback</code> to revise documents from your inbox.</p>`);
    $$("#modal-root [data-close-modal]").forEach((b) => b.addEventListener("click", closeModal));
  }
  async function doCheckReplies() {
    const res = await run("Checking IMAP inbox for #JOB_ID feedback…", () => api("/api/check-replies", { method: "POST", body: {} }));
    if (!res) return;
    if (res.overview) state.overview = res.overview;
    renderHeader(); updateBadges();
    if (!res.ok && res.error) { toast(res.error, "error", 7000); return; }
    const n = (res.processed || []).filter((p) => p.ok).length;
    if (!res.emails) { toast("No new reply emails found.", "success"); return; }
    toast(`Checked ${res.emails} email(s): ${n} revision(s) created.`, n ? "success" : "warn", 6000);
    if ((res.processed || []).length) {
      openModal("Replies processed", `<ul>${res.processed.map((p) => `<li>#${esc(p.job_id)}: ${p.ok ? `revised to v${esc(p.version)} — ${esc(p.summary || "")}` : "failed — " + esc(p.error || "")}</li>`).join("")}</ul>`);
    }
    if (state.tab === "jobs") { await loadJobs(true); }
  }
  async function tailorTopUnscored() {
    const res = await run("Loading open roles…", () => api("/api/jobs?status=active&sort=newest&limit=200"));
    const candidates = (res.jobs || []).filter((j) => !j.latest_version).sort((a, b) => (b.prefilter_score || 0) - (a.prefilter_score || 0));
    if (!candidates.length) { toast("Every open role already has a tailored version.", "success"); return; }
    const pick = candidates.slice(0, Number(prompt("How many jobs should I tailor one by one? (each takes a few seconds with the heuristic, longer with an LLM)", "3") || "0"));
    if (!pick.length) return;
    let done = 0, failed = 0;
    for (let i = 0; i < pick.length; i++) {
      const j = pick[i];
      busy(true, `Tailoring ${i + 1}/${pick.length}: ${j.title} at ${j.company_name}…`);
      try { await api(`/api/jobs/${j.id}/tailor`, { method: "POST", body: {} }); done++; }
      catch (e) { failed++; console.error(e); }
      finally { busy(false); }
    }
    await refreshCurrent(true);
    toast(`Tailored ${done} job(s)${failed ? `, ${failed} failed` : ""}.`, failed ? "warn" : "success");
  }

  // ------------------------------------------------------------------ jobs tab
  async function loadJobs(quiet) {
    const s = state.jobs;
    const params = new URLSearchParams({ status: s.status, sort: s.sort, limit: "300" });
    if (s.q) params.set("q", s.q);
    if (s.source && s.source !== "all") params.set("source", s.source);
    let data;
    try { data = await api("/api/jobs?" + params.toString()); }
    catch (e) { if (!quiet) toast(e.message, "error"); return; }
    s.items = data.jobs || []; s.total = data.total || 0;
    renderJobsSide();
    if (s.selectedId && !s.items.some((j) => j.id === s.selectedId) && !quiet) {
      // keep detail, selection stays valid for the opened job
    }
    if (!s.selectedId) {
      renderJobDetailPlaceholder();
    } else if (!state.detail || state.detail.job.id !== s.selectedId) {
      await selectJob(s.selectedId, true);
    }
  }
  function renderJobsSide() {
    const s = state.jobs, ov = state.overview || {}, c = ov.counts || {};
    const counts = Object.assign({ active: (c.new || 0) + (c.shortlisted || 0) + (c.tailored || 0) + (c.approved || 0) + (c.sent || 0) + (c.replied || 0) + (c.interview || 0), all: (ov.totals && ov.totals.jobs) || 0 }, c);
    const box = $("#job-status-filters");
    box.innerHTML = JOB_FILTERS.map(([key, label]) => `<button class="filter-chip ${s.status === key ? "active" : ""}" data-status="${key}">${esc(label)}<span class="n">${counts[key] || 0}</span></button>`).join("");
    $$(".filter-chip", box).forEach((b) => b.addEventListener("click", () => { s.status = b.dataset.status; loadJobs(); }));
    const srcSel = $("#job-source");
    if (srcSel) srcSel.value = s.source || "all";
    $("#jobs-count").textContent = `${s.items.length} of ${s.total} job(s)${s.q ? ` matching “${s.q}”` : ""}${s.source && s.source !== "all" ? ` · source: ${s.source === "ats" ? "ATS boards" : (srcSel ? srcSel.options[srcSel.selectedIndex].text : s.source)}` : ""}`;
    const list = $("#job-list");
    if (!s.items.length) {
      list.innerHTML = `<div class="empty-list">${s.total === 0 && !s.q && (!s.source || s.source === "all") ? "No jobs yet.<br>Click <b>Scan now</b> in the top bar, or <b>Scan job boards</b> above, to fetch roles." : "No jobs match these filters."}</div>`;
      return;
    }
    list.innerHTML = s.items.map((j) => {
      const sel = j.id === s.selectedId ? " selected" : "";
      const contactBit = (j.contact_name || j.contact_email) ? `<span title="Primary contact">👤 ${esc(j.contact_name || j.contact_email)}</span>` : "";
      const board = JOB_BOARD_NAMES[j.source] || "";
      return `<button class="job-item${sel}" data-id="${j.id}">
        <div class="job-item-top">
          <div class="job-item-main">
            <div class="job-item-title">${esc(j.title)}</div>
            <div class="job-item-company">${esc(j.company_name)}</div>
            <div class="job-item-meta"><span>${esc(j.location || "Location N/A")}</span>${j.posted_at ? `<span>· ${esc(fmtDate(j.posted_at))}</span>` : ""}${contactBit}</div>
            <div class="job-item-tags">${statusPill(j.status)}${j.application_status && ["approved", "sent", "failed"].includes(j.application_status) ? `<span class="pill ${(OUTREACH_META[j.application_status] || ["", "gray"])[1]}">app: ${esc((OUTREACH_META[j.application_status] || [j.application_status])[0])}</span>` : ""}${j.latest_version ? `<span class="pill teal">docs v${esc(j.latest_version)}</span>` : ""}${board ? `<span class="pill blue" title="Found on ${board}">${esc(board)}</span>` : ""}${j.prefilter_score ? `<span class="pill outline" title="${esc(j.prefilter_reason || "")}">prefilter ${esc(j.prefilter_score)}</span>` : ""}</div>
          </div>
          ${scorePill(j.score)}
        </div>
      </button>`;
    }).join("");
    $$(".job-item", list).forEach((b) => b.addEventListener("click", () => selectJob(Number(b.dataset.id))));
  }
  function renderJobDetailPlaceholder() {
    $("#job-detail").innerHTML = `<div class="empty-detail"><div class="empty-icon">🎯</div><h3>Select a job to inspect it</h3><p>Score it, tailor a resume &amp; cover letter, find contacts, and approve or send the application.</p></div>`;
  }
  function openJob(id) {
    state.jobs.selectedId = id;
    if (state.tab !== "jobs") setTab("jobs");
    else selectJob(id);
  }
  async function selectJob(id, skipHash) {
    state.jobs.selectedId = id;
    state.lastContactSteps = null;
    if (!skipHash) history.replaceState(null, "", "#job-" + id);
    $$("#job-list .job-item").forEach((n) => n.classList.toggle("selected", Number(n.dataset.id) === id));
    const box = $("#job-detail");
    box.innerHTML = `<div class="empty-detail"><div class="spinner" style="margin:0 auto 12px"></div><p>Loading job #${esc(id)}…</p></div>`;
    try {
      const detail = await api(`/api/jobs/${id}`);
      state.detail = detail;
      state.detailTab = state.detailTab || "overview";
      state.detailVersion = null;
      state.detailDoc = "resume";
      renderJobDetail();
    } catch (e) {
      box.innerHTML = `<div class="empty-detail"><div class="empty-icon">⚠️</div><h3>Could not load job</h3><p>${esc(e.message)}</p></div>`;
    }
  }

  // ------------------------------------------------------------------ job detail
  function docMd(docs, which) {
    if (!docs) return "";
    if (which === "resume") return docs.resume || "";
    if (which === "cover") return docs.cover || "";
    return docs.changes || "";
  }
  function renderJobDetail() {
    const d = state.detail;
    if (!d) { renderJobDetailPlaceholder(); return; }
    const j = d.job, si = d.score_info || {}, docs = d.docs || {}, integ = d.integrations || (state.overview && state.overview.integrations) || {};
    const linkPrimary = j.apply_url || j.url || "";
    const statusOptions = Object.keys(STATUS_META).map((s) => `<option value="${s}" ${j.status === s ? "selected" : ""}>${esc(STATUS_META[s][0])}</option>`).join("");
    const app = (d.outreach || []).find((o) => o.kind === "application");

    let html = `<div class="detail-wrap">
      <div class="detail-head">
        <div class="row" style="align-items:flex-start;gap:12px">
          <div style="flex:1;min-width:0">
            <div class="detail-title">${esc(j.title)}</div>
            <div class="detail-company">${esc(j.company_name)} <span class="muted" style="font-weight:400">· ${esc(j.location || "Location N/A")}${j.remote ? " · Remote" : ""}</span></div>
            <div class="detail-meta">
              ${scorePill(j.score)}${statusPill(j.status)}
              ${si.verdict ? `<span class="pill blue">${esc(VERDICT_LABEL[si.verdict] || si.verdict)}</span>` : ""}
              ${j.seniority ? `<span class="pill outline">${esc(j.seniority)}</span>` : ""}
              ${j.source ? `<span class="pill ${JOB_BOARD_NAMES[j.source] ? "blue" : "outline"}">${esc(JOB_BOARD_NAMES[j.source] || j.source)}</span>` : ""}
              ${j.posted_at ? `<span class="pill outline">posted ${esc(fmtDate(j.posted_at))}</span>` : ""}
              ${app ? `<span class="pill ${(OUTREACH_META[app.status] || ["", "gray"])[1]}">application: ${esc((OUTREACH_META[app.status] || [app.status])[0])}</span>` : ""}
              <span class="pill outline">job #${j.id}</span>
            </div>
          </div>
          <div class="row" style="gap:6px">
            <select id="jd-status" title="Set job status" style="width:auto">${statusOptions}</select>
          </div>
        </div>
        <div class="detail-actions">
          <button class="btn primary" id="btn-tailor">${docs.version ? "Re-tailor (new version)" : "Tailor resume & cover"}</button>
          <button class="btn" id="btn-score">${j.score === null || j.score === undefined ? "Score fit" : "Re-score"}</button>
          <button class="btn" id="btn-contacts">Find contacts</button>
          <button class="btn" id="btn-pdf" ${docs.version ? "" : "disabled title=\"Tailor first\""}>Export PDFs</button>
          <button class="btn" id="btn-autofill" title="Opens a visible browser, pre-fills fields, never submits">Pre-fill form</button>
          <button class="btn" id="btn-applied" title="Mark applied manually and schedule follow-ups">Mark applied</button>
          ${safeUrl(linkPrimary) ? `<a class="btn" href="${esc(safeUrl(linkPrimary))}" target="_blank" rel="noopener noreferrer">Open posting ↗</a>` : ""}
        </div>
      </div>
      <div class="detail-tabs">${DETAIL_TABS.map(([k, label]) => {
        const extra = k === "contacts" ? ` <span class="pill gray" style="margin-left:4px">${(d.contacts || []).length}</span>` : k === "outreach" ? ` <span class="pill gray" style="margin-left:4px">${(d.outreach || []).length}</span>` : k === "documents" ? ` <span class="pill gray" style="margin-left:4px">${docs.version ? "v" + docs.version : "0"}</span>` : "";
        return `<button class="detail-tab ${state.detailTab === k ? "active" : ""}" data-dtab="${k}">${label}${extra}</button>`;
      }).join("")}</div>
      <div class="detail-body" id="detail-body"></div>
      <div class="detail-footer">
        <span>Source: <b>${esc(JOB_BOARD_NAMES[j.source] || j.source || "—")}</b></span>
        <span>First seen: ${esc(fmtDateTime(j.first_seen))}</span>
        <span>Updated: ${esc(fmtDateTime(j.updated_at))}</span>
        ${j.prefilter_reason ? `<span title="Local pre-filter">Pre-filter: ${esc(j.prefilter_reason)}</span>` : ""}
        ${docs.dir ? `<span>Files: <code>${esc(docs.dir)}</code></span>` : ""}
      </div>
    </div>`;
    $("#job-detail").innerHTML = html;

    $$(".detail-tab").forEach((b) => b.addEventListener("click", () => { state.detailTab = b.dataset.dtab; renderJobDetail(); }));
    $("#jd-status").addEventListener("change", async (ev) => {
      const status = ev.target.value;
      const res = await run(`Updating status to ${status}…`, () => api(`/api/jobs/${j.id}/status`, { method: "POST", body: { status } }));
      if (!res) { renderJobDetail(); return; }
      applyPayload(res); renderJobDetail(); await loadJobs(true);
      toast(`Status set to ${STATUS_META[status] ? STATUS_META[status][0] : status}.`, "success");
    });
    $("#btn-tailor").addEventListener("click", async () => {
      const res = await run("Scoring + tailoring resume & cover letter… (LLM can take 30–90s; zero-token heuristic is instant)", () => api(`/api/jobs/${j.id}/tailor`, { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); state.detailTab = "documents"; state.detailVersion = null; renderJobDetail(); await loadJobs(true);
      const t = res.tailored || {};
      toast(`Created v${t.version} (${t.provider || "heuristic"}${t.model && t.model !== t.provider ? ":" + t.model : ""}).${t.fallback ? " AI unavailable — used zero-token heuristic." : ""}`, t.fallback ? "warn" : "success", 6000);
      if (res.outreach_error) toast("Outreach draft: " + res.outreach_error, "warn", 6000);
    });
    $("#btn-score").addEventListener("click", async () => {
      const res = await run("Scoring fit against your resume…", () => api(`/api/jobs/${j.id}/score`, { method: "POST", body: { force: true } }));
      if (!res) return;
      applyPayload(res); renderJobDetail(); await loadJobs(true);
      toast(`Fit score: ${res.job.score}/100 (${res.job.score_provider || "heuristic"}).`, "success");
    });
    $("#btn-contacts").addEventListener("click", async () => {
      const res = await run("Running contact waterfall (JD emails, optional Hunter/Serper, pattern guesses)…", () => api(`/api/jobs/${j.id}/contacts`, { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); state.lastContactSteps = res.steps || []; state.detailTab = "contacts"; renderJobDetail(); await loadJobs(true);
      const n = (res.detail.contacts || []).length;
      toast(`Found ${n} contact(s).`, n ? "success" : "warn");
    });
    $("#btn-pdf").addEventListener("click", async () => {
      const res = await run("Rendering PDFs with headless Chromium (Playwright)…", () => api(`/api/jobs/${j.id}/pdf`, { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); renderJobDetail(); toast("PDFs exported to the job's output folder.", "success");
    });
    $("#btn-autofill").addEventListener("click", async () => {
      const ok = confirm("This opens a visible Chromium window, pre-fills the application form with your details and the tailored cover letter, and stops for you to review. It NEVER clicks submit.\n\nContinue?");
      if (!ok) return;
      const res = await run("Launching the browser…", () => api(`/api/jobs/${j.id}/autofill`, { method: "POST", body: { hold: 420 } }));
      if (!res) return;
      toast(res.message || "Browser pre-fill launched.", "success", 8000);
    });
    $("#btn-applied").addEventListener("click", async () => {
      if (!confirm("Mark this job as applied now? Follow-ups (+3/+5/+7 days) will be scheduled.")) return;
      const res = await run("Recording application & scheduling follow-ups…", () => api(`/api/jobs/${j.id}/applied`, { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); renderJobDetail(); await loadJobs(true);
      toast("Marked as applied. Follow-ups scheduled.", "success");
    });

    renderDetailBody();
  }

  function renderDetailBody() {
    const box = $("#detail-body");
    if (!box || !state.detail) return;
    const tab = state.detailTab;
    if (tab === "overview") box.innerHTML = detailOverviewHtml(state.detail);
    else if (tab === "documents") { box.innerHTML = detailDocumentsHtml(state.detail); bindDocuments(); }
    else if (tab === "contacts") { box.innerHTML = detailContactsHtml(state.detail); bindContacts(); }
    else if (tab === "outreach") { box.innerHTML = detailOutreachHtml(state.detail); bindOutreach(box); }
    else if (tab === "description") {
      const j = state.detail.job;
      box.innerHTML = `<div class="row wrap mb12">${safeUrl(j.apply_url || j.url) ? `<a class="btn sm primary" href="${esc(safeUrl(j.apply_url || j.url))}" target="_blank" rel="noopener noreferrer">Apply / view posting ↗</a>` : ""}${j.department ? `<span class="pill outline">Dept: ${esc(j.department)}</span>` : ""}${j.employment_type ? `<span class="pill outline">${esc(j.employment_type)}</span>` : ""}${j.external_id ? `<span class="pill outline">ID ${esc(j.external_id)}</span>` : ""}</div>
        <div class="jd-text">${esc(j.description || "No description was provided by the ATS.")}</div>`;
    }
  }

  function detailOverviewHtml(d) {
    const j = d.job, si = d.score_info || {};
    const matched = si.matched_keywords || [], missing = si.missing_keywords || [], reasons = si.reasons || [];
    let h = "";
    if (j.score === null || j.score === undefined) {
      h += `<div class="callout warn mb12">Not scored yet. The local pre-filter matched this role (${esc(j.prefilter_reason || "passed")}). Click <b>Score fit</b> to compare it against your resume — this is the only step that may use an LLM token, and it always falls back to the zero-token heuristic.</div>`;
    } else {
      h += `<div class="summary-box">
        <div class="row wrap" style="gap:10px">
          <span class="score-pill ${scoreClass(j.score)}" style="font-size:17px;padding:4px 10px">${esc(j.score)}/100</span>
          <span class="pill blue">${esc(VERDICT_LABEL[si.verdict] || si.verdict || "fit")}</span>
          <span class="pill outline" title="Where this score came from">${esc(j.score_provider || si.provider || "heuristic")}</span>
        </div>
        ${si.summary ? `<p class="mt8 mb8">${esc(si.summary)}</p>` : ""}
        ${reasons.length ? `<ul class="reasons">${reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
      </div>`;
    }
    if (matched.length || missing.length) {
      h += `<div class="grid-2 mt12">
        <div><h4>Matched keywords (${matched.length})</h4><div>${matched.map((k) => `<span class="kw">${esc(k)}</span>`).join("") || '<span class="muted small">None recorded</span>'}</div></div>
        <div><h4>Gaps — left out, never invented (${missing.length})</h4><div>${missing.map((k) => `<span class="kw miss">${esc(k)}</span>`).join("") || '<span class="muted small">None recorded</span>'}</div></div>
      </div>`;
    }
    h += `<h4>Job facts</h4><dl class="kv">
      <dt>Company</dt><dd>${esc(j.company_name)}${j.company_domain ? ` · ${esc(j.company_domain)}` : ""}</dd>
      <dt>Location</dt><dd>${esc(j.location || "Not specified")}${j.remote ? " · Remote" : ""}</dd>
      <dt>Seniority (from title)</dt><dd>${esc(j.seniority || "—")}</dd>
      <dt>Pre-filter</dt><dd>${esc(j.prefilter_score || 0)} — ${esc(j.prefilter_reason || "—")}</dd>
      <dt>Matched target title</dt><dd>${esc(j.matched_title || "—")}</dd>
      <dt>Source / ID</dt><dd>${esc(j.source || "—")}${j.external_id ? ` · ${esc(j.external_id)}` : ""}</dd>
      <dt>Posted</dt><dd>${esc(j.posted_at ? fmtDate(j.posted_at) : "—")}</dd>
      <dt>Links</dt><dd>${safeUrl(j.apply_url || j.url) ? `${link(j.apply_url || j.url, "Apply / view posting ↗")}${j.url && j.url !== j.apply_url ? ` · ${link(j.url, "Original URL ↗")}` : ""}` : "—"}</dd>
    </dl>`;
    if (j.contact_name || j.contact_email) {
      h += `<h4>Primary contact</h4><div class="small">${esc(j.contact_name || "Contact")}${j.contact_role ? ` · ${esc(ROLE_LABEL[j.contact_role] || j.contact_role)}` : ""}${j.contact_email ? ` · <b>${esc(j.contact_email)}</b>` : ""} ${emailPill(j.contact_source)}</div>`;
    }
    if ((d.revisions || []).length) {
      h += `<h4>Revision history</h4><div>${d.revisions.slice().reverse().map((r) => `<div class="contact-line"><span class="pill ${r.source === "email" ? "teal" : "blue"}">v${esc(r.version)}</span> <span class="pill outline">${esc(r.source)}</span> ${r.feedback ? `<span>“${esc(r.feedback)}”</span>` : `<span class="muted">initial tailoring</span>`} <span class="muted small">· ${esc(fmtDateTime(r.created_at))}</span></div>`).join("")}</div>`;
    }
    return h;
  }

  function detailDocumentsHtml(d) {
    const docs = d.docs || {};
    if (!docs.version) {
      return `<div class="empty-box"><div class="empty-icon" style="margin-bottom:6px">📝</div><b>No tailored documents yet.</b><br>Your base resume at <code>resume/base_resume.md</code> is never modified. Every version is written to <code>output/&lt;company&gt;-&lt;id&gt;-&lt;date&gt;/</code> as <code>resume_vN.md</code>, <code>cover_letter_vN.md</code> and <code>changes_vN.md</code>.<br><br><button class="btn primary" id="doc-empty-tailor">Tailor resume &amp; cover letter</button></div>`;
    }
    const versions = docs.versions || [];
    const files = docs.files || {};
    const md = docMd(docs, state.detailDoc);
    const current = versions.find((v) => v.version === docs.version) || {};
    const base = `/api/files/${d.job.id}/`;
    const rawCls = state.rawDoc ? "active" : "";
    let h = `<div class="version-bar">
      <label class="small muted" for="doc-version">Version</label>
      <select id="doc-version">${versions.slice().reverse().map((v) => `<option value="${v.version}" ${v.version === docs.version ? "selected" : ""}>v${v.version} · ${esc(fmtDate(v.created_at))}</option>`).join("")}</select>
      <div class="row" style="gap:4px">
        ${[["resume", "Resume"], ["cover", "Cover letter"], ["changes", "Changes &amp; audit"]].map(([k, l]) => `<button class="btn sm ${state.detailDoc === k ? "primary" : ""}" data-doc="${k}">${l}</button>`).join("")}
      </div>
      <div class="spacer"></div>
      <button class="btn xs" id="doc-toggle-raw">${state.rawDoc ? "Show rendered" : "Show Markdown"}</button>
    </div>
    <div class="doc-preview">${state.rawDoc ? `<pre class="mono" style="white-space:pre-wrap;margin:0">${esc(md)}</pre>` : mdToHtml(md)}</div>
    <div class="file-links">
      ${files.resume ? `<a class="btn xs" href="${base}${esc(files.resume)}?download=1">⬇ ${esc(files.resume)}</a>` : ""}
      ${files.cover ? `<a class="btn xs" href="${base}${esc(files.cover)}?download=1">⬇ ${esc(files.cover)}</a>` : ""}
      ${files.changes ? `<a class="btn xs" href="${base}${esc(files.changes)}?download=1">⬇ ${esc(files.changes)}</a>` : ""}
      ${current.resume_html ? `<a class="btn xs" href="${base}${esc(current.resume_html)}" target="_blank" rel="noopener">🖨 Resume printable ↗</a>` : ""}
      ${current.cover_html ? `<a class="btn xs" href="${base}${esc(current.cover_html)}" target="_blank" rel="noopener">🖨 Cover printable ↗</a>` : ""}
      ${current.resume_pdf ? `<a class="btn xs" href="${base}${esc(current.resume_pdf)}" target="_blank" rel="noopener">📄 Resume PDF ↗</a>` : ""}
      ${current.cover_pdf ? `<a class="btn xs" href="${base}${esc(current.cover_pdf)}" target="_blank" rel="noopener">📄 Cover PDF ↗</a>` : ""}
    </div>
    <div class="divider"></div>
    <div class="feedback-box">
      <label class="small muted" for="revise-feedback"><b>Revise with feedback</b> — creates v${(docs.version || 0) + 1} from v${docs.version}; your base resume stays untouched.</label>
      <textarea id="revise-feedback" rows="3" placeholder="e.g. Emphasize agentic AI platform strategy, shorten the cover letter, lead with the WBD impact, remove blockchain…"></textarea>
      <div class="row wrap"><button class="btn primary" id="btn-revise">Revise → v${(docs.version || 0) + 1}</button><button class="btn" id="btn-export-pdf2">Export PDFs</button></div>
      <div class="small muted">Tip: you can also reply to the daily digest email with <code>#${d.job.id} your feedback</code> and run <code>python run.py check-replies</code>.</div>
    </div>`;
    return h;
  }
  function bindDocuments() {
    const d = state.detail, docs = d.docs || {};
    const versionSel = $("#doc-version");
    if (versionSel) versionSel.addEventListener("change", async (ev) => {
      const v = Number(ev.target.value);
      try {
        const nd = await api(`/api/jobs/${d.job.id}?version=${v}`);
        nd.docs.version = v;
        state.detail = nd; state.detailVersion = v; renderJobDetail();
      } catch (e) { toast(e.message, "error"); }
    });
    $$("[data-doc]").forEach((b) => b.addEventListener("click", () => { state.detailDoc = b.dataset.doc; renderDetailBody(); }));
    const rawBtn = $("#doc-toggle-raw"); if (rawBtn) rawBtn.addEventListener("click", () => { state.rawDoc = !state.rawDoc; renderDetailBody(); });
    const emptyTailor = $("#doc-empty-tailor"); if (emptyTailor) emptyTailor.addEventListener("click", () => $("#btn-tailor").click());
    const rev = $("#btn-revise");
    if (rev) rev.addEventListener("click", async () => {
      const fb = $("#revise-feedback").value.trim();
      if (!fb) { toast("Write some feedback first.", "warn"); return; }
      const res = await run(`Revising to v${(docs.version || 0) + 1} using your feedback…`, () => api(`/api/jobs/${d.job.id}/revise`, { method: "POST", body: { feedback: fb } }));
      if (!res) return;
      applyPayload(res); renderJobDetail(); await loadJobs(true);
      const t = res.tailored || {};
      toast(`Created v${t.version}. ${t.summary || ""}`, "success", 6000);
    });
    const pdf2 = $("#btn-export-pdf2"); if (pdf2) pdf2.addEventListener("click", () => $("#btn-pdf").click());
  }

  function detailContactsHtml(d) {
    const contacts = d.contacts || [];
    let h = "";
    if (state.lastContactSteps && state.lastContactSteps.length) {
      h += `<details class="mb12"><summary class="small muted" style="cursor:pointer">Last waterfall steps</summary><ul class="small muted mt8">${state.lastContactSteps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></details>`;
    }
    h += `<div class="callout info mb12"><b>Waterfall:</b> hiring manager → recruiter → founder. Generic inboxes (careers@, hr@, jobs@…) and ATS vendor domains are always rejected. Pattern-guess emails are clearly marked and are <b>never auto-sent</b> to.</div>`;
    if (!contacts.length) {
      h += `<div class="empty-box mb12">No contacts found yet. Click <b>Find contacts</b> to scan the job description and run the waterfall${d.integrations && d.integrations.hunter ? "" : " (Hunter.io not configured — JD extraction + free patterns only)"}.</div>`;
    } else {
      h += contacts.map((c) => {
        const guess = c.email_source === "pattern";
        const li = safeUrl(c.linkedin_url);
        return `<div class="contact-card ${c.is_primary ? "primary" : ""}">
          <div class="contact-head">
            <div><span class="contact-name">${esc(c.name || "Unnamed contact")}</span>${c.is_primary ? ' <span class="pill blue">Primary</span>' : ""} <span class="pill ${c.role === "hiring_manager" ? "purple" : c.role === "recruiter" ? "teal" : c.role === "founder" ? "amber" : "gray"}">${esc(ROLE_LABEL[c.role] || c.role || "Other")}</span></div>
            <div class="row">${c.email ? emailPill(c.email_source) : (li ? '<span class="pill outline">LinkedIn only</span>' : "")}</div>
          </div>
          ${c.title ? `<div class="contact-title">${esc(c.title)}</div>` : ""}
          <div class="contact-line">${c.email ? `✉️ <b class="${guess ? "email-guess" : ""}">${esc(c.email)}</b>${c.email_confidence ? ` <span class="muted small">· confidence ${Math.round((c.email_confidence || 0) * 100)}%</span>` : ""}` : `<span class="muted">No email found</span>`}${c.phone ? ` · 📞 ${esc(c.phone)}` : ""}</div>
          ${li ? `<div class="contact-line">🔗 ${link(li, "LinkedIn profile ↗")}</div>` : ""}
          ${c.notes ? `<div class="contact-notes">${esc(c.notes)}</div>` : ""}
          <div class="contact-notes">Source: ${esc(c.source || "—")}${c.email_source ? ` · email: ${esc(SOURCE_LABEL[c.email_source] || c.email_source)}` : ""}</div>
        </div>`;
      }).join("");
    }
    if ((d.search_links || []).length) {
      h += `<h4>Manual lookup links</h4><div class="links-box">${d.search_links.map((l) => `<div>${link(l.url, "🔎 " + l.label + " ↗")}</div>`).join("")}</div>`;
    }
    h += `<div class="divider"></div><h4>Add a contact manually</h4>
      <form id="manual-contact-form">
        <div class="form-row"><label class="field"><span>Name</span><input type="text" name="name" placeholder="e.g. Priya Sharma"></label>
        <label class="field"><span>Title</span><input type="text" name="title" placeholder="e.g. Director of Product"></label></div>
        <div class="form-row-3"><label class="field"><span>Role</span><select name="role"><option value="">Auto-detect from title</option><option value="hiring_manager">Hiring manager</option><option value="recruiter">Recruiter</option><option value="founder">Founder</option><option value="other">Other</option></select></label>
        <label class="field"><span>Email</span><input type="email" name="email" placeholder="name@company.com"></label>
        <label class="field"><span>LinkedIn URL</span><input type="url" name="linkedin_url" placeholder="https://linkedin.com/in/…"></label></div>
        <label class="row small" style="gap:6px;margin-bottom:10px"><input type="checkbox" name="is_primary" style="width:auto"> Make this the primary contact (used for the application draft)</label>
        <button class="btn primary sm" type="submit">Add contact</button>
        <span class="small muted" style="margin-left:8px">The draft's recipient updates the next time documents are tailored or revised.</span>
      </form>`;
    return h;
  }
  function bindContacts() {
    const form = $("#manual-contact-form");
    if (form) form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const fd = new FormData(form);
      const body = Object.fromEntries(fd.entries());
      body.is_primary = !!form.querySelector('[name="is_primary"]').checked;
      const res = await run("Adding contact…", () => api(`/api/jobs/${state.detail.job.id}/contacts/manual`, { method: "POST", body }));
      if (!res) return;
      applyPayload(res); renderJobDetail(); toast("Contact added.", "success");
    });
  }

  function outreachCardHtml(o, d) {
    const integ = d.integrations || {};
    const isFollow = o.kind === "followup";
    const label = isFollow ? `Follow-up +${o.followup_day} day${o.followup_day === 1 ? "" : "s"}` : "Application";
    const showBody = !!state.showOutreachBody[o.id];
    let actions = "";
    if (o.status === "pending") {
      actions += `<button class="btn primary sm" data-oa="approve" data-oid="${o.id}">Approve</button>`;
      actions += `<button class="btn sm" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    } else if (o.status === "approved") {
      if (o.gmail_url) actions += `<a class="btn primary sm" href="${esc(o.gmail_url)}" target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>`;
      actions += `<button class="btn success sm" data-oa="mark-sent" data-oid="${o.id}" title="Click after you sent it from Gmail">Mark sent</button>`;
      actions += `<button class="btn sm" data-oa="send" data-oid="${o.id}" ${integ.smtp ? "" : 'disabled title="Configure SMTP in .env to send from here"'}>Send via SMTP</button>`;
      actions += `<button class="btn sm" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    } else if (o.status === "failed") {
      actions += `<button class="btn success sm" data-oa="send" data-oid="${o.id}" ${integ.smtp ? "" : 'disabled title="SMTP not configured"'}>Retry SMTP send</button>`;
      if (o.gmail_url) actions += `<a class="btn sm" href="${esc(o.gmail_url)}" target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>`;
      actions += `<button class="btn sm" data-oa="mark-sent" data-oid="${o.id}">Mark sent</button>`;
      actions += `<button class="btn sm" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    } else if (o.status === "sent") {
      if (o.gmail_url) actions += `<a class="btn xs" href="${esc(o.gmail_url)}" target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>`;
    }
    return `<div class="outreach-card">
      <div class="contact-head">
        <div class="row wrap"><span class="pill ${isFollow ? "purple" : "blue"}">${esc(label)}</span>${outreachPill(o.status)}${o.scheduled_for ? `<span class="pill outline" title="Scheduled / due date">${isFollow ? "due" : "date"} ${esc(fmtDate(o.scheduled_for))}</span>` : ""}${o.sent_at ? `<span class="pill green" title="${esc(fmtDateTime(o.sent_at))}">sent ${esc(fmtDateTime(o.sent_at))}</span>` : ""}</div>
      </div>
      <div class="subject">${esc(o.subject || "(no subject)")}</div>
      <div class="recipient">To: <b>${esc(o.recipient || "(no recipient email — add a contact or use the job link)")}</b>${o.channel ? ` · via ${esc(o.channel)}` : ""}</div>
      ${o.notes ? `<div class="notes">${esc(o.notes)}</div>` : ""}
      ${o.error ? `<div class="error">⚠ ${esc(o.error)}</div>` : ""}
      ${actions ? `<div class="outreach-actions">${actions}</div>` : ""}
      ${o.body ? `<div class="mt8"><button class="btn-link small" data-toggle-body="${o.id}">${showBody ? "Hide message" : "Show message"}</button></div>${showBody ? `<div class="body-preview">${esc(o.body)}</div>` : ""}` : ""}
    </div>`;
  }
  function bindOutreach(root) {
    const appliedBtn = $("#btn-outreach-applied", root);
    if (appliedBtn) appliedBtn.addEventListener("click", () => $("#btn-applied").click());
    $$("[data-toggle-body]", root).forEach((b) => b.addEventListener("click", () => {
      const id = b.dataset.toggleBody; state.showOutreachBody[id] = !state.showOutreachBody[id]; renderDetailBody();
    }));
    $$("[data-oa]", root).forEach((b) => b.addEventListener("click", async () => {
      const oid = Number(b.dataset.oid), action = b.dataset.oa;
      if (action === "skip" && !confirm("Skip this draft? Follow-ups are cancelled if it is the application draft.")) return;
      if (action === "skip") {
        const res = await run("Skipping draft…", () => api(`/api/outreach/${oid}/skip`, { method: "POST", body: {} }));
        if (!res) return; applyPayload(res); renderJobDetail(); await loadJobs(true); toast("Draft skipped.", "success"); return;
      }
      const labels = { approve: "Approving draft…", send: "Sending email via SMTP…", "mark-sent": "Marking as sent…" };
      const res = await run(labels[action] || "Working…", () => api(`/api/outreach/${oid}/${action}`, { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); renderJobDetail(); await loadJobs(true);
      toast(action === "send" ? "Sent via SMTP." : action === "mark-sent" ? "Marked sent — follow-ups scheduled." : "Approved — ready to send.", "success");
    }));
  }
  function detailOutreachHtml(d) {
    const rows = d.outreach || [];
    const integ = d.integrations || {};
    let h = "";
    if (!integ.smtp) h += `<div class="callout warn mb12"><b>SMTP is not configured</b>, so nothing can be auto-sent from here. Approve a draft, click <b>Open in Gmail</b> (pre-filled recipient, subject and body), send it, then click <b>Mark sent</b> so follow-ups get scheduled.</div>`;
    else h += `<div class="callout info mb12">SMTP is configured${integ.smtp_from ? ` (from <b>${esc(integ.smtp_from)}</b>)` : ""}. You can send approved drafts directly, or open them in Gmail and mark sent manually.</div>`;
    if (!rows.length) {
      h += `<div class="empty-box">No application draft yet. Tailor the resume &amp; cover letter — a draft is prepared automatically using the primary contact, and the sending policy (<b>${esc((state.overview && state.overview.runtime && state.overview.runtime.sending_mode) || "approve")}</b> mode) decides whether it waits for approval.</div>`;
      return h;
    }
    const apps = rows.filter((o) => o.kind === "application");
    const follows = rows.filter((o) => o.kind === "followup");
    h += `<h4>Application draft</h4>` + (apps.length ? apps.map((o) => outreachCardHtml(o, d)).join("") : `<div class="empty-box mb12">No application draft yet.</div>`);
    h += `<h4>Follow-ups (+3 / +5 / +7 days after sending)</h4>` + (follows.length ? follows.map((o) => outreachCardHtml(o, d)).join("") : `<div class="empty-box">Follow-ups are scheduled automatically once an application is sent (or marked sent). They are cancelled if the job is marked replied / interview / offer / rejected / skipped / archived.</div>`);
    h += `<div class="row wrap mt12"><button class="btn sm" id="btn-outreach-applied">Mark applied manually (no draft)</button><span class="small muted">Creates a sent record and schedules follow-ups.</span></div>`;
    return h;
  }

  // ------------------------------------------------------------------ approvals tab
  async function loadApprovals(quiet) {
    const el = $("#panel-approvals");
    let data;
    try { data = await api("/api/outreach?kind=application&limit=500"); }
    catch (e) { if (!quiet) toast(e.message, "error"); return; }
    const apps = data.outreach || [];
    state.approvals = apps;
    const pending = apps.filter((o) => o.status === "pending");
    const approved = apps.filter((o) => o.status === "approved" || o.status === "failed");
    const sent = apps.filter((o) => o.status === "sent").slice(0, 12);
    const rt = (state.overview && state.overview.runtime) || {};
    const integ = (state.overview && state.overview.integrations) || {};
    el.innerHTML = `
      <div class="row wrap mb12">
        <div><h2 style="font-size:18px">Approvals &amp; sending</h2><div class="small muted">Sending mode: <b>${esc(rt.sending_mode || "approve")}</b> · ${esc(modeDescription(rt.sending_mode || "approve", rt))}</div></div>
        <div class="spacer"></div>
        <button class="btn sm" id="appr-open-settings">Change sending mode</button>
        <button class="btn sm" id="appr-policy" title="Re-run the sending policy for pending drafts (e.g. after changing mode)">Run policy on pending</button>
        <button class="btn sm" id="appr-digest">Send digest</button>
        <a class="btn sm" href="/api/digest/preview" target="_blank" rel="noopener">Preview digest ↗</a>
      </div>
      ${!integ.smtp ? `<div class="callout warn mb12">SMTP is not configured. Drafts stay in <b>Approved — ready</b> with a 1-click Gmail link; click <b>Mark sent</b> after sending so follow-ups are scheduled.</div>` : ""}
      <div class="approval-cols">
        <div><div class="col-head"><h3>Needs approval</h3><span class="pill gray">${pending.length}</span></div>${pending.map((o) => approvalCardHtml(o)).join("") || '<div class="empty-box">Nothing waiting for approval. Tailor a job to create a draft.</div>'}</div>
        <div><div class="col-head"><h3>Approved — ready to send</h3><span class="pill teal">${approved.length}</span></div>${approved.map((o) => approvalCardHtml(o)).join("") || '<div class="empty-box">Nothing approved and waiting to be sent.</div>'}</div>
        <div><div class="col-head"><h3>Recently sent</h3><span class="pill green">${apps.filter((o) => o.status === "sent").length}</span></div>${sent.map((o) => approvalCardHtml(o)).join("") || '<div class="empty-box">Nothing sent yet.</div>'}</div>
      </div>`;
    $("#appr-open-settings").addEventListener("click", () => setTab("settings"));
    $("#appr-digest").addEventListener("click", doDigest);
    $("#appr-policy").addEventListener("click", async () => {
      const res = await run("Applying sending policy to pending drafts…", () => api("/api/policy/apply", { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); loadApprovals(true); toast(`Policy applied to ${(res.results || []).length} pending draft(s).`, "success");
    });
    bindApprovalActions(el);
  }
  function approvalCardHtml(o) {
    const integ = (state.overview && state.overview.integrations) || {};
    const showBody = !!state.showOutreachBody[o.id];
    let actions = `<button class="btn xs" data-open-job="${o.job_id}">Open job</button>`;
    if (o.status === "pending") actions += `<button class="btn primary xs" data-oa="approve" data-oid="${o.id}">Approve</button><button class="btn xs" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    else if (o.status === "approved" || o.status === "failed") {
      if (o.gmail_url) actions += `<a class="btn primary xs" href="${esc(o.gmail_url)}" target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>`;
      actions += `<button class="btn success xs" data-oa="mark-sent" data-oid="${o.id}">Mark sent</button>`;
      if (o.status === "failed") actions += `<button class="btn xs" data-oa="send" data-oid="${o.id}" ${integ.smtp ? "" : "disabled"}>Retry SMTP send</button>`;
      else actions += `<button class="btn xs" data-oa="send" data-oid="${o.id}" ${integ.smtp ? "" : 'disabled title="SMTP not configured"'}>Send via SMTP</button>`;
      actions += `<button class="btn xs" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    } else if (o.status === "sent") {
      if (o.gmail_url) actions += `<a class="btn xs" href="${esc(o.gmail_url)}" target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>`;
    }
    return `<div class="approval-card">
      <div class="contact-head">
        <div><div class="contact-name">${esc(o.job_title)}</div><div class="contact-title">${esc(o.company_name)}</div></div>
        <div class="row">${scorePill(o.job_score)}</div>
      </div>
      <div class="approval-meta">${outreachPill(o.status)}${o.job_status ? statusPill(o.job_status) : ""}${o.sent_at ? `<span class="pill green">${esc(fmtDateTime(o.sent_at))}</span>` : ""}${o.scheduled_for && o.status !== "sent" ? `<span class="pill outline">${esc(fmtDate(o.scheduled_for))}</span>` : ""}</div>
      <div class="subject" style="font-weight:600;font-size:13px">${esc(o.subject || "(no subject)")}</div>
      <div class="recipient">To: <b>${esc(o.recipient || "(no recipient — add a manual contact then re-tailor)")}</b></div>
      ${o.notes ? `<div class="notes small muted" style="margin-top:4px">${esc(o.notes)}</div>` : ""}
      ${o.error ? `<div class="error small" style="color:var(--red);margin-top:4px">⚠ ${esc(o.error)}</div>` : ""}
      <div class="outreach-actions">${actions}</div>
      ${o.body ? `<div class="mt8"><button class="btn-link small" data-toggle-body="${o.id}">${showBody ? "Hide message" : "Show message"}</button></div>${showBody ? `<div class="body-preview">${esc(o.body)}</div>` : ""}` : ""}
    </div>`;
  }
  function bindApprovalActions(root) {
    $$("[data-open-job]", root).forEach((b) => b.addEventListener("click", () => openJob(Number(b.dataset.openJob))));
    $$("[data-toggle-body]", root).forEach((b) => b.addEventListener("click", () => { const id = b.dataset.toggleBody; state.showOutreachBody[id] = !state.showOutreachBody[id]; loadApprovals(true); }));
    $$("[data-oa]", root).forEach((b) => b.addEventListener("click", async () => {
      const oid = Number(b.dataset.oid), action = b.dataset.oa;
      if (action === "skip" && !confirm("Skip this draft?")) return;
      const res = await run(action === "send" ? "Sending via SMTP…" : action === "approve" ? "Approving…" : action === "mark-sent" ? "Marking sent & scheduling follow-ups…" : "Skipping…", () => api(`/api/outreach/${oid}/${action}`, { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); await loadApprovals(true);
      toast(action === "send" ? "Sent via SMTP." : action === "mark-sent" ? "Marked sent — follow-ups scheduled." : action === "approve" ? "Approved — ready to send." : "Draft skipped.", "success");
    }));
  }

  // ------------------------------------------------------------------ follow-ups tab
  async function loadFollowups(quiet) {
    const el = $("#panel-followups");
    let data;
    try { data = await api("/api/outreach?kind=followup&limit=500"); }
    catch (e) { if (!quiet) toast(e.message, "error"); return; }
    const rows = data.outreach || [];
    state.followups = rows;
    const today = (state.overview && state.overview.today) || new Date().toISOString().slice(0, 10);
    const isDue = (o) => ["pending", "approved"].includes(o.status) && o.scheduled_for && String(o.scheduled_for).slice(0, 10) <= today;
    const due = rows.filter(isDue);
    const upcoming = rows.filter((o) => ["pending", "approved"].includes(o.status) && !isDue(o)).sort((a, b) => String(a.scheduled_for).localeCompare(String(b.scheduled_for)));
    const history = rows.filter((o) => ["sent", "cancelled", "skipped", "failed"].includes(o.status)).slice(0, 30);
    const rt = (state.overview && state.overview.runtime) || {};
    el.innerHTML = `
      <div class="row wrap mb12">
        <div><h2 style="font-size:18px">Follow-ups</h2><div class="small muted">Automatic +3 / +5 / +7 day cadence after an application is sent. Sending mode: <b>${esc(rt.sending_mode || "approve")}</b> — ${rt.sending_mode === "approve" ? "due follow-ups become ready with a Gmail link for you to send." : "due follow-ups to verified recipients auto-send via SMTP when configured; otherwise they get a Gmail link."}</div></div>
        <div class="spacer"></div>
        <button class="btn primary sm" id="fu-run">Process due follow-ups now</button>
      </div>
      <div class="grid-3">
        <div><div class="col-head"><h3>Due now</h3><span class="pill amber">${due.length}</span></div>${due.map(followupCardHtml).join("") || '<div class="empty-box">Nothing due today.</div>'}</div>
        <div><div class="col-head"><h3>Upcoming</h3><span class="pill blue">${upcoming.length}</span></div>${upcoming.map(followupCardHtml).join("") || '<div class="empty-box">No upcoming follow-ups scheduled.</div>'}</div>
        <div><div class="col-head"><h3>History</h3><span class="pill gray">${history.length}</span></div>${history.map(followupCardHtml).join("") || '<div class="empty-box">No sent or cancelled follow-ups yet.</div>'}</div>
      </div>`;
    $("#fu-run").addEventListener("click", async () => {
      const res = await run("Processing due follow-ups…", () => api("/api/followups/run", { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); await loadFollowups(true);
      const n = (res.results || []).length;
      toast(n ? `Processed ${n} due follow-up(s).` : "No follow-ups are due today.", n ? "success" : "warn");
    });
    bindApprovalActions(el);
  }
  function followupCardHtml(o) {
    const integ = (state.overview && state.overview.integrations) || {};
    const showBody = !!state.showOutreachBody[o.id];
    let actions = `<button class="btn xs" data-open-job="${o.job_id}">Open job</button>`;
    if (o.status === "pending") actions += `<button class="btn primary xs" data-oa="approve" data-oid="${o.id}">Approve now</button><button class="btn xs" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    else if (o.status === "approved") {
      if (o.gmail_url) actions += `<a class="btn primary xs" href="${esc(o.gmail_url)}" target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>`;
      actions += `<button class="btn success xs" data-oa="mark-sent" data-oid="${o.id}">Mark sent</button>`;
      actions += `<button class="btn xs" data-oa="send" data-oid="${o.id}" ${integ.smtp ? "" : 'disabled title="SMTP not configured"'}>Send via SMTP</button>`;
      actions += `<button class="btn xs" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    } else if (o.status === "failed") {
      actions += `<button class="btn success xs" data-oa="send" data-oid="${o.id}" ${integ.smtp ? "" : "disabled"}>Retry SMTP send</button>`;
      if (o.gmail_url) actions += `<a class="btn xs" href="${esc(o.gmail_url)}" target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>`;
      actions += `<button class="btn xs" data-oa="mark-sent" data-oid="${o.id}">Mark sent</button><button class="btn xs" data-oa="skip" data-oid="${o.id}">Skip</button>`;
    }
    return `<div class="approval-card">
      <div class="contact-head"><div><div class="contact-name">+${esc(o.followup_day)} day${o.followup_day === 1 ? "" : "s"} · ${esc(o.job_title)}</div><div class="contact-title">${esc(o.company_name)}</div></div>${outreachPill(o.status)}</div>
      <div class="approval-meta">${o.scheduled_for ? `<span class="pill outline">${o.status === "sent" ? "was due" : "due"} ${esc(fmtDate(o.scheduled_for))}</span>` : ""}${o.sent_at ? `<span class="pill green">sent ${esc(fmtDateTime(o.sent_at))}</span>` : ""}${o.job_status && ["replied", "interview", "offer", "rejected"].includes(o.job_status) ? statusPill(o.job_status) : ""}</div>
      <div class="recipient small">To: <b>${esc(o.recipient || "(no recipient)")}</b></div>
      <div class="small muted" style="margin-top:3px">${esc(o.subject || "")}</div>
      ${o.notes ? `<div class="notes small muted" style="margin-top:4px">${esc(o.notes)}</div>` : ""}
      ${o.error ? `<div class="small" style="color:var(--red);margin-top:4px">⚠ ${esc(o.error)}</div>` : ""}
      <div class="outreach-actions">${actions}</div>
      ${o.body ? `<div class="mt8"><button class="btn-link small" data-toggle-body="${o.id}">${showBody ? "Hide message" : "Show message"}</button></div>${showBody ? `<div class="body-preview">${esc(o.body)}</div>` : ""}` : ""}
    </div>`;
  }

  // ------------------------------------------------------------------ signals tab
  async function loadSignals(quiet) {
    const el = $("#panel-signals");
    let data;
    try { data = await api("/api/signals?limit=120"); }
    catch (e) { if (!quiet) toast(e.message, "error"); return; }
    const rows = data.signals || [];
    state.signals = rows;
    el.innerHTML = `
      <div class="row wrap mb12">
        <div><h2 style="font-size:18px">Funding signals — hidden-job radar</h2><div class="small muted">Startup funding announcements from RSS feeds. Companies that just raised usually hire PMs before the roles hit the job boards.</div></div>
        <div class="spacer"></div>
        <button class="btn sm" id="sig-check">Check funding feeds now</button>
      </div>
      ${rows.length ? rows.map((s) => `<div class="signal-card">
          <div class="contact-head">
            <div><span class="contact-name">${link(s.link, s.title, "", "Open article")}</span>${s.company_guess ? ` <span class="pill purple" title="Company guessed from headline">${esc(s.company_guess)}</span>` : ""}</div>
            <div class="small muted nowrap">${esc(s.source || "rss")} · ${esc(s.published_at || fmtDate(s.created_at))}</div>
          </div>
          ${s.summary ? `<div class="contact-notes">${esc(s.summary)}</div>` : ""}
          <div class="row wrap mt8">${(s.matched_keywords || "").split(",").map((k) => k.trim()).filter(Boolean).map((k) => `<span class="kw">${esc(k)}</span>`).join("")}<span class="spacer"></span><button class="btn xs" data-add-signal-company="${esc(s.company_guess || "")}">Find their job board →</button></div>
        </div>`).join("") : '<div class="empty-box">No funding signals stored yet. Run a scan (funding feeds are included by default) or click <b>Check funding feeds now</b>.</div>'}`;
    $("#sig-check").addEventListener("click", async () => {
      const res = await run("Fetching funding RSS feeds…", () => api("/api/funding/check", { method: "POST", body: {} }));
      if (!res) return;
      applyPayload(res); await loadSignals(true);
      toast(`Funding check: ${res.new} new of ${res.matched} matched item(s).${(res.errors || []).length ? " " + res.errors.length + " feed(s) failed." : ""}`, "success", 6000);
    });
    $$("[data-add-signal-company]").forEach((b) => b.addEventListener("click", () => {
      const guess = b.dataset.addSignalCompany;
      setTab("companies");
      setTimeout(() => {
        const inp = $("#company-name"); if (inp) { inp.value = guess; inp.focus(); }
        toast(`Add ${guess || "the company"} in the Companies tab using its careers URL or ATS slug.`, "success", 5000);
      }, 60);
    }));
  }

  // ------------------------------------------------------------------ companies tab
  async function loadCompanies(quiet) {
    const el = $("#panel-companies");
    let data;
    try { data = await api("/api/companies"); }
    catch (e) { if (!quiet) toast(e.message, "error"); return; }
    const rows = data.companies || [];
    state.companies = rows;
    el.innerHTML = `
      <div class="card mb12">
        <div class="card-head"><h3>Add a company board</h3><span class="sub">Paste the careers page URL and we'll detect Greenhouse / Ashby / Lever / Workable / Recruitee — or enter the ATS + slug manually.</span></div>
        <div class="card-body">
          <form id="add-company-form">
            <div class="form-row">
              <label class="field"><span>Careers page or job board URL (auto-detect)</span><input type="url" name="url" id="company-url" placeholder="https://company.com/careers or https://jobs.ashbyhq.com/company"></label>
              <label class="field"><span>Company name</span><input type="text" name="name" id="company-name" placeholder="e.g. Acme AI"></label>
            </div>
            <div class="form-row-3">
              <label class="field"><span>ATS (manual, optional)</span><select name="ats"><option value="">— choose ATS —</option><option value="greenhouse">Greenhouse</option><option value="ashby">Ashby</option><option value="lever">Lever</option><option value="workable">Workable</option><option value="recruitee">Recruitee</option></select></label>
              <label class="field"><span>Board slug</span><input type="text" name="slug" placeholder="e.g. acme"></label>
              <label class="field"><span>Domain (for email lookup)</span><input type="text" name="domain" placeholder="acme.com"></label>
            </div>
            <div class="form-row">
              <label class="field"><span>Tier / note</span><input type="text" name="tier" placeholder="e.g. India scale-up, AI-native"></label>
              <label class="field"><span>Careers URL (optional if auto-detected)</span><input type="url" name="careers_url" placeholder="https://…"></label>
            </div>
            <button class="btn primary" type="submit">Add company</button>
            <span class="small muted" style="margin-left:8px">Adding a company only registers its board; click <b>Scan now</b> to fetch its jobs (pre-filtered locally before any AI call).</span>
          </form>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><h3>Company boards <span class="pill gray">${rows.length}</span></h3><div class="row"><input type="search" id="company-search" placeholder="Filter companies…" style="width:220px"><button class="btn sm" id="companies-scan">Scan now</button></div></div>
        <div class="table-wrap"><table class="data" id="companies-table">
          <thead><tr><th>Company</th><th>Board</th><th>Domain / careers</th><th>Tier</th><th>Active</th><th>Last scan</th><th>Result</th><th></th></tr></thead>
          <tbody>${rows.map(companyRowHtml).join("") || '<tr><td colspan="8" class="muted" style="padding:22px;text-align:center">No companies yet.</td></tr>'}</tbody>
        </table></div>
      </div>`;
    $("#add-company-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      const body = Object.fromEntries(new FormData(form).entries());
      if (!body.url && !(body.ats && body.slug)) { toast("Paste a careers URL, or choose an ATS and enter the board slug.", "warn"); return; }
      const res = await run("Detecting ATS board and verifying it…", () => api("/api/companies", { method: "POST", body }));
      if (!res) return;
      applyPayload(res);
      await loadCompanies(true);
      toast(`${res.existed ? "Updated" : "Added"} ${res.company.name} (${res.company.ats}: ${res.company.slug}). ${(res.steps || []).join(" ")}`, "success", 6000);
    });
    const search = $("#company-search");
    if (search) search.addEventListener("input", () => {
      const q = search.value.trim().toLowerCase();
      $$("#companies-table tbody tr").forEach((tr) => {
        const hay = (tr.dataset.search || "").toLowerCase();
        tr.style.display = !q || hay.includes(q) ? "" : "none";
      });
    });
    $$("#companies-table [data-toggle-company]").forEach((btn) => btn.addEventListener("click", async () => {
      const cid = Number(btn.dataset.toggleCompany);
      const c = state.companies.find((x) => x.id === cid);
      if (!c) return;
      const res = await run("Updating company…", () => api(`/api/companies/${cid}`, { method: "POST", body: { active: !c.active } }));
      if (!res) return; applyPayload(res); await loadCompanies(true); toast(`${c.name} ${!c.active ? "activated" : "paused"}.`, "success");
    }));
    $$("#companies-table [data-rescan]").forEach((btn) => btn.addEventListener("click", async () => {
      const cname = btn.dataset.rescan;
      const res = await run(`Re-checking ${cname}…`, () => api("/api/scan", { method: "POST", body: {} }));
      if (!res) return; applyPayload(res); await loadCompanies(true);
      const row = (res.stats.per_company || []).find((p) => p.name === cname);
      if (row) toast(row.ok ? `${cname}: fetched ${row.fetched}, new ${row.new}, filtered out ${row.filtered_out}.` : `${cname} failed: ${row.error}`, row.ok ? "success" : "error", 6000);
      else toast(res.stats.summary || "Scan complete", "success", 6000);
    }));
    $$("#companies-table [data-delete-company]").forEach((btn) => btn.addEventListener("click", async () => {
      const cid = Number(btn.dataset.deleteCompany);
      const c = state.companies.find((x) => x.id === cid);
      if (!c || !confirm(`Remove ${c.name} (board only; existing jobs are kept)?`)) return;
      const res = await run("Removing company…", () => api(`/api/companies/${cid}`, { method: "DELETE" }));
      if (!res) return; applyPayload(res); await loadCompanies(true); toast(`Removed ${c.name}.`, "success");
    }));
    const scanBtn = $("#companies-scan"); if (scanBtn) scanBtn.addEventListener("click", doScan);
  }
  function companyRowHtml(c) {
    const careers = safeUrl(c.careers_url || "");
    const domain = safeUrl(c.domain ? "https://" + c.domain : "");
    const st = c.last_scan_status === "ok" ? `<span class="pill green">ok</span>` : c.last_scan_status === "error" ? `<span class="pill red" title="${esc(c.last_error || "")}">error</span>` : '<span class="pill gray">not scanned</span>';
    return `<tr data-search="${esc([c.name, c.ats, c.slug, c.domain, c.tier, c.notes].join(" "))}">
      <td><b>${esc(c.name)}</b>${c.notes ? `<div class="small muted">${esc(c.notes)}</div>` : ""}</td>
      <td><span class="pill blue">${esc(c.ats)}</span> <span class="mono">${esc(c.slug)}</span></td>
      <td class="small">${domain ? link(domain, c.domain + " ↗") : "—"}${careers ? `<br>${link(careers, "careers page ↗")}` : ""}</td>
      <td class="small muted">${esc(c.tier || "—")}</td>
      <td><button class="btn xs ${c.active ? "success" : ""}" data-toggle-company="${c.id}">${c.active ? "Active" : "Paused"}</button></td>
      <td class="small muted nowrap">${c.last_scan_at ? esc(timeAgo(c.last_scan_at)) : "—"}</td>
      <td class="small">${st} ${c.last_scan_status === "ok" ? `<span class="muted">${c.last_scan_count || 0} jobs · ${c.last_scan_new || 0} new</span>` : c.last_scan_status === "error" ? `<span class="muted" title="${esc(c.last_error || "")}">${esc(String(c.last_error || "").slice(0, 60))}</span>` : ""}</td>
      <td class="nowrap"><button class="btn xs" data-rescan="${esc(c.name)}" title="Runs a full scan; see the toast for this company's result">Re-check</button> <button class="icon-btn" data-delete-company="${c.id}" title="Remove company">🗑</button></td>
    </tr>`;
  }

  // ------------------------------------------------------------------ activity tab
  async function loadActivity(quiet) {
    const el = $("#panel-activity");
    let data;
    try { data = await api("/api/activity?limit=200"); }
    catch (e) { if (!quiet) toast(e.message, "error"); return; }
    const rows = data.activity || [];
    el.innerHTML = `<div class="card"><div class="card-head"><h3>Activity log</h3><span class="sub">${rows.length} most recent event(s)</span></div><div class="card-body"><div class="feed">${rows.map(feedItemHtml).join("") || '<div class="empty-box">No activity yet.</div>'}</div></div></div>`;
    $$("[data-open-job]", el).forEach((b) => b.addEventListener("click", (ev) => { ev.preventDefault(); openJob(Number(b.dataset.openJob)); }));
  }

  // ------------------------------------------------------------------ settings tab
  async function loadSettings(quiet) {
    const el = $("#panel-settings");
    let data;
    try { data = await api("/api/settings"); }
    catch (e) { if (!quiet) toast(e.message, "error"); return; }
    state.settings = data;
    const rt = data, integ = data.integrations || {}, prov = data.providers || {};
    const modes = [
      ["approve", "Approve", "Every application and follow-up waits for your approval. Nothing is ever sent without a click. (Default)"],
      ["hybrid", "Hybrid", `Auto-approve strong matches with fit score ≥ ${data.hybrid_min_score} and send via SMTP when configured; follow-ups auto-send when due. Weaker matches wait for approval.`],
      ["autopilot", "Autopilot", `Auto-approve and send up to ${data.autopilot_daily_cap} applications per weekday (Mon–Fri); follow-ups auto-send when due. Never sends to unverified pattern-guess emails.`],
    ];
    const provRows = [];
    provRows.push(`<div class="check-item"><span class="check-dot ${prov.ollama && prov.ollama.reachable ? "on" : "off"}"></span><div><b>Ollama (local)</b><div class="small muted">${prov.ollama ? (prov.ollama.reachable ? `Ready · selected model ${esc(prov.ollama.selected_model)} (${esc(prov.ollama.url)})` : `Not reachable at ${esc(prov.ollama.url)} — ${esc(prov.ollama.error || "start ollama serve")}`) : "disabled"}</div></div></div>`);
    provRows.push(`<div class="check-item"><span class="check-dot ${prov.gemini && prov.gemini.configured ? "on" : "off"}"></span><div><b>Gemini</b><div class="small muted">${prov.gemini && prov.gemini.configured ? `Configured (${esc(prov.gemini.key_kind)} key) · ${esc(prov.gemini.model)}${(prov.gemini.fallbacks || []).length ? " → " + esc(prov.gemini.fallbacks.join(" → ")) : ""}` : "GEMINI_API_KEY not set"}</div></div></div>`);
    provRows.push(`<div class="check-item"><span class="check-dot ${prov.openrouter && prov.openrouter.configured ? "on" : "off"}"></span><div><b>OpenRouter (free-tier fallback)</b><div class="small muted">${prov.openrouter && prov.openrouter.configured ? `${(prov.openrouter.models || []).length} free model(s): ${esc((prov.openrouter.models || []).slice(0, 3).join(", "))}…` : "OPENROUTER_API_KEY not set"}</div></div></div>`);
    provRows.push(`<div class="check-item"><span class="check-dot on"></span><div><b>Zero-token heuristic</b><div class="small muted">Always available as the final fallback — never fails, never costs tokens.</div></div></div>`);

    el.innerHTML = `
      <div class="grid-2">
        <div>
          <div class="card mb12">
            <div class="card-head"><h3>Sending mode</h3><span class="sub">Stored in the local database; overrides SENDING_MODE from .env</span></div>
            <div class="card-body">
              <div class="mode-cards">${modes.map(([k, title, desc]) => `<label class="mode-card ${rt.sending_mode === k ? "selected" : ""}" data-mode="${k}"><input type="radio" name="mode" value="${k}" ${rt.sending_mode === k ? "checked" : ""}><h4>${esc(title)} ${rt.sending_mode === k ? '<span class="pill blue">active</span>' : ""}</h4><p>${esc(desc)}</p></label>`).join("")}</div>
              <div class="form-row mt12">
                <label class="field"><span>Autopilot daily cap (applications per weekday)</span><input type="number" id="set-cap" min="0" max="100" value="${esc(rt.autopilot_daily_cap)}"></label>
                <div class="field"><span class="small muted" style="display:block;font-weight:600;margin-bottom:4px">Status today</span><div class="small">${esc(rt.autopilot_used_today || 0)} of ${esc(rt.autopilot_daily_cap)} autopilot send(s) used today · allowed weekdays: ${esc((rt.autopilot_weekdays || []).map((d) => ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d]).join(", "))}</div></div>
              </div>
              <div class="row wrap mt8"><button class="btn primary" id="set-save">Save sending policy</button><span class="small muted">Saving re-runs the policy on pending drafts (pending drafts may be auto-approved/sent per the new mode).</span></div>
              <div class="callout info small mt12">Follow-ups are scheduled at ${(rt.followup_days || [3, 5, 7]).map((d) => "+" + d + "d").join(" / ")} after an application is sent. Hybrid threshold: fit score ≥ ${esc(rt.hybrid_min_score)}.</div>
            </div>
          </div>
          <div class="card mb12">
            <div class="card-head"><h3>AI provider chain</h3><span class="sub">Active first choice: <b>${esc(prov.active || "heuristic")}</b> · order: ${esc((prov.order || []).join(" → ") || "heuristic")}</span></div>
            <div class="card-body"><div class="check-grid" style="grid-template-columns:1fr">${provRows.join("")}</div><p class="small muted mt8">Every LLM call falls back through this chain; on any error or missing configuration the zero-token heuristic finishes the job.</p></div>
          </div>
          <div class="card mt12">
            <div class="card-head"><h3>Local pre-filter (saves tokens)</h3><span class="sub">Jobs must pass before any LLM call</span></div>
            <div class="card-body"><dl class="kv small">
              <dt>Target titles</dt><dd>${esc((rt.target_titles || []).join(", "))}</dd>
              <dt>Excluded title terms</dt><dd>${esc((rt.exclude_titles || []).join(", "))}</dd>
              <dt>Target locations</dt><dd>${(rt.target_locations || []).length ? esc(rt.target_locations.join(", ")) : "No location filter (all locations)"}</dd>
              <dt>Resume</dt><dd>${esc(integ.resume_path || "resume/base_resume.md")} <span class="pill ${integ.base_resume ? "green" : "red"}">${integ.base_resume ? "found" : "missing"}</span></dd>
              <dt>Output folder</dt><dd><code>${esc(integ.output_dir || "output")}</code></dd>
              <dt>Database</dt><dd><code>${esc(integ.db_path || "data/jobsearch.db")}</code></dd>
            </dl></div>
          </div>
          ${(() => {
            const jb = data.job_boards || {};
            const srcs = jb.sources || [];
            const names = srcs.map((s) => JOB_BOARD_NAMES[s] || s);
            const srcRow = (label, hint) => `<div class="check-item"><span class="check-dot ${names.includes(label) ? "on" : "off"}"></span><div><b>${esc(label)}</b><div class="small muted">${esc(hint)}</div></div></div>`;
            return `<div class="card mt12">
              <div class="card-head"><h3>Public job boards</h3><span class="sub">${jb.enabled ? "Included in Scan now" : "Off (SCAN_INCLUDE_AGGREGATORS=false)"}</span></div>
              <div class="card-body">
                <div class="check-grid" style="grid-template-columns:1fr">
                  ${srcRow("LinkedIn", "Guest job search + job descriptions. May rate-limit (HTTP 429); partial results are kept.")}
                  ${srcRow("Wellfound", "Public product-manager role pages + JobPosting details for roles passing the pre-filter.")}
                  ${srcRow("Indeed", jb.indeed_cookie_configured ? "INDEED_COOKIE set for your own browser session (RSS + job page)." : "Best-effort only. Cloudflare usually returns HTTP 403 unless you set INDEED_COOKIE in .env from your own browser session.")}
                </div>
                <dl class="kv small mt12">
                  <dt>Keywords</dt><dd>${esc((jb.keywords || []).join(", ") || "Product Manager")}</dd>
                  <dt>Location</dt><dd>${esc(jb.location || "India")}</dd>
                  <dt>Depth</dt><dd>${esc(jb.pages || 1)} search page(s) per board · posted within ${esc(jb.recent_days || 14)} day(s)</dd>
                  <dt>Limits</dt><dd>Up to ${esc(jb.max_jobs || 40)} listing(s) per board · ${jb.fetch_details === false ? "descriptions skipped" : `up to ${esc(jb.max_details ?? 10)} detail page(s)`} · ${esc(jb.detail_budget_sec || 45)}s detail budget per board</dd>
                </dl>
                <div class="row wrap mt8"><button class="btn sm" id="set-scan-boards">Scan job boards now</button><span class="small muted">LinkedIn · Wellfound · Indeed (skips ATS boards)</span></div>
                <p class="small muted mt8">Public unauthenticated pages only — no login, CAPTCHA bypass or cookie extraction. Configure with <code>AGGREGATOR_*</code>, <code>SCAN_INCLUDE_AGGREGATORS</code> and <code>INDEED_COOKIE</code> in <code>.env</code>. A blocked board never stops the rest of the scan.</p>
              </div>
            </div>`;
          })()}
        </div>
        <div>
          <div class="card mb12">
            <div class="card-head"><h3>Integrations</h3><span class="sub">Configure in <code>.env</code> (copy from <code>.env.example</code>)</span></div>
            <div class="card-body"><div class="check-grid" style="grid-template-columns:1fr">
              ${[["SMTP email", integ.smtp, integ.smtp ? `From ${integ.smtp_from || "configured"}; digest to ${(integ.digest_to || []).join(", ") || "self"}` : "Not configured — Gmail compose links are used"],
                 ["IMAP replies", integ.imap, integ.imap ? "Inbox polling for #JOB_ID feedback" : "Not configured"],
                 ["Telegram", integ.telegram, integ.telegram ? "Digest mirror enabled" : "Not configured"],
                 ["Hunter.io", integ.hunter, integ.hunter ? "Enabled" : "Not configured (optional)"],
                 ["Serper.dev", integ.serper, integ.serper ? "Enabled" : "Not configured (optional)"],
                 ["Playwright", integ.playwright, integ.playwright ? "Installed — PDF export & auto-fill pre-fill" : "Not installed (optional)"],
              ].map(([l, ok, hint]) => `<div class="check-item"><span class="check-dot ${ok ? "on" : "off"}"></span><div><b>${esc(l)}</b><div class="small muted">${esc(hint)}</div></div></div>`).join("")}
            </div></div>
          </div>
          <div class="card mb12">
            <div class="card-head"><h3>Digest &amp; scheduler</h3></div>
            <div class="card-body"><dl class="kv small">
              <dt>Scheduler</dt><dd>${rt.scheduler_enabled ? `On — ticks every ${esc(rt.scheduler_interval_sec)}s for due follow-ups` : "Off (SCHEDULER_ENABLED=false)"}</dd>
              <dt>Auto digest</dt><dd>${rt.digest_auto ? `On after ${esc(rt.digest_hour)}:00 local` : "Off (sends only when you click Send digest)"}</dd>
              <dt>Last digest date</dt><dd>${esc(rt.last_digest_date || "—")}${rt.last_digest_at ? ` · ${esc(fmtDateTime(rt.last_digest_at))}` : ""}</dd>
            </dl><div class="row wrap mt8"><a class="btn sm" href="/api/digest/preview" target="_blank" rel="noopener">Open digest preview ↗</a><button class="btn sm" id="set-digest">Send digest now</button><button class="btn sm" id="set-replies">Check IMAP replies</button></div></div>
          </div>
          <div class="card">
            <div class="card-head"><h3>How revision by email works</h3></div>
            <div class="card-body small">
              <p>Reply to any daily digest email (or write a new email to yourself) with:</p>
              <div class="body-preview" style="margin:6px 0">#12 emphasize platform strategy, shorten the cover letter, remove blockchain</div>
              <p class="muted">Then run <code>python run.py check-replies</code> (or click <b>Check replies</b> in the header). The latest tailored version for job #12 is revised into vN+1, a <code>changes_vN.md</code> is written, and a confirmation email is sent back. Base resume stays untouched.</p>
              <p class="muted">CLI companions: <code>python run.py serve | scan | digest | check-replies | followups</code>.</p>
            </div>
          </div>
        </div>
      </div>`;
    $$(".mode-card", el).forEach((card) => card.addEventListener("click", () => {
      $$(".mode-card", el).forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected"); const r = card.querySelector("input"); if (r) r.checked = true;
    }));
    $("#set-save").addEventListener("click", async () => {
      const mode = (el.querySelector('input[name="mode"]:checked') || {}).value || "approve";
      const cap = Number($("#set-cap").value);
      if (mode !== "approve" && mode !== "hybrid" && mode !== "autopilot") return;
      if (mode !== "approve" && !confirm(`Switch to ${mode.toUpperCase()} mode? Pending drafts may be auto-approved/sent according to the new policy${mode === "autopilot" ? " (up to " + cap + " per weekday)" : ""}.`)) return;
      const res = await run("Saving sending policy…", () => api("/api/settings", { method: "POST", body: { sending_mode: mode, autopilot_daily_cap: cap, apply_policy: true } }));
      if (!res) return;
      applyPayload(res); await loadSettings(true);
      const acted = (res.policy_results || []).filter((r) => r.action !== "awaiting-approval" && r.action !== "none");
      toast(`Sending mode is now ${res.settings.sending_mode.toUpperCase()}.${acted.length ? ` Policy touched ${acted.length} pending draft(s).` : ""}`, "success", 6000);
      if (acted.length) {
        openModal("Sending policy results", `<ul>${(res.policy_results || []).map((r) => `<li>Job #${esc(r.job_id)} → <b>${esc(r.action)}</b>${r.error ? " — " + esc(r.error) : ""}</li>`).join("")}</ul>`);
      }
    });
    $("#set-digest").addEventListener("click", doDigest);
    $("#set-replies").addEventListener("click", doCheckReplies);
    const sb = $("#set-scan-boards");
    if (sb) sb.addEventListener("click", () => doScanBoards());
  }

  // ------------------------------------------------------------------ boot
  function parseHash() {
    const h = (location.hash || "").replace(/^#/, "");
    const m = h.match(/^job-(\d+)$/);
    if (m) { state.jobs.selectedId = Number(m[1]); return "jobs"; }
    if (["dashboard", "jobs", "approvals", "followups", "signals", "companies", "activity", "settings"].includes(h)) return h;
    return "dashboard";
  }
  function bindGlobal() {
    $$(".tab").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
    $("#brand").addEventListener("click", () => setTab("dashboard"));
    $("#btn-scan").addEventListener("click", doScan);
    $("#btn-digest").addEventListener("click", doDigest);
    $("#btn-replies").addEventListener("click", doCheckReplies);
    $("#btn-activity-jump").addEventListener("click", async () => { await loadOverview(true); await refreshCurrent(true); toast("Refreshed.", "success", 1800); });
    $$("[data-close-modal]").forEach((b) => b.addEventListener("click", closeModal));
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeModal(); });

    let searchTimer = null;
    $("#job-search").addEventListener("input", (ev) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { state.jobs.q = ev.target.value.trim(); loadJobs(); }, 260);
    });
    $("#job-sort").addEventListener("change", (ev) => { state.jobs.sort = ev.target.value; loadJobs(); });
    $("#job-source").addEventListener("change", (ev) => { state.jobs.source = ev.target.value; loadJobs(); });
    $("#jobs-scan-boards").addEventListener("click", () => doScanBoards());
    window.addEventListener("hashchange", () => {
      const tab = parseHash();
      if (tab === "jobs" && state.jobs.selectedId) { setTab("jobs"); }
    });
  }
  async function boot() {
    bindGlobal();
    await loadOverview(true);
    const tab = parseHash();
    setTab(tab);
    // Background polling keeps badges fresh without disturbing typing.
    setInterval(async () => { if (!document.hidden && busyCount === 0) await loadOverview(true); }, 45000);
  }
  document.addEventListener("DOMContentLoaded", boot);
})();
