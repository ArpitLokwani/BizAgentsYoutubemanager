import { initializeApp } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js";
import {
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  signInWithPopup,
  signOut
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";
import {
  doc,
  getDoc,
  getFirestore,
  serverTimestamp,
  setDoc
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-firestore.js";

const firebaseConfig = {
  apiKey: "AIzaSyBPgHvhsEI4LIJAkz1bp2S75-v6enCPPL4",
  authDomain: "brandlinker-8fadd.firebaseapp.com",
  projectId: "brandlinker-8fadd",
  storageBucket: "brandlinker-8fadd.firebasestorage.app",
  messagingSenderId: "486806356662",
  appId: "1:486806356662:web:93af434d5408335ba6dc17"
};

const firebaseApp = initializeApp(firebaseConfig);
const auth = getAuth(firebaseApp);
const db = getFirestore(firebaseApp);
const API_BASE = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? location.origin
  : "https://bizagentsyoutubemanager-production.up.railway.app";
const provider = new GoogleAuthProvider();
provider.setCustomParameters({ prompt: "select_account" });
window.gyneeAuth = auth;

async function ensureGyneeProfile(user) {
  const profileRef = doc(db, "gyneeUsers", user.uid);
  const existing = await getDoc(profileRef);
  if (existing.exists()) return existing.data();

  const profile = {
    userId: user.uid,
    name: user.displayName || "Gynee Studio User",
    mobile: "",
    email: user.email || "",
    role: "customer",
    createdAt: serverTimestamp(),
    updatedAt: serverTimestamp()
  };
  await setDoc(profileRef, profile);
  return profile;
}

document.getElementById("appSignInButton")?.addEventListener("click", async () => {
  try {
    await signInWithPopup(auth, provider);
  } catch (error) {
    window.alert(`Google sign-in failed: ${error.message}`);
  }
});
document.getElementById("appSignOutButton")?.addEventListener("click", async () => {
  const user = auth.currentUser;
  if (!user) return;

  try {
    const token = await user.getIdToken();
    const response = await fetch(`${API_BASE}/api/youtube/disconnect`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` }
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(result.detail || "Could not disconnect your YouTube account.");
    }
    await signOut(auth);
    window.location.assign("/");
  } catch (error) {
    window.alert(`Sign-out failed: ${error.message}`);
  }
});

onAuthStateChanged(auth, async (user) => {
  const signIn = document.getElementById("appSignInButton");
  const signOutButton = document.getElementById("appSignOutButton");
  const name = document.getElementById("appAccountName");
  const avatar = document.getElementById("appAccountAvatar");
  const accountStatus = document.getElementById("appAccountPlan");
  if (!signIn || !signOutButton) return;

  const badge = document.getElementById("accountPlanBadge");
  badge.hidden = true;
  accountStatus.hidden = false;
  signIn.hidden = Boolean(user);
  signOutButton.hidden = !user;
  if (!user) {
    name.textContent = "Sign in to Gynee";
    avatar.textContent = "G";
    accountStatus.textContent = "Google account";
    window.dispatchEvent(new CustomEvent("gynee-auth-state-changed", {
      detail: { signedIn: false }
    }));
    return;
  }

  name.textContent = user.displayName || user.email || "Google account";
  avatar.textContent = (user.displayName || user.email || "G").charAt(0).toUpperCase();
  let profileSaved = false;
  accountStatus.textContent = "Saving profile…";
  try {
    const profile = await ensureGyneeProfile(user);
    if (auth.currentUser !== user) return;
    profileSaved = true;
    name.textContent = profile.name || user.displayName || user.email || "Google account";
  } catch (error) {
    if (auth.currentUser !== user) return;
    accountStatus.textContent = "Profile save failed";
    console.error("Could not save Firebase user profile:", error);
  }
  if (profileSaved) accountStatus.textContent = "Loading plan…";
  try {
    const response = await fetch(`${API_BASE}/api/account/session`, {
      method: "POST",
      headers: { Authorization: `Bearer ${await user.getIdToken()}` }
    });
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(result.detail || "Could not sync Gynee account activity.");
    }
    const { plan, free_video_available: freeAvailable } = await response.json();
    if (auth.currentUser !== user) return;
    if (!plan) throw new Error("Missing account plan");
    badge.textContent = plan;
    badge.hidden = false;
    if (profileSaved && plan === "Free" && typeof freeAvailable === "boolean") {
      accountStatus.textContent = freeAvailable ? "1 free video available" : "Free video used";
    } else {
      accountStatus.hidden = profileSaved;
    }
  } catch (error) {
    if (auth.currentUser !== user) return;
    accountStatus.textContent = "Plan unavailable";
    console.error("Could not load account plan:", error);
  }
  window.dispatchEvent(new CustomEvent("gynee-auth-state-changed", {
    detail: { signedIn: Boolean(user) }
  }));
});
