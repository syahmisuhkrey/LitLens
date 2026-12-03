const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const state = { token: localStorage.getItem("ll_token"), user: null, meta: null, scanId: null, mode: "login", selectedFile: null };

const SUS = [
  "I think that I would like to use this system frequently.",
  "I found the system unnecessarily complex.",
  "I thought the system was easy to use.",
  "I think that I would need the support of a technical person to use this system.",
  "I found the various functions in this system were well integrated.",
  "I thought there was too much inconsistency in this system.",
  "I would imagine that most people would learn to use this system very quickly.",
  "I found the system very cumbersome to use.",
  "I felt very confident using the system.",
  "I needed to learn a lot of things before I could get going with this system.",
];
const SPINES = ["#0e6b66", "#8c2f4b", "#d9a21b", "#2f4b8c", "#5b7f2a", "#a8512b", "#5d3a8c"];

// ---------------------------------------------------------------- helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, { method = "GET", body, form } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let payload;
  if (form) payload = form;
  else if (body) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  const res = await fetch(path, { method, headers, body: payload });
  if (res.status === 401 && state.token) { logout(); throw new Error("Please log in again."); }
  if (!res.ok) {
    let msg = "Something went wrong. Try again.";
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : j.detail?.[0]?.msg || msg; } catch {}
    throw new Error(msg);
  }
  return res.json();
}

let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2600);
}

function spineColor(title) {
  let h = 0;
  for (const c of title) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return SPINES[h % SPINES.length];
}

// ---------------------------------------------------------------- navigation
function show(view) {
  $$(".view").forEach((v) => (v.hidden = true));
  $(`#view-${view}`).hidden = false;
  $$("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  if (view === "list") loadList();
  if (view === "discover") loadDiscover();
  if (view === "profile") renderProfile();
  if (view === "admin") loadAdmin();
  if (view === "evaluate") loadMetrics();
  if (view === "scan") $("#demoBanner").hidden = !state.meta || state.meta.providers.length > 0;
}

function setLoggedIn(user) {
  state.user = user;
  $("#nav").hidden = false;
  $("#userbox").hidden = false;
  $("#adminNav").hidden = !user.is_admin;
  $("#userName").textContent = user.name;
}

function logout() {
  localStorage.removeItem("ll_token");
  state.token = null; state.user = null;
  $("#nav").hidden = true; $("#userbox").hidden = true;
  $("#results").innerHTML = "";
  show("auth");
}

$$("#nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
$("#logoutBtn").addEventListener("click", logout);

// ---------------------------------------------------------------- auth
function setMode(mode) {
  state.mode = mode;
  $("#tabLogin").classList.toggle("active", mode === "login");
  $("#tabRegister").classList.toggle("active", mode === "register");
  $("#nameRow").hidden = mode === "login";
  $("#aName").required = mode === "register";
  $("#usernameRow").hidden = mode === "login";
  $("#aUsername").required = mode === "register";
  $("#identifierLabel").textContent = mode === "login" ? "Email or username" : "Email";
  $("#aIdentifier").type = mode === "login" ? "text" : "email";
  $("#aIdentifier").autocomplete = mode === "login" ? "username" : "email";
  $("#aPass").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("#authBtn").textContent = mode === "login" ? "Log in" : "Create account";
  $("#authErr").textContent = "";
}
$("#tabLogin").addEventListener("click", () => setMode("login"));
$("#tabRegister").addEventListener("click", () => setMode("register"));

$("#authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#authErr").textContent = "";
  $("#authBtn").disabled = true;
  try {
    const body = { password: $("#aPass").value };
    if (state.mode === "register") {
      body.name = $("#aName").value;
      body.username = $("#aUsername").value;
      body.email = $("#aIdentifier").value;
    } else {
      body.identifier = $("#aIdentifier").value;
    }
    const data = await api(`/api/auth/${state.mode}`, { method: "POST", body });
    state.token = data.token;
    localStorage.setItem("ll_token", data.token);
    setLoggedIn(data.user);
    $("#authForm").reset();
    show("scan");
  } catch (err) {
    $("#authErr").textContent = err.message;
  } finally {
    $("#authBtn").disabled = false;
  }
});

// ---------------------------------------------------------------- book card
function bookCard(b, { showScore = true, saved = false, scanId = null } = {}) {
  const el = document.createElement("article");
  el.className = "card";
  el.style.setProperty("--spine", spineColor(b.title));
  const cover = b.cover_url
    ? `<img class="cover" loading="lazy" src="${esc(b.cover_url)}" alt="Cover of ${esc(b.title)}">`
    : `<div class="cover ph" aria-hidden="true">${esc(b.title.charAt(0))}</div>`;
  const genres = (b.genres || []).slice(0, 3).map((g) => `<span class="tag">${esc(g)}</span>`).join("");
  el.innerHTML = `
    <div class="spine"></div>
    ${cover}
    <div class="body">
      <h4>${esc(b.title)}</h4>
      <div class="by">${esc(b.author || "Unknown author")}${b.year ? ", " + b.year : ""}</div>
      <div class="row">${genres}</div>
      <div class="why">${esc(b.reason || (b.rating ? `Rated ${b.rating.toFixed(1)}/5` : ""))}</div>
      <div class="row">
        ${showScore && b.score != null ? `<span class="score" title="How well this fits your profile">${b.score}% match</span>` : ""}
        <button class="save" ${saved ? "disabled" : ""}>${saved ? "Saved" : "Save to list"}</button>
      </div>
    </div>`;
  const btn = el.querySelector(".save");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      await api("/api/reading-list", { method: "POST", body: { book_id: b.id, scan_id: scanId } });
      btn.textContent = "Saved";
      toast(`Saved “${b.title}”`);
    } catch (err) {
      btn.disabled = false;
      toast(err.message);
    }
  });
  return el;
}

function renderGrid(container, books, opts) {
  const grid = document.createElement("div");
  grid.className = "grid";
  books.forEach((b) => grid.appendChild(bookCard(b, { ...opts, saved: b.in_list })));
  container.appendChild(grid);
}

// ---------------------------------------------------------------- scan
$("#file").addEventListener("change", (e) => {
  const f = e.target.files[0];
  if (!f) return;
  state.selectedFile = f;
  const img = $("#preview");
  img.src = URL.createObjectURL(f);
  img.hidden = false;
  $("#dropText").hidden = true;
  $("#scanBtn").disabled = false;
});

$("#scanBtn").addEventListener("click", async () => {
  if (!state.selectedFile) return;
  const btn = $("#scanBtn"), status = $("#scanStatus"), out = $("#results");
  btn.disabled = true;
  out.innerHTML = "";
  const t0 = performance.now();
  const tick = setInterval(() => {
    status.innerHTML = `<span class="spinner"></span>Reading the shelf… ${((performance.now() - t0) / 1000).toFixed(0)}s`;
  }, 250);
  try {
    const form = new FormData();
    form.append("file", state.selectedFile);
    const r = await api("/api/scan", { method: "POST", form });
    state.scanId = r.scan_id;
    renderResults(r);
    status.textContent = "";
  } catch (err) {
    status.textContent = err.message;
  } finally {
    clearInterval(tick);
    btn.disabled = false;
  }
});

function renderResults(r) {
  const out = $("#results");
  const secs = (r.latency_ms / 1000).toFixed(1);
  const provider = r.provider === "demo" ? "demo data" : r.provider;
  out.innerHTML = `
    <div class="summary">
      <strong>${r.verified} of ${r.detected} titles verified</strong>
      <span class="pill ${r.within_target ? "ok" : "warn"}">${secs}s with ${esc(provider)}</span>
    </div>`;
  if (!r.recommendations.length && !r.filtered_out.length) {
    out.insertAdjacentHTML("beforeend", `<div class="empty">No books could be verified. Try a closer, sharper photo with fewer books in it.</div>`);
  }
  if (r.recommendations.length) {
    out.insertAdjacentHTML("beforeend", `<h3 class="section-title">Ranked for you</h3>`);
    renderGrid(out, r.recommendations, { scanId: r.scan_id });
  }
  if (r.filtered_out.length) {
    out.insertAdjacentHTML("beforeend", `<h3 class="section-title">Hidden by your minimum rating</h3>`);
    renderGrid(out, r.filtered_out, { scanId: r.scan_id });
  }
  if (r.unverified.length) {
    out.insertAdjacentHTML("beforeend", `<h3 class="section-title">Seen but not matched to a known book</h3>`);
    out.insertAdjacentHTML("beforeend", `<div class="unverified">${r.unverified.map((u) => `<span>${esc(u.title)}</span>`).join("")}</div>`);
  }
}

// ---------------------------------------------------------------- reading list
async function loadList() {
  const box = $("#listBody");
  box.innerHTML = `<p class="muted"><span class="spinner"></span>Loading…</p>`;
  try {
    const items = await api("/api/reading-list");
    if (!items.length) { box.innerHTML = `<div class="empty">Your list is empty. Scan a shelf and save a book to start it.</div>`; return; }
    box.innerHTML = "";
    const grid = document.createElement("div");
    grid.className = "grid";
    items.forEach((it) => {
      const card = bookCard(it.book, { showScore: false, saved: true });
      const body = card.querySelector(".body");
      body.querySelector(".save").remove();
      const ctrl = document.createElement("div");
      ctrl.className = "list-controls";
      ctrl.innerHTML = `
        <select aria-label="Reading status">
          ${["want", "reading", "read"].map((s) => `<option value="${s}" ${it.status === s ? "selected" : ""}>${{ want: "Want to read", reading: "Reading", read: "Finished" }[s]}</option>`).join("")}
        </select>
        <button class="remove">Remove</button>`;
      ctrl.querySelector("select").addEventListener("change", async (e) => {
        try { await api(`/api/reading-list/${it.id}`, { method: "PATCH", body: { status: e.target.value } }); toast("Status updated"); }
        catch (err) { toast(err.message); }
      });
      ctrl.querySelector(".remove").addEventListener("click", async () => {
        try { await api(`/api/reading-list/${it.id}`, { method: "DELETE" }); card.remove(); toast("Removed from list"); if (!grid.children.length) loadList(); }
        catch (err) { toast(err.message); }
      });
      body.appendChild(ctrl);
      grid.appendChild(card);
    });
    box.appendChild(grid);
  } catch (err) { box.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

// ---------------------------------------------------------------- discover
async function loadDiscover() {
  const box = $("#discoverBody");
  box.innerHTML = `<p class="muted"><span class="spinner"></span>Finding books…</p>`;
  try {
    const r = await api("/api/discover");
    box.innerHTML = "";
    if (!r.books.length) { box.innerHTML = `<div class="empty">${esc(r.message)}</div>`; return; }
    renderGrid(box, r.books, {});
  } catch (err) { box.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

// ---------------------------------------------------------------- profile
function renderProfile() {
  const p = state.user.preferences;
  $("#profileEmail").textContent = state.user.email;
  const chips = $("#genreChips");
  chips.innerHTML = "";
  state.meta.genres.forEach((g) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "chip";
    b.textContent = g;
    b.setAttribute("aria-pressed", p.genres.includes(g));
    b.addEventListener("click", () => b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") !== "true"));
    chips.appendChild(b);
  });
  $("#pAuthors").value = p.authors.join(", ");
  $("#pMin").value = String(p.min_rating || 0);
}

$("#profileForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {
    genres: $$("#genreChips .chip").filter((c) => c.getAttribute("aria-pressed") === "true").map((c) => c.textContent),
    authors: $("#pAuthors").value.split(",").map((a) => a.trim()).filter(Boolean),
    min_rating: parseFloat($("#pMin").value),
  };
  try {
    state.user.preferences = await api("/api/preferences", { method: "PUT", body });
    toast("Profile saved");
  } catch (err) { toast(err.message); }
});

// ---------------------------------------------------------------- evaluate
function buildSus() {
  $("#susQs").innerHTML = SUS.map((q, i) => `
    <fieldset class="sus-q">
      <legend>${esc(q)}</legend>
      <div class="scale">${[1, 2, 3, 4, 5].map((n) => `<label><input type="radio" name="s${i}" value="${n}" required>${n}</label>`).join("")}</div>
    </fieldset>`).join("");
}

$("#susForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const answers = SUS.map((_, i) => parseInt(document.querySelector(`input[name="s${i}"]:checked`).value, 10));
  try {
    const r = await api("/api/sus", { method: "POST", body: { answers } });
    $("#susMsg").textContent = `Thank you. Your SUS score is ${r.score}.`;
    e.target.reset();
    loadMetrics();
  } catch (err) { $("#susMsg").textContent = err.message; }
});

async function loadMetrics() {
  const box = $("#metrics");
  try {
    const m = await api("/api/metrics");
    renderMetricCards(box, m);
  } catch (err) { box.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

function renderMetricCards(box, m) {
  const fmt = (v, suf = "") => (v == null ? "n/a" : v + suf);
  const rows = [
    [fmt(m.scans), "scans run"],
    [fmt(m.latency_p95_s, "s"), `95th percentile latency (${m.latency_runs} real runs, target 15s)${m.meets_15s == null ? "" : m.meets_15s ? ": met" : ": not met"}`],
    [fmt(m.save_rate_pct, "%"), "scans where a book was saved"],
    [fmt(m.sus_avg), `average SUS score (${m.sus_responses} responses)`],
  ];
  if (m.users != null) rows.unshift([fmt(m.users), "registered accounts"]);
  box.innerHTML = rows.map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
}

async function loadAdmin() {
  const metrics = $("#adminMetrics");
  const message = $("#adminUsersMessage");
  const box = $("#adminUsers");
  metrics.innerHTML = `<p class="muted"><span class="spinner"></span>Loading statistics…</p>`;
  message.textContent = "";
  box.innerHTML = "";
  try {
    const [stats, users] = await Promise.all([api("/api/admin/metrics"), api("/api/admin/users")]);
    renderMetricCards(metrics, stats);
    box.innerHTML = `
      <div class="table-wrap">
        <table class="admin-table">
          <thead><tr><th>Name</th><th>Username</th><th>Email</th><th>Role</th><th>Joined</th><th>Actions</th></tr></thead>
          <tbody>${users.map((user) => {
            const isSelf = user.id === state.user.id;
            const joined = new Date(user.created_at).toLocaleDateString();
            return `<tr>
              <td>${esc(user.name)}${isSelf ? " <span class=\"muted\">(you)</span>" : ""}</td>
              <td>${esc(user.username || "")}</td>
              <td>${esc(user.email)}</td>
              <td><span class="role-badge ${user.is_admin ? "admin" : ""}">${user.is_admin ? "Admin" : "User"}</span></td>
              <td>${esc(joined)}</td>
              <td><div class="admin-actions">
                <button class="rename-user" data-user-id="${user.id}">Rename</button>
                ${isSelf ? "" : `<button class="role-change" data-user-id="${user.id}" data-is-admin="${!user.is_admin}">${user.is_admin ? "Demote" : "Make admin"}</button>
                <button class="delete-user" data-user-id="${user.id}">Delete</button>`}
              </div></td>
            </tr>`;
          }).join("")}</tbody>
        </table>
      </div>`;
    box.querySelectorAll(".rename-user").forEach((button) => {
      button.addEventListener("click", async () => {
        const user = users.find((item) => item.id === Number(button.dataset.userId));
        if (!user) return;
        const username = window.prompt("New username (3-32 letters, numbers, dot, underscore or hyphen)", user.username || "");
        if (username === null) return;
        try {
          await api(`/api/admin/users/${user.id}/username`, {
            method: "PATCH",
            body: { username },
          });
          toast("Username updated");
          loadAdmin();
        } catch (err) { toast(err.message); }
      });
    });
    box.querySelectorAll(".role-change").forEach((button) => {
      button.addEventListener("click", async () => {
        try {
          await api(`/api/admin/users/${button.dataset.userId}/role`, {
            method: "PATCH",
            body: { is_admin: button.dataset.isAdmin === "true" },
          });
          toast("Account role updated");
          loadAdmin();
        } catch (err) { toast(err.message); }
      });
    });
    box.querySelectorAll(".delete-user").forEach((button) => {
      button.addEventListener("click", async () => {
        const user = users.find((item) => item.id === Number(button.dataset.userId));
        if (!user || !window.confirm(`Delete ${user.email} and their LitLens data? This cannot be undone.`)) return;
        try {
          await api(`/api/admin/users/${user.id}`, { method: "DELETE" });
          toast("Account deleted");
          loadAdmin();
        } catch (err) { toast(err.message); }
      });
    });
  } catch (err) {
    metrics.innerHTML = "";
    message.textContent = err.message;
  }
}

// ---------------------------------------------------------------- boot
(async function init() {
  buildSus();
  try { state.meta = await api("/api/meta"); } catch { state.meta = { genres: [], providers: [] }; }
  if (state.token) {
    try { setLoggedIn(await api("/api/me")); show("scan"); return; } catch {}
  }
  show("auth");
})();
