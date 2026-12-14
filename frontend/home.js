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
const RAZORPAY_PLAN_URLS = {
  starter: "https://rzp.io/rzp/S57iCuQ",
  professional: "https://rzp.io/rzp/ZPyAGpSe"
};
const API_BASE = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? location.origin
  : "https://bizagentsyoutubemanager-production.up.railway.app";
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

document.querySelectorAll("[data-plan]").forEach((button) => {
  button.addEventListener("click", async () => {
    const originalText = button.innerHTML;
    button.disabled = true;
    button.textContent = "Preparing secure checkout…";
    try {
      const user = auth.currentUser || (await signInWithPopup(auth, google)).user;
      const paymentPage = RAZORPAY_PLAN_URLS[button.dataset.plan];
      if (paymentPage) {
        const token = await user.getIdToken(true);
        const intentResponse = await fetch(`${API_BASE}/api/payments/razorpay/intent`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ plan_id: button.dataset.plan })
        });
        const intentResult = await intentResponse.json().catch(() => ({}));
        if (!intentResponse.ok) throw new Error(intentResult.detail || "Could not start checkout.");
        const checkoutUrl = new URL(paymentPage);
        if (user.email) checkoutUrl.searchParams.set("email", user.email);
        window.location.assign(checkoutUrl.toString());
        return;
      }
      const token = await user.getIdToken(true);
      const response = await fetch(`${API_BASE}/api/payments/razorpay/create-link`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`
        },
        body: JSON.stringify({ plan_id: button.dataset.plan })
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Could not start checkout.");
      window.location.assign(data.payment_url);
    } catch (error) {
      showNotice(error.message || "Could not start checkout. Please try again.");
      button.disabled = false;
      button.innerHTML = originalText;
    }
  });
});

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
