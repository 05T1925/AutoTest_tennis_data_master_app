const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createRequire } = require("node:module");
const { compileFunction } = require("node:vm");

assert.ok(process.env.APP_REPO, "Set APP_REPO to the product checkout");
const app = path.resolve(process.env.APP_REPO, "app");
const productRequire = createRequire(path.join(app, "package.json"));
const ts = productRequire("typescript");
const compiled = new Map();

// Share compiled code only. Every evaluation gets fresh product module state.
function load(file, imports) {
  if (!compiled.has(file)) {
    const filename = path.join(app, file);
    const result = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
      fileName: filename,
      reportDiagnostics: true,
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
        jsx: ts.JsxEmit.ReactJSX,
      },
    });
    assert.deepEqual(result.diagnostics.map(d => d.messageText), []);
    compiled.set(file, compileFunction(result.outputText, ["require", "exports"], { filename }));
  }
  const exports = {};
  compiled.get(file)((name) => {
    assert.ok(Object.hasOwn(imports, name), "Unexpected dependency in " + file + ": " + name);
    return imports[name];
  }, exports);
  return exports;
}

// Wait until the product has actually reached the boundary before changing users.
function barrier() {
  const entered = Promise.withResolvers();
  const result = Promise.withResolvers();
  return {
    entered: entered.promise,
    release: result.resolve,
    wait(...args) {
      entered.resolve(args);
      return result.promise;
    },
  };
}

function messaging(values = new Map()) {
  const storage = {
    async getItem(key) {
      return values.get(key) ?? null;
    },
    async setItem(key, value) {
      values.set(key, value);
    },
    async removeItem(key) {
      values.delete(key);
    },
    async multiRemove(keys) {
      for (const key of keys) values.delete(key);
    },
  };
  const account = load("auth/accountScope.ts", {
    "@react-native-async-storage/async-storage": { default: storage },
  });
  const outbox = load("api/messageOutbox.ts", { "@/auth/accountScope": account });
  return { storage, values, account, outbox };
}

function saveDraft(outbox, user, conversation, text) {
  return outbox.saveLocalDraft(conversation, text, {
    client_message_id: "",
    message_type: "text",
    text_content: text,
  }, user);
}

function media(user, conversation, state = "upload_failed") {
  return {
    conversation_id: conversation,
    client_upload_id: "upload-" + user,
    client_message_id: "media-" + user,
    media_id: null,
    media_type: "video",
    uri: "file:///synthetic-" + user + ".mp4",
    file_name: user + ".mp4",
    mime_type: "video/mp4",
    file_size_bytes: 10,
    width_px: 2,
    height_px: 2,
    duration_ms: 100,
    local_state: state,
    last_error_code: "synthetic_failure",
  };
}

module.exports = { app, productRequire, ts, load, barrier, messaging, saveDraft, media };
