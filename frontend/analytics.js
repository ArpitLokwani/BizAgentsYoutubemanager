(() => {
  const storageKey = "gyneeVisitorId";
  let visitorId = localStorage.getItem(storageKey);
  if (!visitorId) {
    visitorId = crypto.randomUUID();
    localStorage.setItem(storageKey, visitorId);
  }

  const payload = JSON.stringify({
    visitor_id: visitorId,
    page: `${location.pathname}${location.hash}`.slice(0, 200)
  });
  const apiBase = ["localhost", "127.0.0.1"].includes(location.hostname)
    ? location.origin
    : "https://bizagentsyoutubemanager-production.up.railway.app";
  const endpoint = `${apiBase}/api/analytics/visit`;
  if (navigator.sendBeacon) {
    navigator.sendBeacon(endpoint, new Blob([payload], { type: "application/json" }));
  } else {
    fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      keepalive: true
    }).catch(() => {});
  }
})();
