const API_BASE = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? location.origin
  : "https://bizagentsyoutubemanager-production.up.railway.app";
const $ = (id) => document.getElementById(id);
let cachedUsers = [];
const SESSION_KEY = "gyneeAdminSession";

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function setStatus(message, isError = false) {
  $("statusMessage").textContent = message;
  $("statusMessage").classList.toggle("error", isError);
}

async function api(path, options = {}) {
  const token = sessionStorage.getItem(SESSION_KEY);
  if (!token) throw new Error("Sign in to the admin panel.");
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(options.headers || {})
    }
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.detail || "The admin request failed.");
  return result;
}

function renderUsers(users) {
  cachedUsers = users;
  const query = $("userSearch").value.trim().toLowerCase();
  const filtered = users.filter((user) => `${user.name} ${user.email}`.toLowerCase().includes(query));
  $("usersTable").innerHTML = filtered.length ? filtered.map((user) => `
    <tr>
      <td><span class="user-name">${escapeHtml(user.name || "Gynee user")}</span><span class="muted">${escapeHtml(user.email)}</span></td>
      <td>${escapeHtml(formatDate(user.first_seen))}</td>
      <td>${escapeHtml(formatDate(user.last_seen))}</td>
      <td>${escapeHtml((user.plan_name || "Free").replace(/^./, c => c.toUpperCase()))}: ${Number(user.plan_shorts_used || 0)}/${Number(user.plan_monthly_limit || 0)}<span class="muted">${Number(user.total_shorts || 0)} total Shorts</span></td>
      <td>${escapeHtml(formatDate(user.plan_expires_at))}</td>
      <td><span class="badge ${user.disabled ? "disabled" : "active"}">${user.disabled ? "Disabled" : "Enabled"}</span></td>
      <td><button class="table-action ${user.disabled ? "enable" : "danger"}" data-user-status="${escapeHtml(user.uid)}" data-disabled="${user.disabled ? "false" : "true"}">${user.disabled ? "Enable" : "Disable"}</button></td>
    </tr>`).join("") : '<tr><td colspan="7" class="empty-cell">No matching users.</td></tr>';
}

function renderPayments(payments) {
  $("paymentsTable").innerHTML = payments.length ? payments.map(payment => `
    <tr><td>${escapeHtml(payment.email || "Unmatched payment")}</td>
      <td>${escapeHtml(payment.plan_name || "—")}</td>
      <td>${escapeHtml(payment.currency || "INR")} ${(Number(payment.amount || 0) / 100).toLocaleString("en-IN", { minimumFractionDigits: 2 })}</td>
      <td><span class="badge ${payment.status === "captured" ? "active" : "disabled"}">${escapeHtml(payment.status)}</span></td>
      <td>${escapeHtml(formatDate(payment.captured_at))}</td><td>${escapeHtml(formatDate(payment.expires_at))}</td></tr>
  `).join("") : '<tr><td colspan="6" class="empty-cell">No Razorpay payments received yet.</td></tr>';
}

function renderShorts(shorts) {
  $("shortsTable").innerHTML = shorts.length ? shorts.map((short) => {
    const videoLink = short.video_url
      ? `<a href="${escapeHtml(API_BASE + short.video_url)}" target="_blank" rel="noopener">Open</a>`
      : "—";
    return `<tr><td>${escapeHtml(short.name || short.email)}<span class="muted">${escapeHtml(short.email)}</span></td>
      <td>${escapeHtml(short.topic)}</td><td>${Number(short.duration)} sec</td><td>${escapeHtml(short.visual_mode)}</td>
      <td>${escapeHtml(formatDate(short.created_at))}</td><td>${videoLink}</td></tr>`;
  }).join("") : '<tr><td colspan="6" class="empty-cell">No shorts have been recorded yet.</td></tr>';
}

function renderActivity(activity) {
  $("activityTable").innerHTML = activity.length ? activity.map((item) => `
    <tr><td>${escapeHtml(item.name || item.email)}<span class="muted">${escapeHtml(item.email)}</span></td>
      <td>${escapeHtml(item.action.replaceAll("_", " "))}</td><td>${escapeHtml(item.detail || "—")}</td>
      <td>${escapeHtml(formatDate(item.created_at))}</td></tr>`).join("")
    : '<tr><td colspan="4" class="empty-cell">No user activity recorded yet.</td></tr>';
}

async function loadDashboard() {
  setStatus("Loading Gynee data…");
  try {
    const data = await api("/api/admin/dashboard");
    $("visitorCount").textContent = Number(data.stats.visitors || 0).toLocaleString();
    $("pageViewCount").textContent = Number(data.stats.page_views || 0).toLocaleString();
    $("userCount").textContent = Number(data.stats.users || 0).toLocaleString();
    $("shortCount").textContent = Number(data.stats.shorts || 0).toLocaleString();
    renderUsers(data.users || []);
    renderShorts(data.shorts || []);
    renderActivity(data.activity || []);
    renderPayments(data.payments || []);
    $("dashboard").hidden = false;
    $("adminLoginForm").hidden = true;
    setStatus("Signed in to the admin dashboard.");
  } catch (error) {
    $("dashboard").hidden = true;
    if (error.message.includes("session expired")) {
      sessionStorage.removeItem(SESSION_KEY);
      $("adminLoginForm").hidden = false;
      $("signOutButton").hidden = true;
    }
    setStatus(error.message, true);
  }
}

$("adminLoginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("loginButton");
  button.disabled = true;
  button.textContent = "Signing in…";
  try {
    const response = await fetch(`${API_BASE}/api/admin/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("adminEmail").value, password: $("adminPassword").value })
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || "Admin sign-in failed.");
    sessionStorage.setItem(SESSION_KEY, result.access_token);
    $("adminPassword").value = "";
    $("signOutButton").hidden = false;
    $("refreshButton").hidden = false;
    await loadDashboard();
  } catch (error) {
    setStatus(error.message || "Admin sign-in failed.", true);
  } finally {
    button.disabled = false;
    button.textContent = "Sign in";
  }
});
$("signOutButton").addEventListener("click", () => {
  sessionStorage.removeItem(SESSION_KEY);
  $("adminLoginForm").hidden = false;
  $("dashboard").hidden = true;
  $("signOutButton").hidden = true;
  setStatus("You are signed out.");
});
$("refreshButton").addEventListener("click", loadDashboard);
$("userSearch").addEventListener("input", () => renderUsers(cachedUsers));
$("usersTable").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-user-status]");
  if (!button) return;
  button.disabled = true;
  try {
    await api(`/api/admin/users/${encodeURIComponent(button.dataset.userStatus)}/status`, {
      method: "PUT",
      body: JSON.stringify({ disabled: button.dataset.disabled === "true" })
    });
    await loadDashboard();
  } catch (error) {
    setStatus(error.message, true);
    button.disabled = false;
  }
});

if (sessionStorage.getItem(SESSION_KEY)) {
  $("signOutButton").hidden = false;
  $("refreshButton").hidden = false;
  loadDashboard();
} else {
  $("adminLoginForm").hidden = false;
  $("signOutButton").hidden = true;
  $("refreshButton").hidden = true;
}
