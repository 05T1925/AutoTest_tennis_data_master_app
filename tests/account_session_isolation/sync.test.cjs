const assert = require("node:assert/strict");
const test = require("node:test");
const { load, messaging, barrier } = require("./product.cjs");

class ApiError extends Error {}
const page = {
  items: [{ event_id: "event-A", recipient_user_id: "A" }],
  next_cursor: "next-A",
  has_more: false,
};

async function startSync(blockAt) {
  const { account, outbox, values } = messaging();
  account.activateAccountSession("B");
  await outbox.writeMessageSyncState({ cursor: "B", event_ids: ["B"] }, "B");
  const a = account.activateAccountSession("A");
  await outbox.writeMessageSyncState({ cursor: "before-A", event_ids: [] }, "A");
  const device = await outbox.getMessageDeviceId("A");
  const before = new Map(values);
  const pause = barrier();
  const checkpoints = [];
  async function apiRequest(url, options) {
    assert.equal(options.accessToken, "synthetic-A");
    if (url === "/api/v1/messages/devices") {
      assert.equal(options.body.device_id, device);
      return {};
    }
    if (url.startsWith("/api/v1/messages/sync?")) {
      const query = new URLSearchParams(url.split("?")[1]);
      assert.equal(query.get("device_id"), device);
      assert.equal(query.get("cursor"), "before-A");
      if (blockAt === "recovery") {
        throw Object.assign(new ApiError(), { code: "SYNC_CURSOR_EXPIRED" });
      }
      if (blockAt === "events") await pause.wait();
      return page;
    }
    assert.equal(url, "/api/v1/messages/sync/checkpoints");
    checkpoints.push(options.body);
    if (blockAt === "checkpoint") await pause.wait();
    return { success: true };
  }
  const sync = load("api/messageSync.ts", {
    "@/api/client": { ApiError, apiRequest },
    "@/api/messages": {
      listConversations: async token => {
        assert.equal(token, "synthetic-A");
        await pause.wait();
        return { items: [{ conversation_id: "room-A" }] };
      },
      getUnreadCounts: async () => ({ unread: 4 }),
      listNotifications: async () => ({ items: [] }),
    },
    "@/api/messageOutbox": outbox,
    "@/auth/accountScope": account,
  });
  const request = sync.syncMessagesWithRecovery("synthetic-A", {
    userId: "A", sessionGeneration: a.generation,
  });
  await Promise.race([pause.entered, request.then(() => assert.fail("did not reach " + blockAt))]);
  return { account, a, request, pause, before, values, checkpoints, device, outbox };
}

test("current A sync commits the actual page and checkpoints the new cursor", async () => {
  const sync = await startSync("events");
  sync.pause.release();
  assert.deepEqual((await sync.request).response, page);
  assert.deepEqual(sync.checkpoints, [{ cursor: "next-A", device_id: sync.device }]);
  assert.deepEqual(await sync.outbox.readMessageSyncState("A"), {
    cursor: "next-A", event_ids: ["event-A"],
  });
});

for (const transition of ["switch to B", "logout", "logout and A re-login"]) {
  test("in-flight A sync page is rejected after " + transition, async () => {
    const sync = await startSync("events");
    if (transition === "switch to B") sync.account.activateAccountSession("B");
    else sync.account.endAccountSession();
    if (transition === "logout and A re-login") sync.account.activateAccountSession("A");
    assert.equal(sync.account.isCurrentAccountSession(sync.a), false);
    sync.pause.release();
    await assert.rejects(sync.request, /inactive account session/);
    assert.deepEqual(sync.checkpoints, []);
    // An inactive account's public cursor reader can mask stale writes as an empty cursor.
    assert.deepEqual(sync.values, sync.before);
  });
}

for (const stage of ["checkpoint", "recovery"]) {
  test("finishing A " + stage + " after switching to B cannot return A data", async () => {
    const sync = await startSync(stage);
    const atSwitch = new Map(sync.values);
    sync.account.activateAccountSession("B");
    sync.pause.release();
    const result = await sync.request.catch(error => {
      assert.match(error.message, /inactive account session/);
      return null;
    });
    assert.deepEqual(sync.values, atSwitch);
    assert.equal(result, null, "stale sync must be rejected or discarded");
  });
}
