import { initializeApp } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js";
import {
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  signInWithPopup,
  signOut
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";

const firebaseConfig = {
  apiKey: "AIzaSyBPgHvhsEI4LIJAkz1bp2S75-v6enCPPL4",
  authDomain: "brandlinker-8fadd.firebaseapp.com",
  projectId: "brandlinker-8fadd",
  storageBucket: "brandlinker-8fadd.firebasestorage.app",
  messagingSenderId: "486806356662",
  appId: "1:486806356662:web:93af434d5408335ba6dc17"
};

const API_BASE = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? location.origin
  : "https://bizagentsyoutubemanager-production.up.railway.app";

const auth = getAuth(initializeApp(firebaseConfig));
const provider = new GoogleAuthProvider();
provider.setCustomParameters({ prompt: "select_account" });
window.gyneeAuth = auth;

const escapeHtml = (value = "") => String(value).replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"
}[char]));

async function request(path) {
  if (!auth.currentUser) throw new Error("Sign in with Google to continue.");
  const token = await auth.currentUser.getIdToken();
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { Authorization: `Bearer ${token}` }
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "Could not load account data.");
  return data;
}

async function loadShorts() {
  const container = document.getElementById("myShortsList");
  if (!container || !auth.currentUser) return;
  container.innerHTML = '<div class="empty-state"><strong>Loading your Shorts…</strong></div>';
  try {
    const { shorts = [] } = await request("/api/shorts");
    if (!shorts.length) {
      container.innerHTML = '<div class="empty-state"><strong>No Shorts saved yet</strong><span>Create a Short and it will appear here.</span></div>';
      return;
    }
    container.innerHTML = `<div class="account-shorts-list">${shorts.map((short) => {
      return `<article class="account-short-row">
        <div><strong>${escapeHtml(short.title || short.topic || "Untitled Short")}</strong>
          <span>${escapeHtml(short.topic || "")} · ${escapeHtml(short.duration || "")} sec · ${escapeHtml(short.visualMode || "images")}</span>
          <small>${escapeHtml(short.createdAt ? new Date(short.createdAt).toLocaleString() : "Recently created")}</small></div>
        ${short.videoUrl ? `<button class="secondary-button" type="button" data-short-video="${escapeHtml(short.id)}">Open video</button>` : ""}
      </article>`;
    }).join("")}</div>`;
  } catch (error) {
    container.innerHTML = `<div class="empty-state"><strong>${escapeHtml(error.message)}</strong></div>`;
  }
}

document.getElementById("myShortsList")?.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-short-video]");
  if (!button) return;
  const popup = window.open("about:blank", "_blank");
  try {
    const token = await auth.currentUser.getIdToken();
    const response = await fetch(`${API_BASE}/api/shorts/${encodeURIComponent(button.dataset.shortVideo)}/video`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    if (!response.ok) throw new Error("Could not open this video.");
    const videoUrl = URL.createObjectURL(await response.blob());
    if (popup) popup.location = videoUrl;
    else window.location.href = videoUrl;
  } catch (error) {
    popup?.close();
    window.alert(error.message);
  }
});

document.getElementById("appSignInButton")?.addEventListener("click", async () => {
  try { await signInWithPopup(auth, provider); }
  catch (error) { window.alert(`Google sign-in failed: ${error.message}`); }
});
document.getElementById("appSignOutButton")?.addEventListener("click", () => signOut(auth));
document.getElementById("refreshShortsButton")?.addEventListener("click", loadShorts);
document.getElementById("myShortsNav")?.addEventListener("click", loadShorts);

onAuthStateChanged(auth, async (user) => {
  const signIn = document.getElementById("appSignInButton");
  const signOutButton = document.getElementById("appSignOutButton");
  const name = document.getElementById("appAccountName");
  const avatar = document.getElementById("appAccountAvatar");
  const plan = document.getElementById("appAccountPlan");
  if (!signIn || !signOutButton) return;
  signIn.hidden = Boolean(user);
  signOutButton.hidden = !user;
  if (!user) {
    name.textContent = "Sign in to Gynee";
    avatar.textContent = "G";
    plan.textContent = "Plan: unassigned";
    const shortsContainer = document.getElementById("myShortsList");
    if (shortsContainer) shortsContainer.innerHTML = '<div class="empty-state"><strong>Sign in to view your Shorts</strong></div>';
    return;
  }
  name.textContent = user.displayName || user.email || "Google account";
  avatar.textContent = (user.displayName || user.email || "G").charAt(0).toUpperCase();
  try {
    const profile = await request("/api/me");
    plan.textContent = `Plan: ${profile.planId || "unassigned"}`;
  } catch (error) {
    plan.textContent = "Account data unavailable";
    console.error("Could not load Gynee account profile:", error);
  }
  if (document.getElementById("page-shorts")?.classList.contains("active")) loadShorts();
});
