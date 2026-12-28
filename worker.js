import { LIVE_PLAYLIST_BASELINE, SPORTS_PLAYLIST_BASELINE } from "./worker-playlist-baseline.js";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Range",
  "Access-Control-Max-Age": "86400",
  "Access-Control-Expose-Headers": "X-VELA-Worker-Version, X-VELA-Distribution-Revision, X-VELA-Source, X-VELA-Upstream-Revision, X-VELA-Content-SHA256, X-VELA-Proxy, X-VELA-Stale, X-Upstream-Raw-Status, X-Upstream-Raw-Ms, X-Upstream-Raw-Error, X-Upstream-Jsdelivr-Status, X-Upstream-Jsdelivr-Ms, X-Upstream-Jsdelivr-Error",
};
const DEFAULT_PLAYLIST_REVISION = "351a8a169970daf4072ac2adf699737a01d49669";
const SOURCES = {
  "/live.m3u": "JIEGEX-IPTV.m3u",
  "/JIEGEX-IPTV.m3u": "JIEGEX-IPTV.m3u",
  "/sports.m3u": "VELA-SPORTS.m3u",
  "/VELA-SPORTS.m3u": "VELA-SPORTS.m3u",
};
function isValidM3u(body) {
  const text = body.trimStart();
  return text.startsWith("#EXTM3U") && /^#EXTINF:/m.test(text) && /^(?:https?|rtmp|rtsp|udp):\/\//im.test(text);
}
function isCommitSha(value) { return typeof value === "string" && /^[a-f0-9]{40}$/i.test(value); }
function workerVersion(env) { return env?.CF_VERSION_METADATA?.id || "unavailable"; }
function distributionRevision(env) { return env?.VELA_DISTRIBUTION_REVISION || "unversioned"; }
async function resolvePlaylistRevision() {
  return DEFAULT_PLAYLIST_REVISION;
}
function playlistCandidates(file, revision) {
  if (!isCommitSha(revision) || !Object.values(SOURCES).includes(file)) throw new Error("Unapproved playlist source");
  return [
    { url: `https://raw.githubusercontent.com/jiegex/jieiptv/${revision}/${file}`, source: "github-raw" },
    { url: `https://cdn.jsdelivr.net/gh/jiegex/jieiptv@${revision}/${file}`, source: "jsdelivr" },
  ];
}
class SourceHttp {
  constructor({ fetchImpl = fetch, cache = null, timeoutMs = 8000 } = {}) { this.fetchImpl = fetchImpl; this.cache = cache; this.timeoutMs = timeoutMs; }
  async fetchPlaylist(file) {
    const revision = await resolvePlaylistRevision(this.fetchImpl, this.cache, this.timeoutMs);
    const failures = [];
    for (const candidate of playlistCandidates(file, revision)) {
      const startedAt = Date.now();
      const diagnostic = { source: candidate.source, status: "no-response", elapsedMs: 0, errorType: "none" };
      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), this.timeoutMs);
        let response;
        let body;
        try {
          // Cloudflare Workers controls User-Agent; explicitly setting it can throw
          // TypeError before any request reaches the network.
          const request = new Request(candidate.url, {
            method: "GET",
            headers: { "Accept": "audio/x-mpegurl, application/vnd.apple.mpegurl, text/plain, */*" },
            signal: controller.signal,
          });
          response = await this.fetchImpl(request);
          diagnostic.status = String(response.status);
          if (response.ok) body = await response.text();
        } finally {
          clearTimeout(timeoutId);
        }
        if (!response.ok) { diagnostic.errorType = "http-status"; diagnostic.elapsedMs = Date.now() - startedAt; failures.push(diagnostic); continue; }
        diagnostic.elapsedMs = Date.now() - startedAt;
        if (!isValidM3u(body)) { diagnostic.errorType = "invalid-playlist-header"; failures.push(diagnostic); continue; }
        return { body, source: candidate.source, revision };
      } catch (error) {
        diagnostic.elapsedMs = Date.now() - startedAt;
        diagnostic.errorType = error instanceof Error ? error.name : "request-failed";
        failures.push(diagnostic);
      }
    }
    const error = new Error("Pinned playlist mirrors unavailable");
    error.diagnostics = failures;
    throw error;
  }
}
async function sha256Hex(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}
function playlistHeaders(env, extra = {}) {
  return new Headers({
    ...CORS,
    "Content-Type": "audio/x-mpegurl; charset=utf-8",
    "Cache-Control": "public, max-age=300, s-maxage=300, stale-if-error=604800",
    "X-Content-Type-Options": "nosniff",
    "X-VELA-Worker-Version": workerVersion(env),
    "X-VELA-Distribution-Revision": distributionRevision(env),
    ...extra,
  });
}
function responseWithVersion(body, status, env, extra = {}) {
  return new Response(body, { status, headers: new Headers({
    ...CORS,
    "X-VELA-Worker-Version": workerVersion(env),
    "X-VELA-Distribution-Revision": distributionRevision(env),
    ...extra,
  }) });
}
export default {
  async fetch(request, env = {}) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return responseWithVersion(null, 204, env);
    if (!["GET", "HEAD"].includes(request.method)) return responseWithVersion("Method Not Allowed", 405, env, { "Content-Type": "text/plain; charset=utf-8" });
    const file = SOURCES[url.pathname];
    if (!file) return responseWithVersion("Not Found", 404, env, { "Content-Type": "text/plain; charset=utf-8" });
    let cache = null;
    let cached = null;
    const cacheKey = new Request(new URL(url.pathname, url.origin).toString(), { method: "GET" });
    try {
      cache = caches.default;
      cached = await cache.match(cacheKey);
    } catch {
      // Edge cache is best-effort; an unavailable cache must not block upstream delivery.
    }
    try {
      const resolved = await new SourceHttp({ fetchImpl: fetch, cache, timeoutMs: 8000 }).fetchPlaylist(file);
      const contentHash = await sha256Hex(resolved.body);
      const headers = playlistHeaders(env, {
        "X-VELA-Source": resolved.source,
        "X-VELA-Upstream-Revision": resolved.revision,
        "X-VELA-Content-SHA256": contentHash,
        "X-VELA-Proxy": "cloudflare-worker",
      });
      const fresh = new Response(resolved.body, { status: 200, headers });
      try {
        await cache?.put(cacheKey, fresh.clone());
      } catch {
        // A cache write failure must not turn a valid upstream response into an error.
      }
      return request.method === "HEAD" ? new Response(null, { status: 200, headers }) : fresh;
    } catch (error) {
      const diagnostics = Array.isArray(error?.diagnostics) ? error.diagnostics : [];
      const raw = diagnostics.find((item) => item.source === "github-raw");
      const jsdelivr = diagnostics.find((item) => item.source === "jsdelivr");
      const diagnosticHeaders = {};
      if (raw) {
        diagnosticHeaders["X-Upstream-Raw-Status"] = raw.status;
        diagnosticHeaders["X-Upstream-Raw-Ms"] = String(raw.elapsedMs);
        diagnosticHeaders["X-Upstream-Raw-Error"] = raw.errorType;
      }
      if (jsdelivr) {
        diagnosticHeaders["X-Upstream-Jsdelivr-Status"] = jsdelivr.status;
        diagnosticHeaders["X-Upstream-Jsdelivr-Ms"] = String(jsdelivr.elapsedMs);
        diagnosticHeaders["X-Upstream-Jsdelivr-Error"] = jsdelivr.errorType;
      }
      console.error("[velatv-playlist] pinned upstream fetch failed", JSON.stringify(diagnostics));
      if (cached) {
        const headers = new Headers(cached.headers);
        for (const [key, value] of Object.entries(CORS)) headers.set(key, value);
        for (const [key, value] of Object.entries(diagnosticHeaders)) headers.set(key, value);
        headers.set("X-VELA-Worker-Version", workerVersion(env));
        headers.set("X-VELA-Distribution-Revision", distributionRevision(env));
        headers.set("X-VELA-Source", "edge-stale-fallback");
        headers.set("X-VELA-Proxy", "cloudflare-worker");
        headers.set("X-VELA-Stale", "1");
        return request.method === "HEAD" ? new Response(null, { status: cached.status, headers }) : new Response(cached.body, { status: cached.status, headers });
      }
      const baseline = file === "JIEGEX-IPTV.m3u" ? LIVE_PLAYLIST_BASELINE : SPORTS_PLAYLIST_BASELINE;
      if (!isValidM3u(baseline)) throw new Error("Embedded playlist baseline failed validation");
      const contentHash = await sha256Hex(baseline);
      const headers = playlistHeaders(env, {
        ...diagnosticHeaders,
        "Cache-Control": "public, max-age=60, s-maxage=300",
        "X-VELA-Source": "embedded-baseline",
        "X-VELA-Upstream-Revision": DEFAULT_PLAYLIST_REVISION,
        "X-VELA-Content-SHA256": contentHash,
        "X-VELA-Proxy": "cloudflare-worker",
        "X-VELA-Stale": "1",
      });
      const fallback = new Response(baseline, { status: 200, headers });
      try { await cache?.put(cacheKey, fallback.clone()); } catch {}
      return request.method === "HEAD" ? new Response(null, { status: 200, headers }) : fallback;
    }
  },
};
