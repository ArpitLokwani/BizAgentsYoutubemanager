import { initializeApp } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js";
import { getAuth, GoogleAuthProvider, onAuthStateChanged, signInWithPopup, signOut } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";

const firebaseConfig = {
  apiKey: "AIzaSyBPgHvhsEI4LIJAkz1bp2S75-v6enCPPL4",
  authDomain: "brandlinker-8fadd.firebaseapp.com",
  projectId: "brandlinker-8fadd",
  storageBucket: "brandlinker-8fadd.firebasestorage.app",
  messagingSenderId: "486806356662",
  appId: "1:486806356662:web:93af434d5408335ba6dc17"
};
const auth = getAuth(initializeApp(firebaseConfig));
const provider = new GoogleAuthProvider();
provider.setCustomParameters({ prompt: "select_account" });
const API_BASE = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? location.origin
  : "https://bizagentsyoutubemanager-production.up.railway.app";
const $ = (id) => document.getElementById(id);
let cachedUsers = [];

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
  const user = auth.currentUser;
  if (!user) throw new Error("Sign in with your admin Google account.");
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${await user.getIdToken(true)}`,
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
      <td>${Number(user.total_shorts || 0)}</td>
      <td><span class="badge ${user.disabled ? "disabled" : "active"}">${user.disabled ? "Disabled" : "Enabled"}</span></td>
      <td><button class="table-action ${user.disabled ? "enable" : "danger"}" data-user-status="${escapeHtml(user.uid)}" data-disabled="${user.disabled ? "false" : "true"}">${user.disabled ? "Enable" : "Disable"}</button></td>
    </tr>`).join("") : '<tr><td colspan="6" class="empty-cell">No matching users.</td></tr>';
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
    $("dashboard").hidden = false;
    setStatus(`Signed in as ${auth.currentUser.email}.`);
  } catch (error) {
    $("dashboard").hidden = true;
    setStatus(error.message, true);
  }
}

$("signInButton").addEventListener("click", async () => {
  try { await signInWithPopup(auth, provider); }
  catch (error) { setStatus(error.message || "Google sign-in failed.", true); }
});
$("signOutButton").addEventListener("click", () => signOut(auth));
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

onAuthStateChanged(auth, (user) => {
  $("signInButton").hidden = Boolean(user);
  $("signOutButton").hidden = !user;
  $("refreshButton").hidden = !user;
  $("dashboard").hidden = true;
  if (user) loadDashboard();
  else setStatus("Sign in with your authorized admin Google account.");
});
