const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { app, ts } = require("./product.cjs");

const file = path.join(app, "app/chat/[id].tsx");
const tree = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true);
const calls = [];
function visit(node) {
  if (ts.isCallExpression(node) && ts.isIdentifier(node.expression)) calls.push(node);
  ts.forEachChild(node, visit);
}
visit(tree);

function effectFor(name) {
  const call = calls.find(node => node.expression.text === name);
  assert.ok(call, "missing " + name);
  const effect = ts.findAncestor(call, node => ts.isCallExpression(node) && node.expression.getText() === "useEffect");
  assert.ok(effect, "missing effect around " + name);
  const [callback, dependencies] = effect.arguments;
  assert.ok(ts.isArrayLiteralExpression(dependencies));
  return { body: callback.body.getText(), deps: dependencies.elements.map(item => item.getText()) };
}

test("source: chat passes userId in the account parameter of every local message call", t => {
  const positions = new Map([
    ["clearLocalDraft", 2], ["enqueueLocalMessage", 4], ["listLocalMessageMediaAttempts", 2],
    ["listLocalMessageOutbox", 1], ["recoverLocalMessageOutbox", 1], ["removeLocalMessageMediaAttempt", 2],
    ["saveLocalDraft", 4], ["saveLocalMessageMediaAttempt", 2], ["updateLocalMessageOutbox", 3],
  ]);
  const scoped = calls.filter(call => positions.has(call.expression.text));
  assert.deepEqual(new Set(scoped.map(call => call.expression.text)), new Set(positions.keys()));
  for (const call of scoped) {
    const name = call.expression.text;
    const arg = call.arguments[positions.get(name) - 1];
    assert.match(arg?.getText() ?? "", /^userId(?:\s*\?\?\s*undefined)?$/, name);
  }
  t.diagnostic("scoped calls: " + scoped.length);
});

test("source: outbox recovery has a disposal guard and follows user and room", () => {
  const { body, deps } = effectFor("recoverLocalMessageOutbox");
  assert.ok(deps.includes("userId") && deps.includes("conversationId"));
  assert.match(body, /let disposed = false;[\s\S]*recoverLocalMessageOutbox[\s\S]*if \(disposed\) \{\s*return;/);
  assert.match(body, /return \(\) => \{\s*disposed = true;/);
});

test("source: chat logout resets both draft fields and the debounce tracks userId", () => {
  const loadChat = calls.find(call => ts.isVariableDeclaration(call.parent) && call.parent.name.getText() === "loadChat");
  assert.ok(loadChat, "missing loadChat");
  const logout = loadChat.arguments[0].body.statements.find(statement =>
    ts.isIfStatement(statement) && statement.expression.getText() === "!accessToken");
  assert.ok(logout, "missing logged-out branch");
  const body = logout.thenStatement.getText();
  const { deps } = effectFor("saveLocalDraft");
  assert.deepEqual({
    clearsState: /setDraft\(\s*["']["']\s*\)/.test(body),
    clearsRef: /draftRef\.current\s*=\s*["']["']/.test(body),
    tracksUser: deps.includes("userId"),
  }, { clearsState: true, clearsRef: true, tracksUser: true });
});
