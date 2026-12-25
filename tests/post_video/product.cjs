const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const sources = {
  '@/api/client': 'app/api/client.ts',
  '@/api/uploads': 'app/api/uploads.ts',
  '@/api/posts': 'app/api/posts.ts',
  '@/hooks/useUploadExitGuard': 'app/hooks/useUploadExitGuard.ts',
  screen: 'app/app/create-post.tsx',
};

function snapshot(repo) {
  const head = execFileSync('git', ['--no-optional-locks', '-C', repo, 'rev-parse', 'HEAD'], {
    encoding: 'utf8',
  }).trim();
  const files = [...Object.values(sources), 'backend/app/posts/service.py', 'backend/app/uploads/service.py'];
  const contents = {};
  const sha256 = {};
  for (const file of files) {
    const bytes = readFileSync(path.join(repo, file));
    contents[file] = bytes.toString('utf8');
    sha256[file] = createHash('sha256').update(bytes).digest('hex');
  }
  return { contents, revision: { head, sha256 } };
}

function compileProduct(repo, contents) {
  const dependency = name => require(path.join(repo, 'app/node_modules', name));
  const ts = dependency('typescript');
  const React = dependency('react');
  const jsx = dependency('react/jsx-runtime');
  const { createRoot } = dependency('react-dom/client');
  const scripts = new Map();
  for (const [id, fileName] of Object.entries(sources)) {
    const { outputText, diagnostics } = ts.transpileModule(contents[fileName], {
      fileName,
      reportDiagnostics: true,
      compilerOptions: {
        target: ts.ScriptTarget.ES2020,
        jsx: ts.JsxEmit.ReactJSX,
        module: ts.ModuleKind.CommonJS,
        esModuleInterop: true,
      },
    });
    assert.deepEqual(diagnostics.map(d => d.messageText), [], fileName);
    const wrapper = '(function (exports, require) {\n' + outputText + '\n})';
    scripts.set(id, new vm.Script(wrapper, { filename: fileName }));
  }

  // One module graph per case. No fetch, process or fallback to Node require in the VM.
  function load(native, transport) {
    const context = vm.createContext({ FormData: transport.FormData, XMLHttpRequest: transport.XMLHttpRequest });
    const modules = {
      react: React,
      'react/jsx-runtime': jsx,
      'expo-constants': { expoConfig: { extra: { network: { public: { apiBaseUrl: transport.origin } } } } },
      '@/diagnostics/errorReporter': { captureError: () => assert.fail('Unexpected diagnostics') },
      ...native,
    };
    function resolve(id) {
      assert.ok(Object.hasOwn(modules, id), 'Unexpected import ' + id);
      return modules[id];
    }
    for (const [id, script] of scripts) {
      const exports = {};
      script.runInContext(context)(exports, resolve);
      if (id === '@/api/client') exports.apiRequest = transport.apiRequest(exports.ApiError);
      modules[id] = exports;
    }
    return { Screen: modules.screen.default, uploads: modules['@/api/uploads'] };
  }
  return { React, createRoot, load, versions: { node: process.version, typescript: ts.version, react: React.version } };
}

module.exports = { snapshot, compileProduct };
