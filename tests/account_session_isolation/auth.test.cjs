const assert = require("node:assert/strict");
const test = require("node:test");
const { barrier, load, messaging, saveDraft } = require("./product.cjs");
const { React, reactImports, mount } = require("./react.cjs");

const platform = { Platform: { OS: "ios" } };

function loadStorage(nativeModule) {
  return load("auth/storage.ts", {
    "react-native": platform,
    "expo-modules-core": {
      requireOptionalNativeModule(name) {
        assert.equal(name, "ExpoSecureStore");
        return nativeModule;
      },
    },
  });
}

function simulatedStore() {
  const data = new Map();
  return {
    async getValueWithKeyAsync(key) { return data.get(key) ?? null; },
    async setValueWithKeyAsync(value, key) { data.set(key, value); },
    async deleteValueWithKeyAsync(key) { data.delete(key); },
  };
}

function response(user, revision) {
  return {
    access_expires_at: "2099-01-01T00:00:00Z",
    access_token: user + "-" + revision,
    refresh_expires_at: "2099-01-02T00:00:00Z",
    refresh_token: "synthetic-" + user,
    user: { user_id: user, display_name: user },
  };
}

async function provider(t, { store = simulatedStore(), routes = {}, values } = {}) {
  const { account, outbox } = messaging(values);
  const storage = loadStorage(store);
  let revision = 0;
  async function apiRequest(url, options) {
    if (routes[url]) return routes[url](options);
    if (url === "/api/v1/auth/phone-login") return response(options.body.phone, ++revision);
    if (url === "/api/v1/auth/logout") return {};
    throw new Error("Unexpected request " + url);
  }
  const { AuthProvider, useAuth } = load("auth/AuthProvider.tsx", {
    ...reactImports,
    "expo-constants": { default: { deviceName: "synthetic" } },
    "react-native": platform,
    "@/api/client": { ApiError: class extends Error {}, apiRequest },
    "@/api/users": { uploadAvatarFile: routes.avatar },
    "@/auth/storage": storage,
    "@/auth/accountScope": account,
  });
  let auth;
  function Probe() {
    auth = useAuth();
    return null;
  }
  const unmount = await mount(t, React.createElement(AuthProvider, null, React.createElement(Probe)));
  return {
    account, outbox, unmount,
    get current() { return auth; },
    login: user => React.act(async () => { await auth.loginWithPhone(user, "synthetic"); }),
    logout: () => React.act(async () => { await auth.logout(); }),
    async verify(user, token) {
      const stored = await storage.readStoredAuthSession();
      const active = ["A", "B"].filter(id => account.isCurrentAccountSession(account.getAccountSessionIdentity(id)));
      assert.deepEqual({
        status: auth.status,
        context: [auth.userId, auth.accessToken],
        stored: [stored?.user.user_id ?? null, stored?.accessToken ?? null],
        active,
      }, {
        status: user ? "authenticated" : "unauthenticated",
        context: [user, token],
        stored: [user, token],
        active: user ? [user] : [],
      });
    },
  };
}

test("native-memory fallback loses its session across storage module reload", async () => {
  const memory = loadStorage(null);
  assert.equal(memory.getAuthStorageMode(), "native-memory");
  const session = { user: { user_id: "A" }, accessToken: "synthetic-A" };
  await memory.writeStoredAuthSession(session);
  assert.deepEqual(await memory.readStoredAuthSession(), session);
  assert.equal(await loadStorage(null).readStoredAuthSession(), null);
});

test("logout and re-login rotate A generation while retaining A's draft", async t => {
  const auth = await provider(t);
  await auth.login("A");
  await auth.verify("A", "A-1");
  const old = auth.account.getAccountSessionIdentity("A");
  await saveDraft(auth.outbox, "A", "room", "draft A");
  await auth.logout();
  await auth.verify(null, null);
  await auth.login("A");
  await auth.verify("A", "A-2");
  assert.equal(auth.account.isCurrentAccountSession(old), false);
  assert.equal((await auth.outbox.listLocalMessageOutbox("A"))[0].draft_text, "draft A");
});

for (const online of [true, false]) {
  test("fresh provider restores stored A and permits local messages " + (online ? "online" : "offline"), async t => {
    const store = simulatedStore();
    const values = new Map();
    const initial = await provider(t, { store, values });
    await initial.login("A");
    await saveDraft(initial.outbox, "A", "room", "saved");
    await initial.unmount();
    const routes = {
      "/api/v1/auth/me": async () => {
        if (!online) throw new Error("offline");
        return { user: response("A", 1).user };
      },
    };
    const restored = await provider(t, { store, values: new Map(values), routes });
    const identity = restored.account.getAccountSessionIdentity("A");
    const drafts = await restored.outbox.recoverLocalMessageOutbox("A").then(
      items => items.map(item => item.draft_text), error => error.message,
    );
    assert.deepEqual({
      user: restored.current.userId,
      status: restored.current.status,
      active: restored.account.isCurrentAccountSession(identity),
      drafts,
    }, { user: "A", status: "authenticated", active: true, drafts: ["saved"] });
    await restored.verify("A", "A-1");
  });
}

const profile = {
  name: "profile", route: "/api/v1/users/me",
  start: auth => auth.updateProfile({ display_name: "edited" }),
};
const requests = [
  { ...profile, next: "B" },
  { ...profile, next: "A" },
  {
    name: "avatar", route: "avatar", next: "B",
    start: auth => auth.uploadAvatar({ name: "synthetic.jpg", type: "image/jpeg", uri: "file:///synthetic.jpg" }),
  },
  {
    name: "refresh", route: "/api/v1/auth/refresh", next: null,
    start: auth => auth.refreshLogin(),
  },
];

for (const operation of requests) {
  const { next } = operation;
  const transition = next ? "logout and " + next + " login" : "logout";
  test("late A " + operation.name + " cannot restore stale credentials after " + transition, async t => {
    const pending = barrier();
    const auth = await provider(t, { routes: { [operation.route]: pending.wait } });
    await auth.login("A");
    const request = operation.start(auth.current);
    const [options] = await pending.entered;
    if (operation.name !== "refresh") assert.equal(options.accessToken, "A-1");
    else assert.equal(options.body.refresh_token, "synthetic-A");
    await auth.logout();
    await auth.verify(null, null);
    if (next) await auth.login(next);
    const token = next ? next + "-2" : null;
    await auth.verify(next, token);
    await React.act(async () => {
      pending.release(response("A", "stale"));
      await request;
    });
    await auth.verify(next, token);
  });
}

test("late startup validation for stored A cannot replace a new B login", async t => {
  const store = simulatedStore();
  const initial = await provider(t, { store });
  await initial.login("A");
  await initial.unmount();
  const pending = barrier();
  const auth = await provider(t, { store, routes: { "/api/v1/auth/me": pending.wait } });
  const [options] = await pending.entered;
  assert.equal(options.accessToken, "A-1");
  await auth.logout();
  await auth.login("B");
  await auth.verify("B", "B-1");
  await React.act(async () => pending.release({ user: response("A", 1).user }));
  await auth.verify("B", "B-1");
});

test("late logout from A cannot clear a newer B login", async t => {
  const pending = barrier();
  const auth = await provider(t, { routes: { "/api/v1/auth/logout": pending.wait } });
  await auth.login("A");
  const logout = auth.current.logout();
  const [options] = await pending.entered;
  assert.equal(options.accessToken, "A-1");
  await auth.login("B");
  await auth.verify("B", "B-2");
  await React.act(async () => {
    pending.release({});
    await logout;
  });
  await auth.verify("B", "B-2");
});
