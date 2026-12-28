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

const baseIds = [
  "574807180333", "632267098303", "186171009673", "658441216003", "813150381703",
  "233508283203", "554478522523", "188517353573", "310885726853", "472312617973",
];
const sizeIds = [
  "257652210553", "240712665433", "156779866083", "367009762073",
  "591002741763", "456434051113", "451096218253", "372062947673",
];
const ids = [...state.xml.matchAll(/<offer\s+id="([0-9]+)"/g)].map((match) => match[1]);
assert.equal(new Set(ids).size, ids.length, "Duplicate offer IDs");
assert.ok(baseIds.every((id) => ids.includes(id)), "Missing base offers");
assert.ok(ids.length > baseIds.length && ids.every((id) => baseIds.includes(id) || sizeIds.includes(id)),
  "Missing size offers or unexpected offer ID");
const response = await serveFeed(new Request(url), env);
assert.equal(response.status, 200, "Worker rejected the generated KV value");
assert.equal(await response.text(), state.xml);
if (live) {
  for (let attempt = 0; attempt < 10; attempt++) {
    try {
      const result = await fetch(url, { signal: AbortSignal.timeout(7000) });
      if (result.ok && (await result.text()) === state.xml) {
        console.log(`The public Worker serves the new verified YML with ${ids.length} offers.`);
        process.exit(0);
      }
    } catch {
      // KV writes may take time to be visible in every location.
    }
    if (attempt < 9) await sleep(8000);
  }
  throw new Error("KV write succeeded but the public Worker has not returned the new YML yet.");
}
console.log(`The generated KV value is compatible with the Worker and contains ${ids.length} offers.`);
