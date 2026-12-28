const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Range",
  "Access-Control-Max-Age": "86400",
  "Access-Control-Expose-Headers": "X-VELA-Worker-Version, X-VELA-Distribution-Revision, X-VELA-Source, X-VELA-Upstream-Revision, X-VELA-Content-SHA256, X-VELA-Proxy, X-VELA-Stale",
};
const DEFAULT_PLAYLIST_REVISION = "d26bccf8d9227aeccc2e07902c0dc413c85b877d";
const REVISION_API = "https://api.github.com/repos/jiegex/jieiptv/commits/main";
const REVISION_CACHE_KEY = new Request("https://velatv.jiegex.workers.dev/__vela-source-revision", { method: "GET" });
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
async function resolvePlaylistRevision(fetchImpl, cache, timeoutMs) {
  if (cache) {
    try {
      const cached = await cache.match(REVISION_CACHE_KEY);
      if (cached) { const value = await cached.json(); if (isCommitSha(value?.sha)) return value.sha; }
    } catch {}
  }
  try {
    const response = await fetchImpl(REVISION_API, {
      method: "GET",
      headers: { "Accept": "application/vnd.github+json", "User-Agent": "JIEGEX-VELA-Playlist-Edge/1.0" },
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!response.ok) throw new Error("GitHub revision lookup failed");
    const payload = await response.json();
    if (!isCommitSha(payload?.sha)) throw new Error("GitHub returned an invalid revision");
    if (cache) {
      try { await cache.put(REVISION_CACHE_KEY, Response.json({ sha: payload.sha }, { headers: { "Cache-Control": "public, max-age=60" } })); } catch {}
    }
    return payload.sha;
  } catch { return DEFAULT_PLAYLIST_REVISION; }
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
      try {
        const response = await this.fetchImpl(candidate.url, {
          method: "GET",
          headers: { "User-Agent": "JIEGEX-VELA-Playlist-Edge/1.0", "Accept": "audio/x-mpegurl, application/vnd.apple.mpegurl, text/plain, */*" },
          signal: AbortSignal.timeout(this.timeoutMs),
        });
        if (!response.ok) { failures.push(candidate.source + ":HTTP " + response.status); continue; }
        const body = await response.text();
        if (!isValidM3u(body)) { failures.push(candidate.source + ":invalid-playlist"); continue; }
        return { body, source: candidate.source, revision };
      } catch (error) { failures.push(candidate.source + ":" + (error instanceof Error ? error.name : "request-failed")); }
    }
    throw new Error("Pinned playlist mirrors unavailable (" + failures.join(",") + ")");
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
    } catch {
      // The pinned Raw and jsDelivr mirrors failed; the last known-good edge copy is the final proxy fallback.
    }
    if (cached) {
      const headers = new Headers(cached.headers);
      for (const [key, value] of Object.entries(CORS)) headers.set(key, value);
      headers.set("X-VELA-Worker-Version", workerVersion(env));
      headers.set("X-VELA-Distribution-Revision", distributionRevision(env));
      headers.set("X-VELA-Source", "edge-stale-fallback");
      headers.set("X-VELA-Proxy", "cloudflare-worker");
      headers.set("X-VELA-Stale", "1");
      return request.method === "HEAD" ? new Response(null, { status: cached.status, headers }) : new Response(cached.body, { status: cached.status, headers });
    }
    return new Response("Playlist upstreams unavailable and no cached valid version exists", {
      status: 502,
      headers: playlistHeaders(env, { "Cache-Control": "no-store", "Content-Type": "text/plain; charset=utf-8" }),
    });
  },
};
