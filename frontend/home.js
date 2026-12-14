import { initializeApp } from "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js";
import {
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  signInWithPopup
} from "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js";

const firebaseConfig = {
  apiKey: "AIzaSyBPgHvhsEI4LIJAkz1bp2S75-v6enCPPL4",
  authDomain: "brandlinker-8fadd.firebaseapp.com",
  projectId: "brandlinker-8fadd",
  storageBucket: "brandlinker-8fadd.firebasestorage.app",
  messagingSenderId: "486806356662",
  appId: "1:486806356662:web:93af434d5408335ba6dc17"
};
const auth = getAuth(initializeApp(firebaseConfig));
const google = new GoogleAuthProvider();
google.setCustomParameters({ prompt: "select_account" });
const notice = document.getElementById("authNotice");
let noticeTimer;

function showNotice(message) {
  notice.textContent = message;
  notice.classList.add("show");
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => notice.classList.remove("show"), 5000);
}

document.querySelectorAll("[data-auth]").forEach((button) => {
  button.addEventListener("click", async () => {
    if (auth.currentUser) {
      window.location.assign("/studio");
      return;
    }
    const originalText = button.innerHTML;
    button.disabled = true;
    button.innerHTML = "Opening Google…";
    try {
      await signInWithPopup(auth, google);
      window.location.assign("/studio");
    } catch (error) {
      const detail = error.code === "auth/unauthorized-domain"
        ? "This site needs to be added to Firebase Authentication's authorized domains."
        : error.code === "auth/popup-closed-by-user"
          ? "The Google sign-in window was closed before finishing."
          : error.message || "Please try signing in again.";
      showNotice(`Google sign-in could not finish. ${detail}`);
      button.disabled = false;
      button.innerHTML = originalText;
    }
  });
});

onAuthStateChanged(auth, (user) => {
  if (!user) return;
  document.querySelectorAll('[data-auth="signin"]').forEach((button) => {
    button.textContent = "Open Studio";
  });
  document.querySelectorAll('[data-auth="signup"]').forEach((button) => {
    button.textContent = "Open Studio →";
  });
});
