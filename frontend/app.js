
const API_BASE = ["localhost", "127.0.0.1"].includes(window.location.hostname)
    ? window.location.origin
    : "https://bizagentsyoutubemanager-production.up.railway.app";

function apiUrl(path) {
    return new URL(path, API_BASE).toString();
}

let currentShort = null;
let currentChannel = null;
let channels = [];
let automations = [];
let progressInterval = null;


// ============================================================
// DOM HELPERS
// ============================================================

const $ = (id) => document.getElementById(id);

function showToast(message, type = "success") {
    const toast = $("toast");

    if (!toast) return;

    toast.textContent = message;
    toast.className = `toast show ${type}`;

    setTimeout(() => {
        toast.className = "toast";
    }, 3500);
}

function escapeHtml(value = "") {
    return String(value).replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#039;"
    })[char]);
}

async function apiRequest(url, options = {}) {
    const { forceAuthRefresh = false, ...requestOptions } = options;
    const token = window.gyneeAuth?.currentUser
        ? await window.gyneeAuth.currentUser.getIdToken(forceAuthRefresh)
        : null;
    const response = await fetch(`${API_BASE}${url}`, {
        ...requestOptions,
        headers: {
            ...(options.body && !(options.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
            ...(url === "/api/create-short" ? { Accept: "multipart/form-data" } : {}),
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
            ...options.headers
        }
    });

    if (response.ok && response.headers.get("Content-Type")?.startsWith("multipart/form-data")) {
        const parts = await response.formData();
        const video = parts.get("video");
        if (!(video instanceof Blob) || !video.size) throw new Error("The video download was incomplete.");
        return { ...JSON.parse(parts.get("metadata")), video };
    }

    let data = {};

    try {
        data = await response.json();
    } catch {
        data = {};
    }

    if (!response.ok) {
        if (response.status === 402) {
            showFreeVideoUsed();
            navigateTo("pricing");
            throw new Error(data.detail || "Choose a subscription to create more videos.");
        }
        throw new Error(
            data.detail || data.message || `Request failed (${response.status})`
        );
    }

    return data;
}

function showFreeVideoUsed() {
    $("appAccountPlan").textContent = "Free video used";
    $("appAccountPlan").hidden = false;
}

function updateFreeVideoPrompt(cardId, result) {
    const prompt = $(cardId).querySelector('[data-go="pricing"]');
    prompt.classList.toggle("hidden", !result.free_video_used);
    if (result.free_video_used) showFreeVideoUsed();
}

function setButtonLoading(button, loading, loadingText = "Please wait...") {
    if (!button) return;

    if (loading) {
        button.dataset.originalText = button.innerHTML;
        button.disabled = true;
        button.innerHTML = loadingText;
    } else {
        button.disabled = false;
        button.innerHTML = button.dataset.originalText || button.innerHTML;
    }
}

function formatDate(value) {
    if (!value) return "Not scheduled";

    const date = new Date(value);

    if (Number.isNaN(date.getTime())) {
        return value;
    }

    return date.toLocaleString([], {
        dateStyle: "medium",
        timeStyle: "short"
    });
}

function getLocalDateString(date = new Date()) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");

    return `${year}-${month}-${day}`;
}


// ============================================================
// VOICE HELPERS
// ============================================================

function getVoiceGender(elementId) {
    const selector = $(elementId);
    const value = selector?.value || "female_soft";

    return value.startsWith("male_") ? "male" : "female";
}

function getVoiceLabel(value) {
    const voice = String(value || "").toLowerCase();

    if (voice.startsWith("male")) {
        return "Male";
    }

    return "Female";
}


// ============================================================
// PAGE NAVIGATION
// ============================================================

const pageInfo = {
    dashboard: {
        title: "Dashboard",
        subtitle: "Your videos, channels, and publishing schedule."
    },

    create: {
        title: "Create Short",
        subtitle: "Generate engaging YouTube Shorts with AI."
    },

    viral: {
        title: "Make Viral Videos",
        subtitle: "Analyze a reference and create an original Short."
    },

    scheduler: {
        title: "Scheduler",
        subtitle: "Automate your YouTube content generation and publishing."
    },

    channels: {
        title: "YouTube Channels",
        subtitle: "Manage your connected YouTube accounts and channels."
    },

    feedback: {
        title: "Submit Feedback",
        subtitle: "Help us improve Gynee Studio."
    },

    pricing: {
        title: "Pricing",
        subtitle: "Compare monthly plans and choose how many Shorts you want to create."
    }
};


const compactLayout = window.matchMedia("(max-width: 960px)");
const menuBackdrop = document.querySelector(".menu-backdrop");

function setMenuOpen(open) {
    const expanded = compactLayout.matches && open;
    $("studioSidebar").classList.toggle("is-open", expanded);
    $("openMenu").setAttribute("aria-expanded", String(expanded));
    document.querySelector(".main-content").inert = expanded;
    menuBackdrop.hidden = !expanded;
    if (compactLayout.matches) $(expanded ? "closeMenu" : "openMenu").focus({ preventScroll: true });
}

$("openMenu").addEventListener("click", () => setMenuOpen(true));
$("closeMenu").addEventListener("click", () => setMenuOpen(false));
menuBackdrop.addEventListener("click", () => setMenuOpen(false));
compactLayout.addEventListener("change", () => setMenuOpen(false));
document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !menuBackdrop.hidden) setMenuOpen(false);
});

function navigateTo(page) {
    if (!pageInfo[page]) {
        console.warn("Unknown page:", page);
        return;
    }

    if (!menuBackdrop.hidden) setMenuOpen(false);

    document.querySelectorAll(".page").forEach(section => {
        section.classList.remove("active");
    });

    document.querySelectorAll(".nav-item").forEach(button => {
        button.classList.toggle(
            "active",
            button.dataset.page === page
        );
    });

    const target = $(`page-${page}`);

    if (!target) {
        console.error(`Page section not found: page-${page}`);
        return;
    }

    target.classList.add("active");

    if ($("pageTitle")) {
        $("pageTitle").textContent = pageInfo[page].title;
    }

    if ($("pageSubtitle")) {
        $("pageSubtitle").textContent = pageInfo[page].subtitle;
    }

    if (page === "scheduler") {
        loadAutomations();
        loadChannels();
    }

    if (page === "channels") {
        loadChannels();
    }

    if (page === "dashboard") {
        loadDashboard();
    }

    // Pricing is a static page and does not need an API request.

    window.scrollTo({
        top: 0,
        behavior: "smooth"
    });
}


document.querySelectorAll("[data-page]").forEach(button => {
    button.addEventListener("click", () => {
        navigateTo(button.dataset.page);
    });
});


document.querySelectorAll("[data-go]").forEach(button => {
    button.addEventListener("click", () => {
        navigateTo(button.dataset.go);
    });
});


// ============================================================
// FEEDBACK
// ============================================================

const feedbackForm = $("feedbackForm");
const feedbackStatus = $("feedbackStatus");
const feedbackEmail = $("feedbackEmail");

function clearFeedbackStatus() {
    feedbackStatus.textContent = "";
    feedbackStatus.classList.remove("error");
    feedbackEmail.hidden = true;
    feedbackEmail.removeAttribute("href");
}

feedbackForm.addEventListener("input", clearFeedbackStatus);
feedbackForm.addEventListener("submit", async event => {
    event.preventDefault();
    const button = $("sendFeedback");
    if (button.disabled) return;
    clearFeedbackStatus();

    const answers = {};
    const sections = [];
    for (const field of feedbackForm.querySelectorAll("textarea")) {
        const value = field.value.trim();
        if (!value) continue;
        answers[field.name] = value;
        sections.push(field.labels[0].textContent + "\n" + value);
    }

    if (!sections.length) {
        feedbackStatus.classList.add("error");
        feedbackStatus.textContent = "Please answer at least one question.";
        const first = $("feedbackImprovements");
        first.setCustomValidity(feedbackStatus.textContent);
        first.reportValidity();
        first.setCustomValidity("");
        return;
    }

    setButtonLoading(button, true, "Sending…");
    const fields = feedbackForm.querySelectorAll("textarea");
    fields.forEach(field => { field.readOnly = true; });
    try {
        if (!window.gyneeAuth?.currentUser) throw new Error("Sign in to submit feedback, or use your email app.");
        const result = await apiRequest("/api/feedback", {
            method: "POST",
            body: JSON.stringify(answers)
        });
        if (!result.success) throw new Error("We couldn't confirm delivery. Your comments are still here.");
        feedbackForm.reset();
        feedbackStatus.textContent = "Thank you! Your feedback was sent to info@gyneeai.com.";
    } catch (error) {
        feedbackStatus.classList.add("error");
        feedbackStatus.textContent = error.message;
        feedbackEmail.href = "mailto:info@gyneeai.com?subject=Gynee%20Studio%20feedback&body="
            + encodeURIComponent(sections.join("\n\n"));
        feedbackEmail.hidden = false;
    } finally {
        fields.forEach(field => { field.readOnly = false; });
        setButtonLoading(button, false);
        if ($("page-feedback").classList.contains("active")) {
            const message = feedbackEmail.hidden ? feedbackStatus : feedbackEmail;
            message.scrollIntoView({ block: "nearest" });
        }
    }
});


// ============================================================
// YOUTUBE CONNECTION
// ============================================================

async function connectYouTube() {
    try {
        if (!window.gyneeAuth?.currentUser) {
            throw new Error("Sign in to Gynee with Google before connecting YouTube.");
        }
        if (currentShort?.video && !window.confirm(
            "Connecting YouTube will leave Studio and clear your video. Download it first, or continue to connect."
        )) return;
        const data = await apiRequest("/api/youtube/connect", {
            forceAuthRefresh: true
        });

        if (!data.authorization_url) {
            throw new Error("Google authorization URL was not returned.");
        }

        window.location.href = data.authorization_url;

    } catch (error) {
        showToast(error.message, "error");
    }
}


async function loadYouTubeStatus() {
    try {
        const data = await apiRequest("/api/youtube/status");

        updateConnectionUI(data);

    } catch (error) {
        console.error("YouTube status error:", error);

        updateConnectionUI({
            connected: false,
            channel: null
        });
    }
}


function updateConnectionUI(data) {
    const connected = Boolean(data.connected);
    const channel = data.channel || null;

    if ($("topConnectionStatus")) {
        $("topConnectionStatus").innerHTML = connected
            ? `<span class="status-dot online"></span><span>YouTube connected</span>`
            : `<span class="status-dot offline"></span><span>YouTube not connected</span>`;
    }

    if ($("sidebarStatusDot")) {
        $("sidebarStatusDot").classList.toggle("online", connected);
    }

    if ($("sidebarChannelName")) {
        $("sidebarChannelName").textContent =
            channel?.title || "No channel connected";
    }

    if ($("sidebarChannelStatus")) {
        $("sidebarChannelStatus").textContent =
            connected ? "Connected" : "Connect YouTube";
    }

    if ($("sidebarConnectButton")) {
        $("sidebarConnectButton").classList.toggle("hidden", connected);
    }

    if ($("disconnectYoutubeButton")) {
        $("disconnectYoutubeButton").classList.toggle("hidden", !connected);
    }

    if ($("accountConnectionBadge")) {
        $("accountConnectionBadge").textContent = connected ? "Connected" : "Not connected";
    }

    if (connected) {
        currentChannel = {
            id: channel.id || channel.channel_id || "",
            title: channel.title || "YouTube Channel",
            handle: channel.custom_url || channel.handle || "",
            thumbnail: channel.thumbnail || "",
            subscribers: channel.subscribers || 0,
            active: true
        };

        if ($("topAvatar")) {
            $("topAvatar").textContent =
                (channel.title || "A").charAt(0).toUpperCase();
        }

    } else {
        currentChannel = null;

        if ($("topAvatar")) {
            $("topAvatar").textContent = "A";
        }
    }
}


function handleOAuthResult() {
    const params = new URLSearchParams(window.location.search);

    if (params.get("youtube_connected") === "true") {
        showToast("YouTube account connected successfully.");

        window.history.replaceState({}, document.title, window.location.pathname);

        loadYouTubeStatus();
        loadChannels();
    }

    const error = params.get("youtube_error");

    if (error) {
        showToast(`YouTube connection failed: ${error}`, "error");

        window.history.replaceState({}, document.title, window.location.pathname);
    }
}


if ($("sidebarConnectButton")) {
    $("sidebarConnectButton").addEventListener("click", connectYouTube);
}

if ($("emptyConnectButton")) {
    $("emptyConnectButton").addEventListener("click", connectYouTube);
}

if ($("addYoutubeAccountButton")) {
    $("addYoutubeAccountButton").addEventListener("click", connectYouTube);
}

async function disconnectYouTube() {
    const button = $("disconnectYoutubeButton");

    try {
        setButtonLoading(button, true, "Disconnecting...");
        await apiRequest("/api/youtube/disconnect", { method: "POST" });
        channels = [];
        currentChannel = null;
        updateConnectionUI({ connected: false, channel: null });
        renderChannels([]);
        populateChannelDropdown();

        if ($("connectedAccountsCount")) {
            $("connectedAccountsCount").textContent = "0 connected accounts";
        }
        if ($("statChannels")) {
            $("statChannels").textContent = "0";
        }

        showToast("YouTube disconnected from Gynee Studio.");
    } catch (error) {
        showToast(`Could not disconnect YouTube: ${error.message}`, "error");
    } finally {
        setButtonLoading(button, false);
    }
}

if ($("disconnectYoutubeButton")) {
    $("disconnectYoutubeButton").addEventListener("click", disconnectYouTube);
}


// ============================================================
// CHANNEL MANAGEMENT
// ============================================================

async function loadChannels() {
    try {
        const data = await apiRequest("/api/youtube/accounts");

        const accounts = data.accounts || [];

        channels = [];

        accounts.forEach(account => {
            (account.channels || []).forEach(channel => {
                channels.push({
                    ...channel,
                    account_id: account.id,
                    account_email: account.email
                });
            });
        });

        const activeChannel =
            channels.find(channel => channel.active) || null;

        if (activeChannel) {
            currentChannel = activeChannel;
        }

        renderChannels(accounts);
        populateChannelDropdown();

        if ($("connectedAccountsCount")) {
            $("connectedAccountsCount").textContent =
                `${accounts.length} connected account${accounts.length === 1 ? "" : "s"}`;
        }

        if ($("statChannels")) {
            $("statChannels").textContent = channels.length;
        }

        if ($("accountConnectionBadge")) {
            $("accountConnectionBadge").textContent =
                accounts.length ? "Connected" : "Not connected";

            $("accountConnectionBadge").classList.toggle(
                "success-badge",
                accounts.length > 0
            );
        }

        updateSidebarChannel();

    } catch (error) {
        console.warn(
            "Multi-account API is not available yet:",
            error.message
        );

        // Fallback for the existing single-account OAuth backend.

        try {
            const status = await apiRequest("/api/youtube/status");

            if (status.connected && status.channel) {
                const channel = {
                    id: status.channel.id || status.channel.channel_id || "current",
                    title: status.channel.title || "Connected YouTube Channel",
                    handle: status.channel.custom_url || status.channel.handle || "",
                    thumbnail: status.channel.thumbnail || "",
                    subscribers: status.channel.subscribers || 0,
                    active: true,
                    account_email: "Connected Google account"
                };

                channels = [channel];
                currentChannel = channel;

                renderChannels([]);
                populateChannelDropdown();
                updateSidebarChannel();

                if ($("connectedAccountsCount")) {
                    $("connectedAccountsCount").textContent = "1 connected account";
                }

                if ($("statChannels")) {
                    $("statChannels").textContent = "1";
                }

                if ($("accountConnectionBadge")) {
                    $("accountConnectionBadge").textContent = "Connected";
                }

            } else {
                channels = [];
                currentChannel = null;

                renderChannels([]);
                populateChannelDropdown();
            }

        } catch {
            channels = [];

            renderChannels([]);
            populateChannelDropdown();
        }
    }
}


function renderChannels(accounts) {
    const container = $("channelsList");

    if (!container) return;

    if (!channels.length) {
        container.innerHTML = `
            <div class="panel empty-state">
                <div class="empty-icon">▶</div>
                <strong>No YouTube channels connected</strong>
                <span>Connect your Google account to get started.</span>
                <button class="primary-button" id="emptyConnectButtonAgain">
                    Connect YouTube
                </button>
            </div>
        `;

        const connectButton = $("emptyConnectButtonAgain");

        if (connectButton) {
            connectButton.addEventListener("click", connectYouTube);
        }

        return;
    }

    container.innerHTML = channels.map(channel => {
        const active = Boolean(channel.active);

        const thumbnail = channel.thumbnail
            ? `<img src="${escapeHtml(channel.thumbnail)}" alt="">`
            : `<span>▶</span>`;

        return `
            <article class="channel-card ${active ? "selected" : ""}">
                <div class="channel-card-top">
                    <div class="channel-avatar large">
                        ${thumbnail}
                    </div>

                    ${active
                        ? `<span class="active-label">✓ Active channel</span>`
                        : `<span class="inactive-label">Connected</span>`
                    }
                </div>

                <h3>${escapeHtml(channel.title || "YouTube Channel")}</h3>
                <p class="channel-handle">${escapeHtml(channel.handle || "")}</p>

                <div class="channel-meta">
                    <span>${escapeHtml(channel.account_email || "Google account")}</span>
                    <span>${Number(channel.subscribers || 0).toLocaleString()} subscribers</span>
                </div>

                <button
                    class="${active ? "secondary-button" : "primary-button"} full-button use-channel-button"
                    data-channel-id="${escapeHtml(channel.id)}"
                    ${active ? "disabled" : ""}
                >
                    ${active ? "Currently Active" : "Use This Channel"}
                </button>
            </article>
        `;
    }).join("");

    document.querySelectorAll(".use-channel-button").forEach(button => {
        button.addEventListener("click", () => {
            switchChannel(button.dataset.channelId);
        });
    });
}


async function switchChannel(channelId) {
    try {
        await apiRequest("/api/youtube/channels/active", {
            method: "POST",
            body: JSON.stringify({
                channel_id: channelId
            })
        });

        showToast("Active YouTube channel updated.");

        await loadChannels();

    } catch (error) {
        showToast(
            `Channel switching is not available yet: ${error.message}`,
            "error"
        );
    }
}


function populateChannelDropdown() {
    const select = $("automationChannel");

    if (!select) return;

    if (!channels.length) {
        select.innerHTML = `
            <option value="">Connect a YouTube channel first</option>
        `;
        return;
    }

    select.innerHTML = channels.map(channel => `
        <option value="${escapeHtml(channel.id)}" ${channel.active ? "selected" : ""}>
            ${escapeHtml(channel.title)}
            ${channel.active ? "(Active)" : ""}
        </option>
    `).join("");
}


function updateSidebarChannel() {
    if (!currentChannel) return;

    if ($("sidebarChannelName")) {
        $("sidebarChannelName").textContent =
            currentChannel.title || "YouTube Channel";
    }

    if ($("sidebarChannelStatus")) {
        $("sidebarChannelStatus").textContent =
            "Active publishing channel";
    }

    if ($("sidebarStatusDot")) {
        $("sidebarStatusDot").classList.add("online");
    }
}


// ============================================================
// MANUAL SHORT GENERATION
// ============================================================

let preparedShort = false;

["topic", "language", "duration", "visualMode"].forEach(id => {
    $(id)?.addEventListener("input", () => {
        if (!preparedShort) return;
        preparedShort = false;
        $("preparedContent").classList.add("hidden");
        $("generateText").textContent = "Prepare Script & Metadata";
    });
});

if ($("shortForm")) {
    $("shortForm").addEventListener("submit", async event => {
        event.preventDefault();

        const topic = $("topic").value.trim();

        if (!topic) {
            showToast("Please enter a video topic.", "error");
            return;
        }

        if (!preparedShort) {
            setButtonLoading($("generateButton"), true, "Preparing...");
            try {
                const prepared = await apiRequest("/api/prepare-short", {
                    method: "POST",
                    body: JSON.stringify({
                        topic,
                        language: $("language").value,
                        duration: Number($("duration").value),
                        source_context: ""
                    })
                });
                const metadata = prepared.metadata || {};
                $("preparedScript").value = prepared.script || "";
                $("preparedTitle").value = metadata.title || "";
                $("preparedDescription").value = metadata.description || "";
                $("preparedHashtags").value = (metadata.hashtags || []).join(" ");
                $("preparedTags").value = (metadata.tags || []).join(", ");
                $("preparedContent").classList.remove("hidden");
                preparedShort = true;
                $("generateText").textContent = "Create Video";
                $("preparedContent").scrollIntoView({ behavior: "smooth", block: "nearest" });
                showToast("Script and metadata are ready to review.");
            } catch (error) {
                showToast(error.message, "error");
            } finally {
                setButtonLoading($("generateButton"), false);
                $("generateText").textContent = preparedShort
                    ? "Create Video" : "Prepare Script & Metadata";
            }
            return;
        }

        $("errorCard").classList.add("hidden");
        $("resultCard").classList.add("hidden");
        $("progressCard").classList.remove("hidden");

        $("generateButton").disabled = true;
        $("generateText").textContent = "Generating...";

        let progress = 5;

        $("progressFill").style.width = `${progress}%`;
        $("progressPercent").textContent = `${progress}%`;

        const messages = $("visualMode").value === "gemini_video"
            ? [
                "Preparing your script...",
                "Generating narration...",
                "Planning motion scenes...",
                "Generating Gemini video clips... This can take a few minutes.",
                "Rendering your video..."
            ]
            : [
            "Preparing your script...",
            "Generating narration...",
            "Creating visual scenes...",
            "Generating images...",
            "Rendering your video..."
            ];

        let messageIndex = 0;

        progressInterval = setInterval(() => {
            progress = Math.min(progress + 4, 90);

            $("progressFill").style.width = `${progress}%`;
            $("progressPercent").textContent = `${progress}%`;

            if (
                progress % 20 < 5 &&
                messageIndex < messages.length - 1
            ) {
                messageIndex++;

                $("progressMessage").textContent =
                    messages[messageIndex];
            }
        }, 1800);

        try {
            const result = await apiRequest("/api/create-short", {
                method: "POST",
                body: JSON.stringify({
                    topic,
                    language: $("language").value,
                    duration: Number($("duration").value),
                    voice_preset: $("voiceGender").value,
                    visual_mode: $("visualMode").value,
                    source_context: "",
                    script_override: $("preparedScript").value.trim(),
                    metadata_override: {
                        title: $("preparedTitle").value.trim(),
                        description: $("preparedDescription").value.trim(),
                        hashtags: $("preparedHashtags").value.split(/\s+/).filter(Boolean),
                        tags: $("preparedTags").value.split(",").map(tag => tag.trim()).filter(Boolean)
                    }
                })
            });

            updateFreeVideoPrompt("resultCard", result);
            currentShort = result;

            clearInterval(progressInterval);

            $("progressFill").style.width = "100%";
            $("progressPercent").textContent = "100%";
            $("progressMessage").textContent =
                "Video created successfully.";

            setTimeout(() => {
                $("progressCard").classList.add("hidden");
                showGeneratedVideo(result);
            }, 500);

        } catch (error) {
            clearInterval(progressInterval);

            $("progressCard").classList.add("hidden");
            $("errorCard").classList.remove("hidden");
            $("errorMessage").textContent = error.message;

            showToast(error.message, "error");

        } finally {
            $("generateButton").disabled = false;
            $("generateText").textContent = preparedShort
                ? "Create Video" : "Prepare Script & Metadata";
        }
    });
}


// ============================================================
// VIRAL REFERENCE TO SHORT WORKFLOW
// ============================================================

let analyzedViralReferenceUrl = "";
let preparedViralShort = false;
let viralProgressInterval = null;

function getViralSourceContext() {
    const analysis = $("viralReferenceAnalysis").value.trim();
    const transcript = $("viralReferenceTranscript").value.trim();
    return [
        analysis && `Gemini video analysis:\n${analysis}`,
        transcript && `Reference captions:\n${transcript}`
    ].filter(Boolean).join("\n\n");
}

if ($("viralAnalyzeReferenceButton")) {
    $("viralAnalyzeReferenceButton").addEventListener("click", async () => {
        const videoUrl = $("viralReferenceVideoUrl").value.trim();
        if (!videoUrl) {
            showToast("Paste a YouTube video URL first.", "error");
            return;
        }

        preparedViralShort = false;
        $("viralPreparedContent").classList.add("hidden");
        $("viralResultCard").classList.add("hidden");
        $("viralGenerateText").textContent = "Prepare Script & Metadata";
        $("viralReferencePreview").classList.add("hidden");
        setButtonLoading($("viralAnalyzeReferenceButton"), true, "Analyzing...");

        try {
            const reference = await apiRequest("/api/video-reference", {
                method: "POST",
                body: JSON.stringify({ video_url: videoUrl })
            });
            analyzedViralReferenceUrl = videoUrl;
            $("viralReferenceTitle").textContent = reference.title || "YouTube video";
            const thumbnail = $("viralReferenceThumbnail");
            thumbnail.src = reference.thumbnail_url || "";
            thumbnail.classList.toggle("hidden", !reference.thumbnail_url);
            $("viralReferenceAuthor").textContent = reference.author
                ? `By ${reference.author}` : "Video details retrieved";
            $("viralReferenceAnalysis").value = reference.analysis || "";
            $("viralReferenceTranscript").value = reference.transcript || "";
            $("viralReferenceTranscriptStatus").textContent = reference.transcript
                ? "AI analysis from the available captions is ready. Edit either before continuing."
                : "Analysis is limited to the video details because captions were unavailable. Paste a transcript for a fuller analysis.";
            if (!$("viralTopic").value.trim() && reference.title) {
                $("viralTopic").value = reference.title;
            }
            $("viralReferencePreview").classList.remove("hidden");
            showToast(reference.transcript
                ? "Reference details and captions are ready."
                : "Reference details are ready; captions can be pasted manually.");
        } catch (error) {
            analyzedViralReferenceUrl = "";
            showToast(error.message, "error");
        } finally {
            setButtonLoading($("viralAnalyzeReferenceButton"), false);
        }
    });
}

$("viralReferenceVideoUrl")?.addEventListener("input", () => {
    if ($("viralReferenceVideoUrl").value.trim() === analyzedViralReferenceUrl) return;
    analyzedViralReferenceUrl = "";
    preparedViralShort = false;
    $("viralPreparedContent").classList.add("hidden");
    $("viralGenerateText").textContent = "Prepare Script & Metadata";
});

["viralTopic", "viralLanguage", "viralDuration", "viralVisualMode", "viralVoiceGender", "viralReferenceAnalysis", "viralReferenceTranscript"].forEach(id => {
    $(id)?.addEventListener("input", () => {
        if (!preparedViralShort) return;
        preparedViralShort = false;
        $("viralPreparedContent").classList.add("hidden");
        $("viralGenerateText").textContent = "Prepare Script & Metadata";
    });
});

if ($("viralShortForm")) {
    $("viralShortForm").addEventListener("submit", async event => {
        event.preventDefault();

        const topic = $("viralTopic").value.trim();
        const videoUrl = $("viralReferenceVideoUrl").value.trim();
        if (!videoUrl || videoUrl !== analyzedViralReferenceUrl) {
            showToast("Analyze the reference video before creating your Short.", "error");
            return;
        }
        if (!topic) {
            showToast("Add a topic for your new Short.", "error");
            return;
        }

        const generateButton = $("viralGenerateButton");
        if (!preparedViralShort) {
            setButtonLoading(generateButton, true, "Preparing...");
            try {
                const prepared = await apiRequest("/api/prepare-short", {
                    method: "POST",
                    body: JSON.stringify({
                        topic,
                        language: $("viralLanguage").value,
                        duration: Number($("viralDuration").value),
                        source_context: getViralSourceContext()
                    })
                });
                const metadata = prepared.metadata || {};
                $("viralPreparedScript").value = prepared.script || "";
                $("viralPreparedTitle").value = metadata.title || "";
                $("viralPreparedDescription").value = metadata.description || "";
                $("viralPreparedHashtags").value = (metadata.hashtags || []).join(" ");
                $("viralPreparedTags").value = (metadata.tags || []).join(", ");
                $("viralPreparedContent").classList.remove("hidden");
                preparedViralShort = true;
                $("viralGenerateText").textContent = "Create Video";
                $("viralPreparedContent").scrollIntoView({ behavior: "smooth", block: "nearest" });
                showToast("Review your original Short before creating it.");
            } catch (error) {
                showToast(error.message, "error");
            } finally {
                setButtonLoading(generateButton, false);
                $("viralGenerateText").textContent = preparedViralShort
                    ? "Create Video" : "Prepare Script & Metadata";
            }
            return;
        }

        $("viralErrorCard").classList.add("hidden");
        $("viralResultCard").classList.add("hidden");
        $("viralProgressCard").classList.remove("hidden");
        generateButton.disabled = true;
        $("viralGenerateText").textContent = "Generating...";

        let progress = 5;
        const messages = $("viralVisualMode").value === "gemini_video"
            ? ["Preparing your script...", "Generating narration...", "Planning motion scenes...", "Generating Gemini video clips... This can take a few minutes.", "Rendering your video..."]
            : ["Preparing your script...", "Generating narration...", "Creating visual scenes...", "Generating images...", "Rendering your video..."];
        let messageIndex = 0;
        $("viralProgressFill").style.width = `${progress}%`;
        $("viralProgressPercent").textContent = `${progress}%`;
        viralProgressInterval = setInterval(() => {
            progress = Math.min(progress + 4, 90);
            $("viralProgressFill").style.width = `${progress}%`;
            $("viralProgressPercent").textContent = `${progress}%`;
            if (progress % 20 < 5 && messageIndex < messages.length - 1) {
                $("viralProgressMessage").textContent = messages[++messageIndex];
            }
        }, 1800);

        try {
            const result = await apiRequest("/api/create-short", {
                method: "POST",
                body: JSON.stringify({
                    topic,
                    language: $("viralLanguage").value,
                    duration: Number($("viralDuration").value),
                    voice_preset: $("viralVoiceGender").value,
                    visual_mode: $("viralVisualMode").value,
                    source_context: getViralSourceContext(),
                    script_override: $("viralPreparedScript").value.trim(),
                    metadata_override: {
                        title: $("viralPreparedTitle").value.trim(),
                        description: $("viralPreparedDescription").value.trim(),
                        hashtags: $("viralPreparedHashtags").value.split(/\s+/).filter(Boolean),
                        tags: $("viralPreparedTags").value.split(",").map(tag => tag.trim()).filter(Boolean)
                    }
                })
            });

            updateFreeVideoPrompt("viralResultCard", result);
            clearInterval(viralProgressInterval);
            $("viralProgressFill").style.width = "100%";
            $("viralProgressPercent").textContent = "100%";
            $("viralProgressMessage").textContent = "Video created successfully.";
            setVideoPreview(result, "viralVideoPreview", "viralDownloadVideo");
            $("viralScriptPreview").textContent = result.script || $("viralPreparedScript").value;
            setTimeout(() => {
                $("viralProgressCard").classList.add("hidden");
                $("viralResultCard").classList.remove("hidden");
                $("viralResultCard").scrollIntoView({ behavior: "smooth", block: "start" });
            }, 500);
        } catch (error) {
            clearInterval(viralProgressInterval);
            $("viralProgressCard").classList.add("hidden");
            $("viralErrorCard").classList.remove("hidden");
            $("viralErrorMessage").textContent = error.message;
            showToast(error.message, "error");
        } finally {
            generateButton.disabled = false;
            $("viralGenerateText").textContent = preparedViralShort ? "Create Video" : "Prepare Script & Metadata";
        }
    });
}


// ============================================================
// GENERATED VIDEO PREVIEW AND METADATA
// ============================================================

function clearVideoPreview(previewId, downloadId) {
    const player = $(previewId);
    if (player.src.startsWith("blob:")) URL.revokeObjectURL(player.src);
    player.removeAttribute("src");
    player.load();
    $(downloadId).removeAttribute("href");
}

function setVideoPreview(result, previewId, downloadId) {
    clearVideoPreview(previewId, downloadId);
    const url = result.video ? URL.createObjectURL(result.video) : apiUrl(result.video_url);
    $(previewId).src = url;
    $(downloadId).href = result.video ? url : apiUrl(`/api/download/${encodeURIComponent(result.job_id)}`);
    $(downloadId).download = `gynee-${result.job_id}.mp4`;
}

function showGeneratedVideo(result) {
    if (result !== currentShort) return;
    $("resultCard").classList.remove("hidden");
    setVideoPreview(result, "videoPreview", "downloadVideo");

    $("scriptPreview").textContent =
        result.script || "No script preview available.";

    const metadata =
        result.youtube_metadata ||
        result.metadata ||
        result;

    const generatedTitle =
        metadata.title ||
        result.youtube_title ||
        "";

    const generatedDescription =
        metadata.description ||
        result.youtube_description ||
        "";

    const generatedTags =
        metadata.tags ||
        result.tags ||
        [];

    const generatedHashtags =
        metadata.hashtags ||
        result.hashtags ||
        [];

    $("youtubeTitle").value = generatedTitle;
    $("youtubeDescription").value = generatedDescription;

    const tagList = Array.isArray(generatedTags)
        ? generatedTags
        : String(generatedTags).split(",");

    $("youtubeTags").value = tagList
        .map(tag => String(tag).trim())
        .filter(Boolean)
        .join(", ");

    const hashtagList = Array.isArray(generatedHashtags)
        ? generatedHashtags
        : String(generatedHashtags).split(/\s+/);

    const cleanHashtags = hashtagList
        .map(tag => String(tag).trim())
        .filter(Boolean);

    if (cleanHashtags.length) {
        const description = $("youtubeDescription").value.trim();

        const missingHashtags = cleanHashtags.filter(
            tag => !description.includes(tag)
        );

        if (missingHashtags.length) {
            $("youtubeDescription").value = [
                description,
                missingHashtags.join(" ")
            ].filter(Boolean).join("\n\n");
        }
    }

    $("publishResult").classList.add("hidden");
    $("publishResult").textContent = "";
    $("publishCard").classList.add("hidden");

    if (!generatedTitle || !generatedDescription) {
        console.warn(
            "AI YouTube metadata missing from create-short response:",
            result
        );

        showToast(
            "Video created, but AI title/description were not returned. Check backend metadata generation.",
            "error"
        );

    } else {
        showToast("Video and AI-generated YouTube metadata are ready.");
    }

    $("resultCard").scrollIntoView({
        behavior: "smooth",
        block: "start"
    });
}


// ============================================================
// APPROVE AND PUBLISH
// ============================================================

if ($("approveButton")) {
    $("approveButton").addEventListener("click", async () => {
        await loadYouTubeStatus();

        if (!currentChannel) {
            showToast("Connect YouTube before publishing.", "error");

            navigateTo("channels");
            return;
        }

        $("publishCard").classList.remove("hidden");

        $("publishChannelName").textContent =
            currentChannel.title || "YouTube Channel";

        $("publishChannelHandle").textContent =
            currentChannel.handle || "Connected channel";

        $("publishCard").scrollIntoView({
            behavior: "smooth",
            block: "start"
        });
    });
}


if ($("publishYoutubeButton")) {
    $("publishYoutubeButton").addEventListener(
        "click",
        publishToYouTube
    );
}


async function publishToYouTube() {
    if (!currentShort?.video && !currentShort?.video_url) {
        showToast("Generate a video first.", "error");
        return;
    }

    const title = $("youtubeTitle").value.trim();

    if (!title) {
        showToast("Please enter a video title.", "error");
        return;
    }

    const button = $("publishYoutubeButton");

    setButtonLoading(button, true, "Publishing...");

    try {
        const metadata = {
            title,
            description: $("youtubeDescription").value,
            privacy_status: $("youtubePrivacy").value,
            tags: $("youtubeTags").value.split(",").map(tag => tag.trim()).filter(Boolean)
        };
        let body;
        if (currentShort.video) {
            body = new FormData();
            body.append("video", currentShort.video, "short.mp4");
            body.append("title", metadata.title);
            body.append("description", metadata.description);
            body.append("privacy_status", metadata.privacy_status);
            metadata.tags.forEach(tag => body.append("tags", tag));
        } else {
            // Allow Studio to work with the previous API during rollout.
            body = JSON.stringify({ ...metadata, video_url: currentShort.video_url });
        }
        const result = await apiRequest("/api/youtube/upload", { method: "POST", body });

        $("publishResult").classList.remove("hidden");

        $("publishResult").innerHTML = `
            <strong>✓ Published successfully!</strong>
            <a href="${escapeHtml(result.youtube_url || "#")}" target="_blank" rel="noopener">
                Open on YouTube →
            </a>
        `;

        showToast("Video published to YouTube.");

    } catch (error) {
        showToast(error.message, "error");

    } finally {
        setButtonLoading(button, false);
    }
}


// ============================================================
// SCHEDULER FREQUENCY
// ============================================================

if ($("scheduleFrequency")) {
    $("scheduleFrequency").addEventListener("change", () => {
        $("weeklyDayGroup").classList.toggle(
            "hidden",
            $("scheduleFrequency").value !== "weekly"
        );
    });
}

if ($("scheduleDate")) {
    $("scheduleDate").value = getLocalDateString();
}


// ============================================================
// CREATE AUTOMATION
// ============================================================

if ($("automationForm")) {
    $("automationForm").addEventListener("submit", async event => {
        event.preventDefault();

        const channelId = $("automationChannel").value;

        if (!channelId) {
            showToast(
                "Please connect and select a YouTube channel.",
                "error"
            );

            navigateTo("channels");
            return;
        }

        const name = $("automationName").value.trim();
        const topic = $("automationTopic").value.trim();
        const frequency = $("scheduleFrequency").value;
        const date = $("scheduleDate").value;
        const time = $("scheduleTime").value;

        if (!name || !topic || !date || !time) {
            showToast("Please complete all required fields.", "error");
            return;
        }

        const localDateTime = `${date}T${time}:00`;

        if (new Date(localDateTime).getTime() <= Date.now()) {
            showToast("Choose a future date and time.", "error");
            return;
        }

        const selectedVoice = $("automationVoice").value;

        const payload = {
            name,
            topic,
            language: $("automationLanguage").value,
            duration: Number($("automationDuration").value),

            voice_preset: selectedVoice,
            voice_gender: getVoiceGender("automationVoice"),

            schedule_type: frequency,
            scheduled_at: new Date(localDateTime).toISOString(),
            schedule_timezone:
                Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
            publish_time: time,
            start_date: date,

            weekly_day: frequency === "weekly"
                ? Number($("weeklyDay").value)
                : null,

            youtube_channel_id: channelId,
            privacy_status: "public"
        };

        const button = $("createAutomationButton");

        setButtonLoading(button, true, "Creating automation...");

        try {
            await apiRequest("/api/scheduler/automations", {
                method: "POST",
                body: JSON.stringify(payload)
            });

            showToast("Automation created successfully.");

            $("automationForm").reset();

            $("scheduleDate").value = getLocalDateString();
            $("scheduleTime").value = "20:00";

            // Restore the default voice preset.
            if ($("automationVoice")) {
                $("automationVoice").value = "female_soft";
            }

            await loadAutomations();

        } catch (error) {
            showToast(
                `Could not create automation: ${error.message}`,
                "error"
            );

        } finally {
            setButtonLoading(button, false);
        }
    });
}


// ============================================================
// LOAD AUTOMATIONS
// ============================================================

async function loadAutomations() {
    const container = $("automationList");

    try {
        const data = await apiRequest("/api/scheduler/automations");

        automations = data.automations || [];

        renderAutomations();

        updateDashboardStats();

    } catch (error) {
        console.warn(
            "Automation API not available:",
            error.message
        );

        if (container) {
            container.innerHTML = `
                <div class="panel empty-state">
                    <div class="empty-icon">◷</div>
                    <strong>Automation service not connected</strong>
                    <span>The recurring automation API needs to be enabled in the backend.</span>
                </div>
            `;
        }
    }
}


function renderAutomations() {
    const container = $("automationList");

    if (!container) return;

    if (!automations.length) {
        container.innerHTML = `
            <div class="panel empty-state">
                <div class="empty-icon">◷</div>
                <strong>No automations created</strong>
                <span>Your scheduled automations will appear here.</span>
            </div>
        `;

        return;
    }

    container.innerHTML = automations.map(job => {
        const status = String(job.status || "ACTIVE").toUpperCase();
        const paused = status === "PAUSED";

        const frequency =
            job.frequency || job.schedule_type || "daily";

        const channel =
            job.youtube_channel_name ||
            job.channel_name ||
            "YouTube channel";

        const voiceGender = getVoiceLabel(
            job.voice_preset || job.voice_gender
        );

        return `
            <article class="automation-card panel">

                <div class="automation-card-main">

                    <div class="automation-card-icon">✦</div>

                    <div class="automation-card-details">

                        <div class="automation-title-row">
                            <h3>${escapeHtml(job.name || job.topic || "YouTube Automation")}</h3>

                            <span class="automation-status ${status.toLowerCase()}">
                                ${escapeHtml(status)}
                            </span>
                        </div>

                        <p>${escapeHtml(job.topic || "")}</p>

                        <div class="automation-metadata">
                            <span>◷ ${escapeHtml(frequency)}</span>
                            <span>▶ ${escapeHtml(channel)}</span>
                            <span>🎙 ${voiceGender} voice</span>
                            <span>🌐 Public</span>
                        </div>

                        <div class="automation-next">
                            Next run:
                            <strong>${escapeHtml(formatDate(job.next_run || job.scheduled_at))}</strong>
                        </div>

                        ${job.error ? `
                            <div class="automation-error-message">${escapeHtml(job.error)}</div>
                        ` : ""}

                        ${job.last_video_url ? `
                            <a class="video-open-link" href="${escapeHtml(apiUrl(job.last_video_url))}" target="_blank" rel="noopener">
                                View last published video →
                            </a>
                        ` : ""}

                    </div>

                </div>

                <div class="automation-actions">

                    ${job.error ? `
                    <button
                        class="secondary-button retry-automation"
                        data-id="${escapeHtml(job.id)}"
                    >
                        Retry now
                    </button>
                    ` : ""}

                    ${["SCHEDULED", "PAUSED"].includes(status) ? `
                    <button
                        class="secondary-button pause-automation"
                        data-id="${escapeHtml(job.id)}"
                        data-action="${paused ? "resume" : "pause"}"
                    >
                        ${paused ? "Resume" : "Pause"}
                    </button>
                    ` : ""}

                    <button
                        class="delete-button delete-automation"
                        data-id="${escapeHtml(job.id)}"
                    >
                        Delete
                    </button>

                </div>

            </article>
        `;
    }).join("");

    document.querySelectorAll(".pause-automation").forEach(button => {
        button.addEventListener("click", () => {
            updateAutomationStatus(
                button.dataset.id,
                button.dataset.action
            );
        });
    });

    document.querySelectorAll(".delete-automation").forEach(button => {
        button.addEventListener("click", () => {
            deleteAutomation(button.dataset.id);
        });
    });

    document.querySelectorAll(".retry-automation").forEach(button => {
        button.addEventListener("click", () => {
            retryAutomation(button.dataset.id);
        });
    });
}


// ============================================================
// PAUSE / RESUME AUTOMATION
// ============================================================

async function updateAutomationStatus(id, action) {
    try {
        await apiRequest(
            `/api/scheduler/automations/${encodeURIComponent(id)}/${action}`,
            {
                method: "POST"
            }
        );

        showToast(
            action === "pause"
                ? "Automation paused."
                : "Automation resumed."
        );

        await loadAutomations();

    } catch (error) {
        showToast(error.message, "error");
    }
}


async function retryAutomation(id) {
    try {
        await apiRequest(
            `/api/scheduler/automations/${encodeURIComponent(id)}/retry`,
            { method: "POST" }
        );

        showToast("Retry queued; the scheduler will start shortly.");
        await loadAutomations();
    } catch (error) {
        showToast(error.message, "error");
    }
}


// ============================================================
// DELETE AUTOMATION
// ============================================================

async function deleteAutomation(id) {
    if (!confirm("Are you sure you want to delete this automation?")) {
        return;
    }

    try {
        await apiRequest(
            `/api/scheduler/automations/${encodeURIComponent(id)}`,
            {
                method: "DELETE"
            }
        );

        showToast("Automation deleted.");

        await loadAutomations();

    } catch (error) {
        showToast(error.message, "error");
    }
}


if ($("refreshAutomations")) {
    $("refreshAutomations").addEventListener(
        "click",
        loadAutomations
    );
}


// ============================================================
// DASHBOARD
// ============================================================

async function loadDashboard() {
    await Promise.all([
        loadAutomations(),
        loadChannels()
    ]);

    renderDashboardRecent();
}


function updateDashboardStats() {
    const active = automations.filter(job =>
        String(job.status || "").toUpperCase() === "ACTIVE"
    ).length;

    const published = automations.reduce(
        (total, job) => total + Number(job.published_count || 0),
        0
    );

    const upcoming = automations.filter(job =>
        ["ACTIVE", "SCHEDULED"].includes(
            String(job.status || "").toUpperCase()
        )
    ).length;

    if ($("statActive")) {
        $("statActive").textContent = active;
    }

    if ($("statPublished")) {
        $("statPublished").textContent = published;
    }

    if ($("statUpcoming")) {
        $("statUpcoming").textContent = upcoming;
    }

    if ($("statChannels")) {
        $("statChannels").textContent = channels.length;
    }
}


function renderDashboardRecent() {
    const container = $("dashboardRecentJobs");

    if (!container) return;

    if (!automations.length) {
        container.innerHTML = `
            <div class="empty-icon">◷</div>
            <strong>No automations yet</strong>
            <span>Create your first automation to get started.</span>
        `;

        return;
    }

    container.innerHTML = automations.slice(0, 4).map(job => `
        <div class="recent-row">
            <div class="recent-icon">✦</div>

            <div class="recent-details">
                <strong>${escapeHtml(job.name || job.topic)}</strong>

                <span>
                    ${escapeHtml(job.frequency || job.schedule_type || "daily")}
                    · ${escapeHtml(formatDate(job.next_run || job.scheduled_at))}
                    · ${getVoiceLabel(job.voice_preset || job.voice_gender)} voice
                </span>
            </div>

            <span class="automation-status ${String(job.status || "").toLowerCase()}">
                ${escapeHtml(job.status || "ACTIVE")}
            </span>
        </div>
    `).join("");
}


// ============================================================
// REFRESH CHANNELS
// ============================================================

if ($("refreshChannelsButton")) {
    $("refreshChannelsButton").addEventListener("click", async () => {
        await loadChannels();

        showToast("Channel list refreshed.");
    });
}


// ============================================================
// INITIALIZATION
// ============================================================

document.querySelectorAll("[data-plan]").forEach(button => {
    button.addEventListener("click", async () => {
        if (!window.gyneeAuth?.currentUser) {
            showToast("Sign in with Google before choosing a plan.", "error");
            return;
        }

        setButtonLoading(button, true, "Preparing secure checkout...");
        try {
            const paymentPages = {
                professional: "https://rzp.io/rzp/ZPyAGpSe"
            };
            await apiRequest("/api/payments/razorpay/intent", {
                method: "POST",
                body: JSON.stringify({ plan_id: button.dataset.plan }),
                forceAuthRefresh: true
            });
            const paymentPage = paymentPages[button.dataset.plan];
            if (paymentPage) {
                const checkoutUrl = new URL(paymentPage);
                const accountEmail = window.gyneeAuth?.currentUser?.email;
                if (accountEmail) checkoutUrl.searchParams.set("email", accountEmail);
                window.location.assign(checkoutUrl.toString());
                return;
            }
            const checkout = await apiRequest("/api/payments/razorpay/create-link", {
                method: "POST",
                body: JSON.stringify({ plan_id: button.dataset.plan }),
                forceAuthRefresh: true
            });
            if (!checkout.payment_url) throw new Error("Razorpay did not return a checkout link.");
            window.location.assign(checkout.payment_url);
        } catch (error) {
            showToast(error.message || "Could not start Razorpay checkout.", "error");
            setButtonLoading(button, false);
        }
    });
});

window.addEventListener("gynee-auth-state-changed", event => {
    loadYouTubeStatus();
    if (event.detail?.signedIn) {
        loadChannels();
    } else {
        currentShort = null;
        clearVideoPreview("videoPreview", "downloadVideo");
        clearVideoPreview("viralVideoPreview", "viralDownloadVideo");
        $("resultCard").classList.add("hidden");
        $("viralResultCard").classList.add("hidden");
        channels = [];
        currentChannel = null;
        renderChannels([]);
        populateChannelDropdown();
    }
});

async function initializeApp() {
    handleOAuthResult();

    await loadYouTubeStatus();
    await loadChannels();

    await loadDashboard();
}

initializeApp();
