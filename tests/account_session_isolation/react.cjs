const { productRequire } = require("./product.cjs");
const React = productRequire("react");
const { createRoot } = productRequire("react-dom/client");

// Only the hooks and component lifecycle run. Probe components commit null, so
// this per-test-file host never creates DOM nodes or simulates native rendering.
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.window = { document: { nodeType: 9, addEventListener() {} }, HTMLIFrameElement: class {} };
const reactImports = { react: React, "react/jsx-runtime": productRequire("react/jsx-runtime") };

async function mount(t, element) {
  const root = createRoot({
    nodeType: 1,
    tagName: "DIV",
    ownerDocument: globalThis.window.document,
    addEventListener() {},
  });
  const unmount = () => React.act(async () => root.unmount());
  t.after(unmount);
  await React.act(async () => root.render(element));
  return () => React.act(async () => root.render(null));
}

module.exports = { React, reactImports, mount };
