"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("source-form");
const input = byId("linkedin-url");
const submit = byId("submit-button");
const message = byId("live-message");
const badge = byId("result-status");
const statsWrap = byId("stats-wrap");
const liveStats = byId("live-stats");
const liveLog = byId("live-log");
let currentResult = null;
const TABS = ["overview", "apify", "activity", "json"];

function safeLink(value) {
  try {
    const url = new URL(value);
    if (!["https:", "http:"].includes(url.protocol)) return null;
    const link = document.createElement("a");
    link.href = url.href;
    link.textContent = value;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  } catch {
    return null;
  }
}

function setBadge(label, kind = "neutral") {
  badge.textContent = label;
  badge.className = "badge " + kind;
}

function setStep(activeStage) {
  const order = ["extract", "discover", "verify"];
  const idx = order.indexOf(activeStage);
  order.forEach((name, i) => {
    const el = byId("step-" + name);
    el.classList.remove("active", "done");
    if (activeStage === "complete") el.classList.add("done");
    else if (i < idx) el.classList.add("done");
    else if (i === idx) el.classList.add("active");
  });
}

function setTab(tab) {
  for (const name of TABS) {
    byId(name + "-tab").setAttribute("aria-selected", String(name === tab));
    byId(name + "-panel").hidden = name !== tab;
  }
}

function addDetail(grid, label, value, isUrl = false) {
  const item = document.createElement("div");
  item.className = "detail";
  const caption = document.createElement("span");
  caption.textContent = label;
  item.append(caption);
  const link = isUrl && value ? safeLink(value) : null;
  if (link) {
    item.append(link);
  } else {
    const text = document.createElement("strong");
    text.textContent = value ?? "Not available";
    item.append(text);
  }
  grid.append(item);
}

function renderStats(stats) {
  if (!stats) return;
  statsWrap.hidden = false;
  liveStats.replaceChildren();
  const websiteState = stats.website_verified
    ? { label: "Valid", cls: "ok" }
    : (stats.website_check_detail === "Not checked yet"
      ? { label: "Checking…", cls: "" }
      : { label: "Unverified", cls: "bad" });
  const cards = [
    { label: "Pages fetched", value: `${stats.pages_fetched} / ${stats.page_limit}`, cls: "" },
    { label: "Queue pops", value: `${stats.queue_steps} / ${stats.queue_step_limit}`, cls: "" },
    { label: "JS renders / extracts", value: `${stats.scrapingbee_renders || 0} SB · ${stats.tavily_extractions || 0} TV`, cls: "" },
    { label: "Company website", value: websiteState.label, cls: websiteState.cls },
  ];
  for (const c of cards) {
    const el = document.createElement("div");
    el.className = "stat-card " + c.cls;
    const span = document.createElement("span");
    span.textContent = c.label;
    const strong = document.createElement("strong");
    strong.textContent = c.value;
    el.append(span, strong);
    liveStats.append(el);
  }
  const fetchedBox = byId("fetched-pages-box");
  const fetchedSummary = byId("fetched-pages-summary");
  const fetchedList = byId("fetched-pages-list");
  if (stats.fetched_urls?.length) {
    fetchedBox.hidden = false;
    fetchedSummary.textContent = `Pages actually fetched (${stats.fetched_urls.length} / ${stats.page_limit})`;
    fetchedList.replaceChildren();
    for (const url of stats.fetched_urls) {
      const li = document.createElement("li");
      li.append(safeLink(url) || document.createTextNode(url));
      fetchedList.append(li);
    }
  } else {
    fetchedBox.hidden = true;
  }
}

function renderApifyTab(job) {
  const panel = byId("apify-panel");
  panel.replaceChildren();
  if (!job) {
    const p = document.createElement("p");
    p.className = "result-reason";
    p.textContent = "Waiting for Apify job details…";
    panel.append(p);
    return;
  }
  const grid = document.createElement("div");
  grid.className = "detail-grid";
  addDetail(grid, "Company", job.company);
  addDetail(grid, "Job title", job.title);
  addDetail(grid, "Location", job.location);
  addDetail(grid, "Closed on LinkedIn", job.closed === true ? "Yes (Closed)" : job.closed === false ? "No (Open)" : "Unknown");
  addDetail(grid, "Company website (Apify)", job.company_website, true);
  addDetail(grid, "Company LinkedIn", job.company_linkedin_url, true);
  addDetail(grid, "External apply URL (Apify)", job.external_apply_url, true);
  addDetail(grid, "Job ID", job.job_id);
  panel.append(grid);
  if (job.description) {
    const h = document.createElement("h3");
    h.textContent = `LinkedIn job description (${job.description.length} chars)`;
    const pre = document.createElement("pre");
    pre.textContent = job.description;
    panel.append(h, pre);
  }
}

function renderAttemptRow(attempt) {
  const row = document.createElement("li");
  row.className = "log-row";
  const head = document.createElement("div");
  head.className = "log-head";
  const stagePill = document.createElement("span");
  stagePill.className = "pill stage";
  stagePill.textContent = attempt.stage.replace(/_/g, " ");
  const outPill = document.createElement("span");
  const okSet = new Set(["verified", "retrieved", "completed"]);
  const badSet = new Set(["failed", "rejected", "scope_blocked"]);
  outPill.className = "pill " + (okSet.has(attempt.outcome) ? "ok" : badSet.has(attempt.outcome) ? "bad" : "warn");
  outPill.textContent = attempt.outcome.replace(/_/g, " ");
  head.append(stagePill, outPill);
  if (attempt.detail) {
    const d = document.createElement("span");
    d.textContent = attempt.detail;
    head.append(d);
  }
  const link = attempt.url && safeLink(attempt.url);
  if (link) head.append(link);
  row.append(head);

  if (attempt.kept?.length || attempt.filtered?.length) {
    const wrap = document.createElement("div");
    wrap.className = "log-links";
    if (attempt.kept?.length) {
      const det = document.createElement("details");
      det.open = true;
      const sum = document.createElement("summary");
      sum.textContent = `Kept candidates (${attempt.kept.length})`;
      const ul = document.createElement("ul");
      for (const u of attempt.kept) {
        const li = document.createElement("li");
        li.append(safeLink(u) || document.createTextNode(u));
        ul.append(li);
      }
      det.append(sum, ul);
      wrap.append(det);
    }
    if (attempt.filtered?.length) {
      const det = document.createElement("details");
      const sum = document.createElement("summary");
      sum.textContent = `Filtered out / ignored (${attempt.filtered.length})`;
      const ul = document.createElement("ul");
      for (const u of attempt.filtered) {
        const li = document.createElement("li");
        li.append(safeLink(u) || document.createTextNode(u));
        ul.append(li);
      }
      det.append(sum, ul);
      wrap.append(det);
    }
    row.append(wrap);
  }
  return row;
}

function appendAttempt(attempt) {
  liveLog.append(renderAttemptRow(attempt));
}

function renderOverview(result) {
  const job = result.job || {};
  const panel = byId("overview-panel");
  panel.replaceChildren();

  const hero = document.createElement("div");
  hero.className = "hero-grid";

  // Card 1: Company Jobs Board
  const boardCard = document.createElement("div");
  boardCard.className = "hero-card " + (result.company_jobs_list_url ? "good" : "");
  boardCard.innerHTML = `<div class="hero-card-top"><span class="label">Company Jobs Board</span><span class="badge ${result.company_jobs_list_url ? "success" : "neutral"}">${result.company_jobs_list_url ? "Found" : "Not found"}</span></div>`;
  if (result.company_jobs_list_url) {
    boardCard.append(safeLink(result.company_jobs_list_url) || document.createTextNode(result.company_jobs_list_url));
  } else {
    const t = document.createElement("strong");
    t.className = "val";
    t.textContent = "Not verified";
    boardCard.append(t);
  }
  hero.append(boardCard);

  // Card 2: Exact Job Posting Match
  const ms = result.job_match_status || "not_found_on_board";
  const matchMeta = {
    exact_match: { label: "Exact match", badge: "success", cls: "good" },
    possible_match: { label: "Possible match", badge: "warn", cls: "possible" },
    not_found_on_board: { label: "Not found on board", badge: "neutral", cls: "" },
  }[ms] || { label: ms, badge: "neutral", cls: "" };
  const jobCard = document.createElement("div");
  jobCard.className = "hero-card " + matchMeta.cls;
  jobCard.innerHTML = `<div class="hero-card-top"><span class="label">Actual Job Posting</span><span class="badge ${matchMeta.badge}">${matchMeta.label}</span></div>`;
  if (result.job_application_url) {
    jobCard.append(safeLink(result.job_application_url) || document.createTextNode(result.job_application_url));
  } else {
    const t = document.createElement("strong");
    t.className = "val";
    t.textContent = result.company_jobs_list_url
      ? "Board found, but this job posting was not located on it"
      : "Not available";
    jobCard.append(t);
  }
  const metrics = document.createElement("div");
  metrics.className = "match-metrics";
  const titleMetric = document.createElement("span");
  titleMetric.innerHTML = `Title match: <strong>${result.title_match_pct != null ? result.title_match_pct + "%" : "—"}</strong>`;
  const descMetric = document.createElement("span");
  descMetric.innerHTML = `Description match: <strong>${result.description_match_pct != null ? result.description_match_pct + "%" : "—"}</strong>`;
  metrics.append(titleMetric, descMetric);
  jobCard.append(metrics);
  hero.append(jobCard);
  panel.append(hero);

  if (result.reason) {
    const p = document.createElement("p");
    p.className = "result-reason";
    p.textContent = result.reason;
    panel.append(p);
  }

  const grid = document.createElement("div");
  grid.className = "detail-grid";
  addDetail(grid, "Company", job.company);
  addDetail(grid, "Job title", job.title);
  addDetail(grid, "Location", job.location);
  addDetail(grid, "Posting status", job.closed === true ? "Closed on LinkedIn" : job.closed === false ? "Open on LinkedIn" : "Unknown");
  addDetail(grid, "Official website", result.official_company_website, true);
  addDetail(grid, "Confidence", result.confidence);
  addDetail(grid, "LinkedIn URL", result.input_linkedin_url, true);
  if (result.failure_category) addDetail(grid, "Failure category", result.failure_category);
  panel.append(grid);

  if (result.similar_jobs?.length) {
    const h = document.createElement("h3");
    h.textContent = "Matched / similar job postings found";
    const ul = document.createElement("ul");
    ul.className = "clean-list";
    for (const s of result.similar_jobs) {
      const li = document.createElement("li");
      const title = document.createElement("strong");
      title.textContent = `${s.title} `;
      const meta = document.createElement("span");
      meta.style.color = "var(--muted)";
      meta.textContent = `(title ${s.title_match_pct}%${s.description_match_pct != null ? `, desc ${s.description_match_pct}%` : ""}) — `;
      li.append(title, meta, safeLink(s.url) || document.createTextNode(s.url));
      ul.append(li);
    }
    panel.append(h, ul);
  }

  if (result.alternative_boards?.length) {
    const h = document.createElement("h3");
    h.textContent = "Alternative verified boards";
    const ul = document.createElement("ul");
    ul.className = "clean-list";
    for (const u of result.alternative_boards) {
      const li = document.createElement("li");
      li.append(safeLink(u) || document.createTextNode(u));
      ul.append(li);
    }
    panel.append(h, ul);
  }

  if (result.evidence?.length) {
    const h = document.createElement("h3");
    h.textContent = "Evidence trail";
    const ul = document.createElement("ul");
    ul.className = "clean-list";
    for (const item of result.evidence) {
      const li = document.createElement("li");
      li.append(document.createTextNode((item.detail || item.source || "Evidence") + " · "));
      const link = safeLink(item.url);
      if (link) li.append(link);
      ul.append(li);
    }
    panel.append(h, ul);
  }

  if (result.warnings?.length) {
    const h = document.createElement("h3");
    h.textContent = "Warnings";
    const ul = document.createElement("ul");
    ul.className = "warning-list";
    for (const w of result.warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      ul.append(li);
    }
    panel.append(h, ul);
  }
}

function renderResult(result) {
  currentResult = result;
  if (result.stats) renderStats(result.stats);
  renderApifyTab(result.job);
  renderOverview(result);
  // Ensure activity log matches final result cleanly (single log, never duplicated)
  liveLog.replaceChildren();
  for (const attempt of result.attempts || []) appendAttempt(attempt);
  byId("activity-tab").textContent = `Activity log (${(result.attempts || []).length})`;
  byId("json-output").textContent = JSON.stringify(result, null, 2);
  byId("empty-state").hidden = true;
  byId("result-content").hidden = false;
  setTab("overview");
  const labels = {
    found: "Verified", not_found: "Not found", ambiguous: "Ambiguous",
    closed: "Closed posting", crawler_error: "Crawler error", invalid_input: "Invalid URL",
  };
  setBadge(labels[result.status] || result.status, result.status === "found" ? "success" : "error");
  setStep("complete");
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submit.disabled) return;
  const submittedUrl = input.value.trim();
  if (!submittedUrl) return;
  input.value = "";
  submit.disabled = true;
  submit.querySelector(".button-label").textContent = "Searching…";
  message.textContent = "Extracting job details from LinkedIn via Apify…";
  liveLog.replaceChildren();
  byId("activity-tab").textContent = "Activity log";
  renderApifyTab(null);
  renderStats({
    pages_fetched: 0, page_limit: 10, fetched_urls: [],
    queue_steps: 0, queue_step_limit: 24,
    tavily_extractions: 0, extract_limit: 3,
    website_verified: false, website_check_detail: "Not checked yet",
  });
  byId("empty-state").hidden = true;
  byId("result-content").hidden = false;
  setTab("activity");
  setBadge("Extracting…");
  setStep("extract");
  let count = 0;
  try {
    const response = await fetch("/api/source/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ linkedin_url: submittedUrl }),
    });
    if (!response.ok || !response.body) throw new Error("The server could not complete the request.");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      for (const line of lines) {
        if (!line.trim()) continue;
        const evt = JSON.parse(line);
        if (evt.stats) renderStats(evt.stats);
        if (evt.type === "stage") {
          message.textContent = evt.message;
          if (evt.stage === "apify") setStep("extract");
          if (evt.stage === "ranking") setStep("discover");
          if (evt.stage === "verify") setStep("verify");
        } else if (evt.type === "apify_done") {
          message.textContent = evt.message + " — searching company website & boards…";
          renderApifyTab(evt.job);
          setStep("discover");
          setBadge("Discovering…");
        } else if (evt.type === "attempt") {
          appendAttempt(evt.attempt);
          count += 1;
          byId("activity-tab").textContent = `Activity log (${count})`;
        } else if (evt.type === "result") {
          renderResult(evt.result);
          message.textContent = "";
        } else if (evt.type === "error") {
          throw new Error(evt.message || "Unexpected server error");
        }
      }
    }
  } catch (error) {
    message.textContent = error.message || "Connection failed. Check the API server.";
    setBadge("Request failed", "error");
  } finally {
    submit.disabled = false;
    submit.querySelector(".button-label").textContent = "Find jobs page";
  }
});

byId("example-button").addEventListener("click", () => {
  input.value = "https://www.linkedin.com/jobs/view/4427787182/";
  input.focus();
});
for (const name of TABS) {
  byId(name + "-tab").addEventListener("click", () => setTab(name));
}
byId("copy-button").addEventListener("click", async () => {
  if (!currentResult) return;
  try {
    await navigator.clipboard.writeText(JSON.stringify(currentResult, null, 2));
    byId("copy-button").textContent = "Copied";
  } catch {
    byId("copy-button").textContent = "Copy unavailable";
  }
});

async function checkHealth() {
  const status = byId("system-status");
  try {
    const response = await fetch("/health");
    if (!response.ok) throw new Error();
    const health = await response.json();
    const configured = health.apify_configured && health.tavily_configured &&
      (!health.kimi_enabled || health.kimi_configured);
    status.classList.toggle("ready", configured);
    status.querySelector("span").textContent = configured ? "Providers configured" : "Setup required";
  } catch {
    status.querySelector("span").textContent = "API unavailable";
  }
}

let benchmarkLoaded = false;
async function loadBenchmark() {
  if (benchmarkLoaded) return;
  try {
    const response = await fetch("/api/benchmark");
    if (!response.ok) throw new Error();
    const data = await response.json();
    byId("bench-file").textContent = data.available ? data.file : "No benchmark found";
    const stats = byId("bench-stats");
    stats.replaceChildren();
    const s = data.summary || {};
    const cards = [
      { label: "Total URLs tested", value: `${s.total ?? 0}`, cls: "" },
      { label: "Found (verified boards)", value: `${s.found ?? 0} / ${s.total ?? 0} (${s.success_rate_pct ?? 0}%)`, cls: "ok" },
      { label: "Open postings in pool", value: `${s.open_jobs ?? 0} / ${s.total ?? 0}`, cls: "" },
      { label: "Not found / closed / error", value: `${(s.not_found ?? 0) + (s.closed ?? 0) + (s.crawler_error ?? 0)}`, cls: "" },
    ];
    for (const c of cards) {
      const el = document.createElement("div");
      el.className = "stat-card " + c.cls;
      const sp = document.createElement("span");
      sp.textContent = c.label;
      const st = document.createElement("strong");
      st.textContent = c.value;
      el.append(sp, st);
      stats.append(el);
    }
    const tbody = byId("bench-rows");
    tbody.replaceChildren();
    (data.rows || []).forEach((r, idx) => {
      const tr = document.createElement("tr");
      const tdNum = document.createElement("td");
      tdNum.textContent = String(idx + 1);

      const tdCo = document.createElement("td");
      const b = document.createElement("strong");
      b.textContent = r.company || "Unknown";
      const sm = document.createElement("small");
      sm.textContent = r.title || "—";
      tdCo.append(b, sm);

      const tdIn = document.createElement("td");
      const inLink = safeLink(r.input_url);
      if (inLink) {
        inLink.textContent = r.job_id || "View";
        tdIn.append(inLink);
      }

      const tdSt = document.createElement("td");
      const pill = document.createElement("span");
      pill.className = "pill " + (r.status === "found" ? "ok" : r.status === "ambiguous" ? "warn" : "bad");
      pill.textContent = r.status;
      tdSt.append(pill);

      const tdBd = document.createElement("td");
      if (r.board_url) {
        tdBd.append(safeLink(r.board_url) || document.createTextNode(r.board_url));
      } else {
        tdBd.textContent = "—";
      }

      const tdNote = document.createElement("td");
      tdNote.textContent = r.reason || r.failure_category || "—";

      tr.append(tdNum, tdCo, tdIn, tdSt, tdBd, tdNote);
      tbody.append(tr);
    });
    benchmarkLoaded = true;
  } catch {
    byId("bench-file").textContent = "Failed to load";
  }
}

function setView(view) {
  const isBench = view === "benchmark";
  byId("lookup-view").hidden = isBench;
  byId("benchmark-view").hidden = !isBench;
  byId("view-lookup-btn").classList.toggle("active", !isBench);
  byId("view-benchmark-btn").classList.toggle("active", isBench);
  byId("view-lookup-btn").setAttribute("aria-selected", String(!isBench));
  byId("view-benchmark-btn").setAttribute("aria-selected", String(isBench));
  if (isBench) loadBenchmark();
}

byId("view-lookup-btn").addEventListener("click", () => setView("lookup"));
byId("view-benchmark-btn").addEventListener("click", () => setView("benchmark"));
checkHealth();
