const assert = require("node:assert/strict");
const test = require("node:test");
const { load, barrier, messaging, media, saveDraft } = require("./product.cjs");
const { React, reactImports, mount } = require("./react.cjs");

const file = "app/chat/[id].tsx";
const room = "shared";
const subscription = () => ({ remove() {} });
globalThis.requestAnimationFrame = callback => callback();

function collect(element) {
  if (!React.isValidElement(element)) return [];
  return [element, ...React.Children.toArray(element.props.children).flatMap(collect)];
}

// Keep the same ChatScreen mounted and focused, with a room accessible to both users.
async function chat(t, { account, outbox }, overrides = {}) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let changeUser;
  let nodes;
  function useAuth() {
    const [userId, setUser] = React.useState("A");
    changeUser = setUser;
    return {
      userId,
      status: userId ? "authenticated" : "unauthenticated",
      accessToken: userId ? "synthetic-" + userId : null,
    };
  }
  function Capture({ children }) {
    React.useLayoutEffect(() => { nodes = React.Children.toArray(children).flatMap(collect); });
    return null;
  }
  const requireAuth = () => true;
  const sent = [];
  const messages = {
    listConversations: async () => ({ items: [] }),
    listMessages: async () => ({ items: [], direct_interaction_state: { can_send: true } }),
    markConversationRead: async () => ({}),
    async sendTextMessage(token, conversation, text, id) {
      sent.push({ token, conversation, text, id });
      return {
        message: { message_id: "sent", client_message_id: id, message_seq: 1, text_content: text },
        event_id: "event",
      };
    },
    MessageSendTimeoutError: class extends Error {},
    ...overrides,
  };
  const { default: ChatScreen } = load(file, {
    ...reactImports,
    "@expo/vector-icons": { Ionicons: "Ionicons" },
    "expo-image": { Image: "Image" },
    "expo-image-picker": {},
    "@react-navigation/native": { useFocusEffect: callback => React.useEffect(callback, [callback]) },
    "expo-router": { useRouter: () => ({}), useLocalSearchParams: () => ({ id: room }) },
    "react-native": {
      AppState: { currentState: "active", addEventListener: subscription },
      Keyboard: { addListener: subscription },
      Platform: { OS: "ios" },
      StyleSheet: { create: styles => styles, hairlineWidth: 1 },
      FlatList: "FlatList", KeyboardAvoidingView: "KeyboardAvoidingView", Pressable: "Pressable",
      Text: "Text", TextInput: "TextInput", View: "View",
    },
    "react-native-safe-area-context": { SafeAreaView: Capture },
    "@/api/activityDetail": { resolveMediaUrl: url => url },
    "@/api/client": { ApiError: class extends Error {} },
    "@/api/messages": messages,
    "@/api/messageOutbox": outbox,
    "@/auth/AuthProvider": { useAuth },
    "@/auth/useRequireAuth": { useRequireAuth: () => requireAuth },
    "@/messages/businessObjectCard": {},
    "@/messages/time": {},
    "@/components/ui": { Avatar: "Avatar" },
    "@/theme": { colors: {}, radius: {}, spacing: {} },
  });
  account.activateAccountSession("A");
  await mount(t, React.createElement(ChatScreen));
  return {
    sent,
    props: type => nodes.find(node => node.type === type)?.props,
    flushDraft: () => React.act(async () => { t.mock.timers.tick(300); }),
    async switchToB() {
      account.endAccountSession();
      await React.act(async () => changeUser(null));
      assert.equal(nodes.some(node => node.type === "TextInput"), false);
      account.activateAccountSession("B");
      await React.act(async () => changeUser("B"));
    },
  };
}

test("chat input and submit must use B's draft after A logout in a shared room", async t => {
  const state = messaging();
  state.account.activateAccountSession("B");
  await saveDraft(state.outbox, "B", room, "draft B");
  const screen = await chat(t, state);
  await React.act(async () => screen.props("TextInput").onChangeText("draft A"));
  await screen.flushDraft();
  assert.equal((await state.outbox.listLocalMessageOutbox("A"))[0].draft_text, "draft A");
  await screen.switchToB();
  await screen.flushDraft();
  const input = screen.props("TextInput");
  const restored = await state.outbox.listLocalMessageOutbox("B");
  await React.act(async () => input.onSubmitEditing());
  const queued = await state.outbox.listLocalMessageOutbox("B");
  assert.equal(screen.sent.length, 1);
  const send = screen.sent[0];
  assert.equal(send.token, "synthetic-B");
  assert.equal(send.conversation, room);
  assert.match(send.id, /^app-B-shared-/);
  assert.deepEqual({
    savedBeforeSubmit: restored.map(item => item.draft_text),
    displayed: input.value,
    submitted: send.text,
    outbox: queued.map(item => [item.message.text_content, item.local_state]),
  }, {
    savedBeforeSubmit: ["draft B"], displayed: "draft B", submitted: "draft B",
    outbox: [["draft B", "sent"]],
  });
});

test("late A media retry read cannot populate B's composer", async t => {
  const state = messaging();
  state.account.activateAccountSession("A");
  await state.outbox.saveLocalMessageMediaAttempt(media("A", room), "A");
  const read = barrier();
  const get = state.storage.getItem;
  t.mock.method(state.storage, "getItem", async key => {
    if (key === "account:A:messaging.media-attempts.v1") await read.wait(key);
    return get(key);
  });
  const screen = await chat(t, state);
  await read.entered;
  await screen.switchToB();
  assert.deepEqual(await state.outbox.listLocalMessageMediaAttempts(room, "B"), []);
  await React.act(async () => read.release());
  assert.equal(screen.props("Image")?.source.uri, undefined);
});

test("late A full chat load is discarded and B's queued load supplies the list", async t => {
  const pending = barrier();
  const calls = [];
  const screen = await chat(t, messaging(), {
    async listMessages(token) {
      calls.push(token);
      if (token === "synthetic-A") await pending.wait();
      return { items: [{ message_id: token, conversation_id: room, message_seq: 1 }] };
    },
  });
  await pending.entered;
  await screen.switchToB();
  await React.act(async () => pending.release());
  assert.deepEqual(calls, ["synthetic-A", "synthetic-B"]);
  assert.deepEqual(screen.props("FlatList").data.map(item => item.message_id), ["synthetic-B"]);
});

test("A history page returning after B's initial load cannot enter B's list", async t => {
  const history = barrier();
  const screen = await chat(t, messaging(), {
    async listMessages(token, conversation, options) {
      if (options.beforeSeq) await history.wait(token, options.beforeSeq);
      return {
        items: [{
          conversation_id: conversation,
          message_id: options.beforeSeq ? "history-A" : token,
          message_seq: options.beforeSeq ? 1 : 2,
        }],
        next_before_seq: options.beforeSeq ? null : 2,
      };
    },
  });
  await React.act(async () => screen.props("FlatList").ListHeaderComponent.props.onPress());
  assert.deepEqual(await history.entered, ["synthetic-A", 2]);
  await screen.switchToB();
  const ids = () => screen.props("FlatList").data.map(item => item.message_id);
  assert.deepEqual(ids(), ["synthetic-B"]);
  await React.act(async () => history.release());
  assert.deepEqual(ids(), ["synthetic-B"]);
});

test("late A outbox recovery cannot replace B's draft in a mounted chat", async t => {
  const state = messaging();
  for (const user of ["B", "A"]) {
    state.account.activateAccountSession(user);
    await saveDraft(state.outbox, user, room, "draft " + user);
  }
  const failed = await state.outbox.enqueueLocalMessage(room, {
    client_message_id: "old-A", message_type: "text", text_content: "private A",
  }, "private A", "A");
  await state.outbox.updateLocalMessageOutbox(failed.local_id, { local_state: "failed_retryable" }, "A");
  const pending = barrier();
  const recover = state.outbox.recoverLocalMessageOutbox;
  t.mock.method(state.outbox, "recoverLocalMessageOutbox", async user => {
    const rows = await recover(user);
    if (user === "A") await pending.wait(rows[0].draft_text);
    return rows;
  });
  const screen = await chat(t, state);
  assert.deepEqual(await pending.entered, ["draft A"]);
  await screen.switchToB();
  await React.act(async () => pending.release());
  assert.equal(screen.props("TextInput").value, "draft B");
  assert.deepEqual(screen.props("FlatList").data, []);
});
