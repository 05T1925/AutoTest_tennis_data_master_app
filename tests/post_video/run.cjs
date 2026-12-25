const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { mkdirSync, writeFileSync } = require('node:fs');
const path = require('node:path');
const { test, after } = require('node:test');
const { parseArgs } = require('node:util');
const { cases, counts, sequence } = require('./cases.cjs');
const { compileProduct, snapshot } = require('./product.cjs');
const { mount } = require('./screen.cjs');

const { values } = parseArgs({ options: { 'app-repo': { type: 'string' }, case: { type: 'string' } } });
assert.ok(values['app-repo'], 'Provide --app-repo <product checkout>');
if (values.case !== undefined) assert.ok(cases.has(values.case), 'Unknown --case. Choose ' + [...cases.keys()].join(', '));
const repo = path.resolve(values['app-repo']);
const { revision, contents } = snapshot(repo);
// Use the product's development React build and a memory-only root in this CLI process.
process.env.NODE_ENV = 'test';
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.window = { HTMLIFrameElement: class {} };
const product = compileProduct(repo, contents);
const runId = new Date().toISOString().replaceAll(':', '-') + '-' + randomUUID().slice(0, 8);
const dir = path.resolve(__dirname, '../../artifacts/post-video', runId);
mkdirSync(dir, { recursive: true });
const results = [];

for (const [name, { options, run }] of cases) {
  if (values.case && values.case !== name) continue;
  const trace = {
    name, options, status: 'not-run', actions: [], renders: [], requests: [], alerts: [], picker: [], exits: 0, rejected: [],
  };
  results.push(trace);
  test(name, { timeout: 5000 }, async t => {
    t.after(() => {
      trace.status = t.passed ? 'passed' : 'failed';
      trace.error = t.error?.message;
      trace.counts = counts(trace.requests);
      trace.sequence = sequence(trace.requests);
      trace.completed = trace.renders.at(-1)?.completed;
      console.log(name, trace.counts.join('/'), trace.sequence.join(' -> '), 'completed=' + trace.completed);
    });
    const ui = await mount(product, trace, options);
    try {
      await run(ui, trace);
    } finally {
      await ui.unmount();
    }
  });
}

after(() => {
  const end = snapshot(repo).revision;
  const report = { runId, versions: product.versions, before: revision, after: end, results };
  const file = path.join(dir, 'result.json');
  writeFileSync(file, JSON.stringify(report, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
  console.log('Evidence', file);
  assert.deepEqual(end, revision, 'Product HEAD or file contents changed during this run');
});
