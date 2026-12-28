import assert from "node:assert/strict";
import { test } from "node:test";

const worker = (await import("../worker.js")).default;
const revision = "351a8a169970daf4072ac2adf699737a01d49669";
const liveUrl = "https://velatv.jiegex.workers.dev/live.m3u";
const primaryUrl = `https://raw.githubusercontent.com/jiegex/jieiptv/${revision}/JIEGEX-IPTV.m3u`;
const mirrorUrl = `https://cdn.jsdelivr.net/gh/jiegex/jieiptv@${revision}/JIEGEX-IPTV.m3u`;
const validPlaylist = "#EXTM3U\n#EXTINF:-1,Test\nhttps://stream.example/live.m3u8\n";
const env = { CF_VERSION_METADATA: { id: "test-worker-version" }, VELA_DISTRIBUTION_REVISION: "vela-2026-12-28-p2" };

function installGlobals(t, { fetchImpl, cache }) {
  const fetchDescriptor = Object.getOwnPropertyDescriptor(globalThis, "fetch");
  const cachesDescriptor = Object.getOwnPropertyDescriptor(globalThis, "caches");
  Object.defineProperty(globalThis, "fetch", { value: fetchImpl, configurable: true, writable: true });
  Object.defineProperty(globalThis, "caches", { value: { default: cache }, configurable: true, writable: true });
  t.after(() => {
    if (fetchDescriptor) Object.defineProperty(globalThis, "fetch", fetchDescriptor);
    else delete globalThis.fetch;
    if (cachesDescriptor) Object.defineProperty(globalThis, "caches", cachesDescriptor);
    else delete globalThis.caches;
  });
}

function mapCache(entries = new Map()) {
  return {
    entries,
    async match(request) { return entries.get(request.url)?.clone(); },
    async put(request, response) { entries.set(request.url, response.clone()); },
  };
}

test("legacy stale cache receives CORS and deployment identity when upstreams fail", async (t) => {
  const cache = mapCache(new Map([[liveUrl, new Response(validPlaylist, {
    status: 200,
    headers: { "Content-Type": "audio/x-mpegurl" },
  })]]));
  installGlobals(t, {
    cache,
    fetchImpl: async () => new Response("upstream unavailable", { status: 503 }),
  });
  const response = await worker.fetch(new Request(liveUrl), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
  assert.equal(response.headers.get("x-vela-source"), "edge-stale-fallback");
  assert.equal(response.headers.get("x-vela-stale"), "1");
  assert.equal(response.headers.get("x-vela-worker-version"), "test-worker-version");
  assert.equal(response.headers.get("x-vela-distribution-revision"), "vela-2026-12-28-p2");
  assert.match(await response.text(), /^#EXTM3U/);
});

test("cache read failure does not block a healthy pinned GitHub Raw playlist", async (t) => {
  installGlobals(t, {
    cache: {
      async match() { throw new Error("cache read unavailable"); },
      async put() {},
    },
    fetchImpl: async (input) => {
      assert.ok(input instanceof Request);
      assert.equal(input.headers.has("user-agent"), false);
      assert.equal(input.url, primaryUrl);
      return new Response(validPlaylist, { status: 200 });
    },
  });
  const response = await worker.fetch(new Request(liveUrl), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
  assert.equal(response.headers.get("x-vela-source"), "github-raw");
  assert.equal(response.headers.get("x-vela-upstream-revision"), revision);
});

test("cache write failure does not discard a healthy upstream playlist", async (t) => {
  installGlobals(t, {
    cache: {
      async match() { return null; },
      async put() { throw new Error("cache write unavailable"); },
    },
    fetchImpl: async (input) => {
      assert.ok(input instanceof Request);
      assert.equal(input.headers.has("user-agent"), false);
      assert.equal(input.url, primaryUrl);
      return new Response(validPlaylist, { status: 200 });
    },
  });
  const response = await worker.fetch(new Request(liveUrl), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
  assert.match(await response.text(), /^#EXTM3U/);
});

test("Raw failure falls through to jsDelivr pinned to the same immutable commit", async (t) => {
  installGlobals(t, {
    cache: mapCache(),
    fetchImpl: async (input) => {
      assert.ok(input instanceof Request);
      assert.equal(input.headers.has("user-agent"), false);
      if (input.url === primaryUrl) return new Response("primary unavailable", { status: 503 });
      assert.equal(input.url, mirrorUrl);
      return new Response(validPlaylist, { status: 200 });
    },
  });
  const response = await worker.fetch(new Request(liveUrl), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
  assert.equal(response.headers.get("x-vela-source"), "jsdelivr");
  assert.equal(response.headers.get("x-vela-upstream-revision"), revision);
});

test("successful playlist response exposes content fingerprint and shared distribution marker", async (t) => {
  installGlobals(t, {
    cache: mapCache(),
    fetchImpl: async (input) => {
      assert.ok(input instanceof Request);
      assert.equal(input.headers.has("user-agent"), false);
      assert.equal(input.url, primaryUrl);
      return new Response(validPlaylist, { status: 200 });
    },
  });
  const response = await worker.fetch(new Request(liveUrl), env);
  assert.equal(response.headers.get("x-vela-worker-version"), "test-worker-version");
  assert.equal(response.headers.get("x-vela-distribution-revision"), "vela-2026-12-28-p2");
  assert.equal(response.headers.get("x-vela-upstream-revision"), revision);
  assert.match(response.headers.get("x-vela-content-sha256"), /^[a-f0-9]{64}$/);
  assert.equal(response.headers.get("x-vela-proxy"), "cloudflare-worker");
});

test("invalid HTTP 200 payloads are rejected and do not overwrite stale cache", async (t) => {
  const cache = mapCache(new Map([[liveUrl, new Response(validPlaylist, { status: 200 })]]));
  installGlobals(t, {
    cache,
    fetchImpl: async (input) => {
      assert.ok(input instanceof Request);
      assert.equal(input.headers.has("user-agent"), false);
      return new Response("<html>not a playlist</html>", { status: 200 });
    },
  });
  const response = await worker.fetch(new Request(liveUrl), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("x-vela-source"), "edge-stale-fallback");
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
  assert.match(await response.text(), /^#EXTM3U/);
});

test("unknown paths return a CORS-aware 404 without an asset binding", async () => {
  const response = await worker.fetch(new Request("https://velatv.jiegex.workers.dev/unknown"), env);
  assert.equal(response.status, 404);
  assert.equal(response.headers.get("access-control-allow-origin"), "*");
  assert.equal(response.headers.get("x-vela-distribution-revision"), "vela-2026-12-28-p2");
  assert.equal(await response.text(), "Not Found");
});

test("cold edge returns embedded baseline with TypeError diagnostics when both upstream fetches fail immediately", async (t) => {
  installGlobals(t, {
    cache: mapCache(),
    fetchImpl: async (input) => {
      assert.ok(input instanceof Request);
      assert.equal(input.headers.has("user-agent"), false);
      assert.ok(input.signal instanceof AbortSignal);
      throw new TypeError("simulated Worker fetch initialization failure");
    },
  });
  const response = await worker.fetch(new Request(liveUrl), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("x-vela-source"), "embedded-baseline");
  assert.equal(response.headers.get("x-upstream-raw-status"), "no-response");
  assert.equal(response.headers.get("x-upstream-raw-error"), "TypeError");
  assert.equal(response.headers.get("x-upstream-jsdelivr-status"), "no-response");
  assert.equal(response.headers.get("x-upstream-jsdelivr-error"), "TypeError");
  assert.match(await response.text(), /^#EXTM3U/);
});
