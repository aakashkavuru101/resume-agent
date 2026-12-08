"use strict";

const token = location.pathname.split("/")[1];
const root = `/${token}`;
let state = null;
let dirty = false;
let populated = false;
let pollTimer = null;

const $ = (id) => document.getElementById(id);
const show = (id, visible) => $(id).classList.toggle("hidden", !visible);

async function api(route, options = {}) {
  const request = {method: options.method || "GET", headers: {"X-Resume-Agent-Token": token}};
  if (options.body !== undefined) {
    request.headers["Content-Type"] = "application/json";
    request.body = JSON.stringify(options.body);
  }
  const response = await fetch(root + route, request);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The operation failed.");
  return data;
}

function setMessage(message, isError = false) {
  $("message").textContent = message;
  $("message").style.color = isError ? "#a13c4b" : "";
}

function splitList(value) {
  return value.split(/[,\n]/).map((item) => item.trim()).filter(Boolean);
}

function numberValue(value) {
  return value === "" ? null : Number(value);
}

function populateProfile(profile) {
  const values = {
    "name": profile.name || "",
    "provider": profile.provider || "claude",
    "target-roles": (profile.target_roles || []).join(", "),
    "skills": (profile.skills || []).join(", "),
    "experience-years": profile.experience_years ?? "",
    "minimum-salary": profile.minimum_salary_jpy ?? "",
    "locations": (profile.locations || []).join(", "),
    "languages": (profile.languages || []).join(", "),
    "interests": (profile.interests || []).join(", "),
    "work-authorization": profile.work_authorization || "",
    "resume": profile.resume || profile.work_history || "",
    "projects": profile.projects || "",
    "conditions": profile.conditions || "",
    "sources": (profile.sources || []).join("\n"),
    "allowed-domains": (profile.allowed_domains || []).join(", "),
  };
  for (const [id, value] of Object.entries(values)) $(id).value = value;
  populated = true;
  dirty = false;
  updateProviderFields();
}

function updateProviderFields() {
  const byok = $("provider").value.startsWith("byok-");
  show("api-key-panel", byok);
  $("api-key").required = false;
}

function profileFromForm() {
  const base = state.profile || state.default_profile || {};
  return {
    ...base,
    name: $("name").value.trim(),
    provider: $("provider").value,
    target_roles: splitList($("target-roles").value),
    skills: splitList($("skills").value),
    experience_years: numberValue($("experience-years").value),
    minimum_salary_jpy: numberValue($("minimum-salary").value),
    locations: splitList($("locations").value),
    languages: splitList($("languages").value),
    interests: splitList($("interests").value),
    work_authorization: $("work-authorization").value.trim(),
    resume: $("resume").value.trim(),
    projects: $("projects").value.trim(),
    conditions: $("conditions").value.trim(),
    sources: splitList($("sources").value),
    allowed_domains: splitList($("allowed-domains").value),
  };
}

function renderState(next, populate = false) {
  state = next;
  show("unlock-view", state.vault_exists && !state.unlocked);
  show("app-view", !state.vault_exists || state.unlocked);
  show("new-password-section", !state.vault_exists);
  $("new-password").required = !state.vault_exists;
  $("confirm-password").required = !state.vault_exists;
  $("resume-folder").textContent = `Folder / フォルダー: ${state.resume_folder}`;
  $("master-path").textContent = state.master_exists
    ? `Excel master: ${state.master_path}`
    : "Excel master: not created yet / 未作成 — complete a run, then select Update Excel master / Excel更新.";
  show("reveal-button", state.master_exists);
  if (state.resume_read && !dirty) {
    $("document-status").textContent = `Resume read / 職務経歴書を読み取りました: ${state.resume_read.characters} characters / 文字 (${state.resume_read.languages.join(", ")})`;
  }
  setMessage(state.message || "Ready");
  $("run-button").disabled = state.running;
  $("export-button").disabled = state.running;
  $("stop-button").disabled = state.running;
  show("progress", state.running);
  $("status-pill").textContent = state.running ? "Searching…" : "Local only";
  const profile = state.profile || state.default_profile;
  if (profile && (populate || !populated || !dirty)) populateProfile(profile);
  renderReport(state.report);
  if (state.running && !pollTimer) pollTimer = setInterval(refresh, 2000);
  if (!state.running && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

async function refresh() {
  try {
    renderState(await api("/api/state"));
  } catch (error) {
    setMessage(error.message, true);
  }
}

async function saveProfile() {
  const body = {profile: profileFromForm()};
  if (!state.vault_exists) {
    body.password = $("new-password").value;
    body.confirm_password = $("confirm-password").value;
  }
  const next = await api("/api/profile", {method: "POST", body});
  dirty = false;
  renderState(next, true);
  return next;
}

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function reasonList(items, className) {
  const list = node("ul", `reason-list ${className}`);
  for (const item of items || []) list.append(node("li", "", item));
  return list;
}

function renderReport(report) {
  show("report-section", Boolean(report));
  $("report-list").replaceChildren();
  $("warnings").replaceChildren();
  if (!report) return;
  $("report-title").textContent = `Report ${report.report_id} · ${report.matches.length} jobs`;
  const learning = report.learning || {};
  $("learning-status").textContent = `Learning: ${learning.status || "unknown"} · ${learning.training_samples || 0} outcomes`;
  for (const warning of report.warnings || []) $("warnings").append(node("div", "warning", warning));
  for (const match of report.matches) {
    const job = match.job;
    const card = node("article", "job-card");
    const top = node("div", "job-top");
    const heading = node("div");
    heading.append(node("h3", "", job.title), node("p", "company", job.company), node("p", "tier", match.tier));
    const score = node("div", "score", String(match.fit_score));
    score.append(node("small", "", "FIT / 100"));
    top.append(heading, score);
    card.append(top);
    const link = node("a", "job-link", job.url);
    link.href = job.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    card.append(link, node("p", "job-id", `Job ID: ${job.id} · Source: ${job.source}`));
    if (match.success_probability !== null && match.success_probability !== undefined) {
      card.append(node("p", "", `Historical success estimate: ${(match.success_probability * 100).toFixed(1)}%`));
    } else {
      card.append(node("p", "muted", "Success estimate: insufficient feedback data"));
    }
    if ((match.reasons || []).length) card.append(node("h4", "", "Why it fits"), reasonList(match.reasons, ""));
    if ((match.gaps || []).length) card.append(node("h4", "", "Gaps and unknowns"), reasonList(match.gaps, "gaps"));
    const details = node("details");
    details.append(node("summary", "", "Full job description"), node("p", "description", job.description));
    card.append(details);
    const feedback = node("div", "feedback");
    const outcomeWrap = node("div");
    outcomeWrap.append(node("label", "", "Outcome"));
    const outcome = node("select");
    for (const value of ["applied", "interview", "offer", "rejected", "not_interested"]) {
      const option = node("option", "", value.replace("_", " "));
      option.value = value;
      outcome.append(option);
    }
    outcomeWrap.append(outcome);
    const notesWrap = node("div");
    notesWrap.append(node("label", "", "Notes"));
    const notes = node("input");
    notes.placeholder = "Optional feedback for your encrypted history";
    notesWrap.append(notes);
    const save = node("button", "secondary", "Save feedback");
    save.type = "button";
    save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        await api("/api/feedback", {method: "POST", body: {job_id: job.id, outcome: outcome.value, notes: notes.value}});
        save.textContent = "Saved";
        notes.value = "";
      } catch (error) {
        save.textContent = error.message;
      } finally {
        save.disabled = false;
      }
    });
    feedback.append(outcomeWrap, notesWrap, save);
    card.append(feedback);
    $("report-list").append(card);
  }
}

$("profile-form").addEventListener("input", () => { dirty = true; });
$("provider").addEventListener("change", updateProviderFields);
$("profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try { await saveProfile(); } catch (error) { setMessage(error.message, true); }
});
$("unlock-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    renderState(await api("/api/unlock", {method: "POST", body: {password: $("unlock-password").value}}), true);
    $("unlock-password").value = "";
  } catch (error) { $("unlock-error").textContent = error.message; }
});
$("run-button").addEventListener("click", async () => {
  try {
    await saveProfile();
    await api("/api/run", {method: "POST", body: {provider: $("provider").value, max_jobs: Number($("max-jobs").value), max_depth: Number($("max-depth").value), api_key: $("api-key").value}});
    $("api-key").value = "";
    setMessage("Good morning — searching and ranking jobs…");
    await refresh();
  } catch (error) { setMessage(error.message, true); await refresh(); }
});
$("export-button").addEventListener("click", async () => {
  try {
    const result = await api("/api/export", {method: "POST", body: {}});
    await refresh();
    setMessage(`Excel updated / Excelを更新しました: ${result.path} (${result.jobs} jobs, ${result.runs} runs)`);
  } catch (error) { setMessage(error.message, true); }
});
$("reveal-button").addEventListener("click", async () => {
  try {
    await api("/api/reveal", {method: "POST", body: {}});
  } catch (error) { setMessage(error.message, true); }
});
$("stop-button").addEventListener("click", async () => {
  try {
    await api("/api/stop", {method: "POST", body: {}});
    show("app-view", false);
    show("unlock-view", false);
    show("stopped-view", true);
  } catch (error) { setMessage(error.message, true); }
});
$("resume-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  if (file.size > 10 * 1024 * 1024) { $("document-status").textContent = "File exceeds 10 MB."; return; }
  $("document-status").textContent = `Extracting ${file.name}…`;
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (let index = 0; index < bytes.length; index += 32768) binary += String.fromCharCode(...bytes.subarray(index, index + 32768));
    const result = await api("/api/resume/extract", {method: "POST", body: {filename: file.name, data_base64: btoa(binary)}});
    $("resume").value = result.text;
    dirty = true;
    $("document-status").textContent = `${result.filename} read / 読み取り完了: ${result.character_count} characters / 文字 (${result.languages.join(", ")}). Review and save / 確認して保存してください.`;
  } catch (error) { $("document-status").textContent = error.message; }
  event.target.value = "";
});
$("folder-resume-button").addEventListener("click", async () => {
  $("document-status").textContent = "Reading resume folder…";
  try {
    const result = await api("/api/resume/folder", {method: "POST", body: {}});
    $("resume").value = result.text;
    dirty = true;
    $("document-status").textContent = `${result.path} read / 読み取り完了: ${result.character_count} characters / 文字 (${result.languages.join(", ")}). Review and save / 確認して保存してください.`;
  } catch (error) { $("document-status").textContent = error.message; }
});

refresh();
