import { createHash, webcrypto } from "node:crypto";
import assert from "node:assert/strict";
import test from "node:test";
import { serveFeed } from "./worker.mjs";

globalThis.crypto ??= webcrypto;

const now = Date.parse("2026-12-14T20:55:00Z");
const url = "https://example.com/one-ring.yml";
const xml = "<yml_catalog><shop/></yml_catalog>";
const state = { xml, sha256: createHash("sha256").update(xml).digest("hex"),
  checkedAt: new Date(now).toISOString(), priceValidUntil: null };
function request(value, instant = now, method = "GET") {
  return serveFeed(new Request(url, { method }), { FEED: { get: async () => value } }, instant);
}

test("serves verified feed and HEAD without caching", async () => {
  const response = await request(state);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(await response.text(), xml);
  assert.equal(await (await request(state, now, "HEAD")).text(), "");
});

test("serves the last verified feed when publication is delayed", async () => {
  const response = await request(state, now + 120 * 60_000);
  assert.equal(response.status, 200);
  assert.equal(await response.text(), xml);
});

test("rejects empty, corrupted and expired promotional feeds", async () => {
  for (const [record, instant] of [
    [null, now],
    [{ ...state, xml: "broken" }, now],
    [{ ...state, priceValidUntil: new Date(now + 1000).toISOString() }, now + 1000],
    [{ ...state, checkedAt: "bad" }, now],
  ]) assert.equal((await request(record, instant)).status, 503);
  assert.equal((await request(state, now, "POST")).status, 405);
});
