const headers = { "Cache-Control": "no-store" };

function unavailable() {
  return new Response("Свежий фид недоступен", { status: 503, headers });
}

export async function serveFeed(request, env, now = Date.now()) {
  if (new URL(request.url).pathname !== "/one-ring.yml") {
    return new Response("Not found", { status: 404, headers });
  }
  if (!["GET", "HEAD"].includes(request.method)) {
    return new Response(null, { status: 405, headers: { ...headers, Allow: "GET, HEAD" } });
  }
  try {
    const state = await env.FEED.get("current", "json");
    if (!state || typeof state.xml !== "string" || !state.xml
        || !/^[a-f0-9]{64}$/.test(state.sha256)) return unavailable();
    const checked = Date.parse(state.checkedAt);
    const priceEnd = state.priceValidUntil === null ? Infinity : Date.parse(state.priceValidUntil);
    // The publisher validates each replacement. A late run leaves the last verified payload in KV.
    if (!Number.isFinite(checked) || checked > now
        || Number.isNaN(priceEnd) || now >= priceEnd) return unavailable();
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(state.xml));
    const actual = Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, "0")).join("");
    if (actual !== state.sha256) return unavailable();
    return new Response(request.method === "HEAD" ? null : state.xml, {
      headers: { ...headers, "Content-Type": "application/xml; charset=utf-8" },
    });
  } catch {
    return unavailable();
  }
}

export default { fetch: (request, env) => serveFeed(request, env) };
