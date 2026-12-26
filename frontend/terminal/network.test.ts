import assert from "node:assert/strict";
import test from "node:test";
import { createTerminalNetwork } from "./network.ts";
import { reconnectDelay } from "../transport/reconnect.ts";

test("only recent sustained latency constrains other work on the same host", () => {
  let now = 0;
  const network = createTerminalNetwork(() => now);
  const first = network.watch("a");
  const second = network.watch("a");
  first.pong(180);
  second.pong(130);
  assert.equal(network.isConstrained("a"), false);
  now += 12_000;
  first.pong(150);
  second.pong(20);
  assert.equal(network.isConstrained("a"), true);
  assert.equal(network.isConstrained("b"), false);
  first.pong(100);
  assert.equal(first.slow, true);
  first.pong(70);
  assert.equal(network.isConstrained("a"), false);
  first.pong(180);
  first.pong(180);
  now += 25_000;
  assert.equal(network.isConstrained("a"), false);
  first.pong(180);
  assert.equal(first.slow, false);
  first.pong(180);
  first.stop();
  assert.equal(network.isConstrained("a"), false);
});

test("parked output stays cumulative across pressure changes and separates screens", () => {
  const network = createTerminalNetwork();
  const link = network.watch("a");
  const exhausted = network.parkedBudget("a");
  const other = network.parkedBudget("b");
  assert.equal(exhausted("alternate", 32 * 1024), false);
  link.pong(200);
  link.pong(200);
  assert.equal(exhausted("normal", 128 * 1024 - 1), false);
  assert.equal(exhausted("alternate", 1), true);
  assert.equal(other("alternate", 128 * 1024 - 1), false);
  assert.equal(other("alternate", 1), true);
  link.stop();
  assert.equal(exhausted("normal", 1), false);
  assert.equal(exhausted("normal", 384 * 1024), true);
});

test("output and a late wake-up both interrupt silent probe runs", () => {
  let now = 0;
  const link = createTerminalNetwork(() => now).watch("a");
  assert.equal(link.sample(), 12_000);
  assert.equal(link.sample(true), 4000);
  now += 4000;
  assert.equal(link.sample(), 4000);
  link.received();
  for (let i = 0; i < 3; i++) {
    now += 12_000;
    assert.equal(link.sample(), 12_000);
  }
  now += 60_000;
  assert.equal(link.sample(), 12_000);
  for (let i = 0; i < 3; i++) {
    now += 4000;
    assert.equal(link.sample(i === 0), 4000);
  }
  now += 4000;
  assert.equal(link.sample(), null);
});

test("retry jitter stays within disjoint backoff ranges before the cap", () => {
  for (const attempt of [0, 1, 2, 3])
    assert.ok(reconnectDelay(attempt, 1) < reconnectDelay(attempt + 1, 0));
  assert.equal(reconnectDelay(4, 0), reconnectDelay(1000, 0));
  assert.ok(reconnectDelay(1000, 1) < 30_000);
});
