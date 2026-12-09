import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { webcrypto } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";
import { serveFeed } from "./worker.mjs";

globalThis.crypto ??= webcrypto;

const path = process.argv[2];
const live = process.argv[3] === "--live";
const url = "https://one-ring-product-feed.topoffmarv.workers.dev/one-ring.yml";
const state = JSON.parse(await readFile(path, "utf8"));
const env = {
  FEED: {
    get: async (key, format) => {
      assert.equal(key, "current");
      assert.equal(format, "json");
      return state;
    },
  },
};

assert.equal((state.xml.match(/<offer\s+id="/g) || []).length, 11);
const response = await serveFeed(new Request(url), env);
assert.equal(response.status, 200, "Worker rejected the generated KV value");
assert.equal(await response.text(), state.xml);
if (live) {
  for (let attempt = 0; attempt < 10; attempt++) {
    try {
      const result = await fetch(url, { signal: AbortSignal.timeout(7000) });
      if (result.ok && (await result.text()) === state.xml) {
        console.log("The public Worker serves the new verified YML with 11 offers.");
        process.exit(0);
      }
    } catch {
      // KV writes may take time to be visible in every location.
    }
    if (attempt < 9) await sleep(8000);
  }
  throw new Error("KV write succeeded but the public Worker has not returned the new YML yet.");
}
console.log("The generated KV value is compatible with the Worker and contains 11 offers.");
