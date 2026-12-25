// Report text comes from company filings and a language model. It is only ever added as
// text nodes, never as HTML, so nothing in a filing can run in this page.
const $ = (id) => document.getElementById(id);
const main = $("main");

function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value === true) node.setAttribute(key, "");
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}

const show = (...nodes) => main.replaceChildren(...nodes.flat().filter(Boolean));

async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `The server answered ${response.status}`);
  return body;
}

const money = (v) => `${v < 0 ? "−" : ""}$${(Math.abs(v) / 1e6).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}M`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const owner = (name) => (name.endsWith("s") ? `${name}’` : `${name}’s`);
const RISE_IS_BAD = new Set(["inventory", "long_term_debt"]);
const VERDICTS = { confirmed: "Skeptic: confirmed", unproven: "Skeptic: unproven", rejected: "Skeptic: rejected" };

let companies = [];
let canReview = true;
let selected = null;
let timer = null;

function drawTabs() {
  $("companies").replaceChildren(...companies.map((c) =>
    h("button", { type: "button", "aria-pressed": String(c.ticker === selected), onclick: () => choose(c.ticker) }, c.name)));
}

async function choose(ticker) {
  clearTimeout(timer);
  selected = ticker;
  history.replaceState(null, "", `#${ticker}`);
  drawTabs();
  const company = companies.find((c) => c.ticker === ticker);
  if (!company.latest_report) return drawEmpty(company);
  try {
    drawReport(await api(`/api/reports/${company.latest_report}`), company);
  } catch (error) {
    drawEmpty(company, error.message);
  }
}

function drawEmpty(company, message) {
  show(
    h("h1", {}, `${company.name} has not been reviewed yet`),
    h("p", { class: "lead" }, `Two specialists read the fiscal ${company.fiscal_year} report, code checks every figure, and a skeptic tries to prove each finding wrong.`),
    message && h("p", { class: "error" }, message),
    canReview && h("button", { class: "button primary", type: "button", onclick: () => start(company) }, "Review this company"));
}

async function start(company) {
  try {
    const job = await api("/api/reviews", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ company: company.ticker }),
    });
    follow(company, job.id);
  } catch (error) {
    main.querySelector(".error")?.remove();
    main.querySelector("h1").after(h("p", { class: "error" }, error.message));
  }
}

const LANES = [["finance", "Finance agent"], ["risk", "Risk agent"], ["check_numbers", "Number check"], ["skeptic", "Skeptic"], ["compare_years", "Year on year"]];

async function follow(company, id) {
  let job;
  try {
    job = await api(`/api/reviews/${id}`);
  } catch (error) {
    return drawEmpty(company, error.message);
  }
  if (selected !== company.ticker) return;
  if (job.status === "failed") return drawEmpty(company, `The review stopped: ${job.error}`);
  if (job.status === "done") {
    companies = await api("/api/companies");
    return choose(company.ticker);
  }
  const latest = job.events.at(-1)?.stage;
  show(
    h("h1", {}, `Reviewing ${company.name}`),
    h("p", { class: "lead" }, "You can leave this page open. The report appears here when it is ready."),
    h("section", { class: "progress" },
      h("div", {}, `${plural(job.events.length, "step")} so far`),
      h("ul", { class: "lanes" }, LANES.map(([key, name]) => {
        const last = job.events.filter((e) => e.stage === key).at(-1);
        return h("li", { class: latest === key ? "active" : null }, h("b", {}, name), last ? last.text : "Waiting");
      }))));
  timer = setTimeout(() => follow(company, id), 1500);
}

function showPassage(e, company) {
  $("passage-where").textContent = `${company} annual report, fiscal ${e.fiscal_year}, page ${e.page ?? "unknown"}`;
  $("passage-title").textContent = [e.section, e.heading].filter(Boolean).join(" / ");
  const blocks = [];
  let rows = [];
  const flush = () => { if (rows.length) blocks.push(h("table", {}, h("tbody", {}, rows))); rows = []; };
  for (const line of e.text.split("\n")) {
    if (line.includes(" | ")) rows.push(h("tr", {}, line.split(" | ").map((cell) => h("td", {}, cell))));
    else { flush(); blocks.push(h("p", {}, line)); }
  }
  flush();
  $("passage-text").replaceChildren(...blocks);
  $("passage-link").href = e.source_url.startsWith("https://www.sec.gov/") ? e.source_url : "#";
  $("passage").showModal();
}

const cite = (e, company) => h("button", { class: "cite", type: "button", onclick: () => showPassage(e, company) },
  `${e.fiscal_year} report, ${e.section.split(".")[0]}, p. ${e.page ?? "?"}`);

function drawFinding(f, company) {
  const sec = f.checks.filter((c) => c.source === "sec" && c.status !== "not_available");
  const missing = f.checks.filter((c) => c.source === "passage" && c.status === "mismatch");
  const checks = [...sec, ...missing];
  const v = f.verdict;
  return h("article", { class: `finding ${v.label}` },
    h("div", { class: "claim" },
      h("div", {}, h("span", { class: `severity ${f.severity}` }, `${f.severity[0].toUpperCase()}${f.severity.slice(1)} risk`),
        f.change && h("span", { class: "change" }, h("b", {}, f.change.label[0].toUpperCase() + f.change.label.slice(1)), `. ${f.change.basis}`)),
      h("h3", {}, f.title),
      h("p", { class: "statement" }, f.statement),
      h("div", { class: "cites" }, f.evidence.map((e) => cite(e, company))),
      h("ul", { class: "checks" }, checks.length
        ? checks.map((c) => h("li", { class: c.status }, `${c.claim}. ${c.detail}`))
        : h("li", {}, "Not in SEC data. Figures checked against the passage only")),
      f.question && v.label !== "rejected" && h("p", { class: "ask" }, h("b", {}, "Ask management"), f.question)),
    h("aside", { class: `note ${v.label}` },
      h("strong", {}, v.routine ? "Skeptic: true, but not a problem" : v.decided_by === "number_check" ? "Stopped by the number check" : VERDICTS[v.label]), v.reason,
      v.counter_evidence.length > 0 && h("div", { class: "cites", style: "margin-top:12px" }, v.counter_evidence.map((e) => cite(e, company))),
      f.first_version && h("details", { open: true }, h("summary", {}, "Corrected after a first rejection"), h("p", {}, h("s", {}, f.first_version)), h("p", {}, f.first_rejection)),
      v.searches.length > 0 && h("details", {}, h("summary", {}, "What it searched for"), h("ul", {}, v.searches.map((s) => h("li", {}, s))))));
}

function drawReport(r, company) {
  const change = (k) => {
    if (k.change_pct == null) return h("td", {}, "–");
    const bad = RISE_IS_BAD.has(k.metric) ? k.change_pct > 5 : k.change_pct < -5;
    return h("td", { class: bad ? "bad" : null }, `${k.change_pct > 0 ? "+" : k.change_pct < 0 ? "−" : ""}${Math.abs(k.change_pct).toFixed(1)}%`);
  };
  show(
    h("h1", {}, `${plural(r.findings.length, "red flag")} in ${owner(r.company_name)} fiscal ${r.fiscal_year} report`),
    h("p", { class: "lead" }, `The team rejected ${plural(r.rejected.length, "other claim")} of its own. Model: ${r.model}. Report made ${new Date(r.created_at).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" })}.`),
    !canReview && h("p", { class: "lead" }, "DealSkeptic is a team of AI agents that finds red flags in annual reports and then tries to prove its own findings wrong. This public copy shows saved reports."),
    h("div", { class: "row" },
      canReview && h("button", { class: "button primary", type: "button", onclick: () => start(company) }, "Review again"),
      h("a", { class: "button", href: `/api/reports/${r.run_id}/markdown`, download: `${r.run_id}.md` }, "Download as text"),
      !canReview && h("a", { class: "button", href: "https://github.com/RaneemSadeh/DealSkeptic", target: "_blank", rel: "noopener" }, "Code and test results on GitHub")),
    h("h2", {}, "Official figures, from SEC data"),
    h("div", { class: "figures" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, "Figure"), h("th", {}, `Fiscal ${r.fiscal_year}`), h("th", {}, `Fiscal ${r.previous_year}`), h("th", {}, "Change"))),
      h("tbody", {}, r.key_figures.map((k) => h("tr", {}, h("td", {}, k.label), h("td", {}, money(k.current)), h("td", {}, k.previous == null ? "–" : money(k.previous)), change(k)))))),
    h("h2", {}, "Red flags, most serious first"),
    ...(r.findings.length ? r.findings.map((f) => drawFinding(f, r.company_name)) : [h("p", {}, "No finding survived the checks.")]),
    ...(r.gone.length ? [h("h2", {}, `Red flags from fiscal ${r.previous_year} that are gone`), h("ul", { class: "plain" }, r.gone.map((f) => h("li", {}, f.statement)))] : []),
    ...((r.notes ?? []).length ? [h("h2", {}, "Not covered"), h("ul", { class: "plain" }, r.notes.map((n) => h("li", {}, n)))] : []),
    ...(r.rejected.length ? [h("h2", {}, "Claims the team rejected"), ...r.rejected.map((f) => drawFinding(f, r.company_name))] : []));
}

try {
  const [health, list] = await Promise.all([api("/healthz"), api("/api/companies")]);
  canReview = health.reviews;
  companies = list;
  const wanted = location.hash.slice(1);
  const first = companies.find((c) => c.ticker === wanted) || companies.find((c) => c.latest_report) || companies[0];
  await choose(first.ticker);
} catch (error) {
  show(h("p", { class: "error" }, `The page could not load: ${error.message}`));
}
