const assert = require("node:assert/strict");
const test = require("node:test");
const { barrier, messaging, saveDraft, media } = require("./product.cjs");

const keyA = "account:A:messaging.outbox.v1";
const keyB = "account:B:messaging.outbox.v1";
const legacy = ["tennis.message-outbox.v1", "tennis.message-media-attempts.v1", "tennis.message-sync.v1"];

function enqueue(outbox, user) {
  const text = "queued-" + user;
  return outbox.enqueueLocalMessage("room-" + user, {
    client_message_id: "client-" + user,
    message_type: "text",
    text_content: text,
  }, text, user);
}

async function seed({ account, outbox }, user) {
  account.activateAccountSession(user);
  const room = "room-" + user;
  await saveDraft(outbox, user, room, "draft-" + user);
  const item = await enqueue(outbox, user);
  const retry = media(user, room, user === "A" ? "upload_failed" : "send_failed_retryable");
  await outbox.saveLocalMessageMediaAttempt(retry, user);
  await outbox.writeMessageSyncState({ cursor: "cursor-" + user, event_ids: ["event-" + user] }, user);
  return item;
}

async function checkPartition(outbox, user, other) {
  const items = await outbox.listLocalMessageOutbox(user);
  assert.deepEqual(items.map(item => [item.conversation_id, item.client_message_id, item.draft_text]), [
    ["room-" + user, "", "draft-" + user],
    ["room-" + user, "client-" + user, "queued-" + user],
  ]);
  const attempts = await outbox.listLocalMessageMediaAttempts("room-" + user, user);
  assert.deepEqual(attempts.map(item => [item.client_message_id, item.local_state]), [
    ["media-" + user, user === "A" ? "upload_failed" : "send_failed_retryable"],
  ]);
  assert.deepEqual(await outbox.listLocalMessageMediaAttempts("room-" + other, user), []);
  assert.deepEqual(await outbox.readMessageSyncState(user), {
    cursor: "cursor-" + user, event_ids: ["event-" + user],
  });
}

test("A/B conversations, drafts, retry media, device IDs and cursors stay partitioned", async () => {
  const state = messaging();
  const a = await seed(state, "A");
  const b = await seed(state, "B");
  assert.notEqual(a.device_id, b.device_id);
  await checkPartition(state.outbox, "B", "A");
  state.account.activateAccountSession("A");
  await checkPartition(state.outbox, "A", "B");
});

test("reloaded modules recover A sending as queued and preserve B's stored bytes", async () => {
  const first = messaging();
  await seed(first, "B");
  const item = await seed(first, "A");
  await first.outbox.updateLocalMessageOutbox(item.local_id, { local_state: "sending" }, "A");
  const snapshot = new Map(first.values);
  const { account, outbox } = messaging(snapshot);
  assert.equal(account.getAccountSessionIdentity("A").generation, -1);
  account.activateAccountSession("A");
  const recovered = await outbox.recoverLocalMessageOutbox("A");
  assert.equal(recovered[1].device_id, item.device_id);
  assert.equal(recovered[1].local_state, "queued");
  assert.equal(JSON.parse(snapshot.get(keyA)).items[1].local_state, "queued");
  await checkPartition(outbox, "A", "B");
  assert.equal(snapshot.get(keyB), first.values.get(keyB));
  account.activateAccountSession("B");
  await checkPartition(outbox, "B", "A");
});

for (const next of ["B", "A"]) {
  test("blocked A read and queued A write are rejected before commit on " +
    (next === "B" ? "switch to B" : "logout and A re-login"), async t => {
    const { account, outbox, storage, values } = messaging();
    const old = account.activateAccountSession("A");
    await saveDraft(outbox, "A", "room-A", "original");
    const original = values.get(keyA);
    const read = barrier();
    const get = t.mock.method(storage, "getItem", read.wait, { times: 1 });
    const set = t.mock.method(storage, "setItem");
    const first = saveDraft(outbox, "A", "room-A", "stale");
    assert.deepEqual(await read.entered, [keyA]);
    const queued = enqueue(outbox, "A");
    await Promise.resolve();
    assert.equal(get.mock.callCount(), 1);
    if (next === "A") account.endAccountSession();
    const current = account.activateAccountSession(next);
    assert.notEqual(current.generation, old.generation);
    assert.equal(account.isCurrentAccountSession(old), false);
    read.release(original);
    await Promise.all([
      assert.rejects(first, /inactive account session/),
      assert.rejects(queued, /inactive account session/),
    ]);
    assert.equal(set.mock.callCount(), 0);
    assert.deepEqual(values, new Map([[keyA, original]]));
    if (next === "A") assert.equal((await outbox.listLocalMessageOutbox("A"))[0].draft_text, "original");
    await saveDraft(outbox, next, "room-" + next, "current");
    assert.equal((await outbox.listLocalMessageOutbox(next))[0].draft_text, "current");
  });
}

test("out-of-order storage completion cannot roll back the new A session's cursor", async t => {
  const { account, outbox, storage, values } = messaging();
  const old = account.activateAccountSession("A");
  const write = barrier();
  const set = storage.setItem;
  t.mock.method(storage, "setItem", async (key, value) => {
    await write.wait(key);
    await set(key, value);
  }, { times: 1 });
  const pending = outbox.writeMessageSyncState({ cursor: "old", event_ids: ["old"] }, "A");
  const [key] = await write.entered;
  assert.equal(key, "account:A:messaging.sync.v1");
  account.endAccountSession();
  account.activateAccountSession("A");
  assert.equal(account.isCurrentAccountSession(old), false);
  const current = { cursor: "new", event_ids: ["new"] };
  const newer = outbox.writeMessageSyncState(current, "A");
  // A serialized implementation may still have the newer write queued here.
  await new Promise(setImmediate);
  t.diagnostic("before old completion: " + (values.get(key) ?? "new write pending"));
  write.release();
  await Promise.all([pending, newer]);
  assert.deepEqual(JSON.parse(values.get(key)), current);
});

test("malformed A JSON is removed without disturbing B", async t => {
  const { account, outbox, storage, values } = messaging();
  account.activateAccountSession("B");
  await saveDraft(outbox, "B", "shared", "B draft");
  const original = new Map(values);
  values.set(keyA, "{bad json");
  const remove = t.mock.method(storage, "removeItem");
  account.activateAccountSession("A");
  assert.deepEqual(await outbox.listLocalMessageOutbox("A"), []);
  assert.deepEqual(remove.mock.calls.map(call => call.arguments), [[keyA]]);
  assert.deepEqual(values, original);
});

for (const method of ["getItem", "setItem"]) {
  test("failed A " + method + " cannot contaminate the next B write", async t => {
    const { account, outbox, storage, values } = messaging();
    account.activateAccountSession("A");
    const fault = barrier();
    t.mock.method(storage, method, async key => {
      await fault.wait(key);
      throw new Error("synthetic storage failure");
    }, { times: 1 });
    const a = saveDraft(outbox, "A", "shared", "private A");
    assert.deepEqual(await fault.entered, [keyA]);
    account.activateAccountSession("B");
    const b = saveDraft(outbox, "B", "shared", "private B");
    fault.release();
    await assert.rejects(a, /synthetic storage failure/);
    await b;
    assert.deepEqual([...values.keys()], [keyB]);
    assert.deepEqual(JSON.parse(values.get(keyB)).items.map(item => item.draft_text), ["private B"]);
  });
}

test("concurrent and repeated legacy removal deletes only the three unowned keys", async t => {
  const { account, storage, values } = messaging();
  for (const key of [keyA, keyB, "tennis.message-sync.v2", "other"]) values.set(key, "keep-" + key);
  const expected = new Map(values);
  for (const key of legacy) values.set(key, "discard");
  const removal = barrier();
  const remove = storage.multiRemove;
  const calls = t.mock.method(storage, "multiRemove", async keys => {
    await removal.wait(keys);
    await remove(keys);
  });
  const first = account.discardLegacyMessagingState();
  await removal.entered;
  const concurrent = account.discardLegacyMessagingState();
  removal.release();
  await Promise.all([first, concurrent]);
  await account.discardLegacyMessagingState();
  assert.deepEqual(calls.mock.calls.map(call => call.arguments[0].slice().sort()), [legacy.slice().sort()]);
  assert.deepEqual(values, expected);
});

test("legacy cleanup can retry after a transient multiRemove rejection", async t => {
  const { account, storage, values } = messaging();
  for (const key of legacy) values.set(key, "discard");
  values.set(keyA, "keep");
  const remove = storage.multiRemove;
  let calls = 0;
  t.mock.method(storage, "multiRemove", async keys => {
    calls += 1;
    if (calls === 1) throw new Error("first removal failed");
    await remove(keys);
  });
  await assert.rejects(account.discardLegacyMessagingState(), /first removal failed/);
  const retry = await account.discardLegacyMessagingState().then(() => "ok", error => error.message);
  assert.deepEqual({ calls, retry, keys: [...values.keys()] }, { calls: 2, retry: "ok", keys: [keyA] });
});
