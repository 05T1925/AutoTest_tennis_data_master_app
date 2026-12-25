const assert = require('node:assert/strict');
const { asset, createTransport, syntheticAccess } = require('./transport.cjs');

// ScrollPage captures the React Native elements before a host renderer would paint them.
function* elements(tree) {
  if (Array.isArray(tree)) {
    for (const child of tree) yield* elements(child);
  } else if (tree?.props) {
    yield tree;
    yield* elements(tree.props.children);
  }
}

function videoStatus(nodes, texts) {
  if (!texts.includes('1/1')) return null;
  const icons = nodes.filter(node => node.type === 'Icon').map(node => node.props.name);
  if (icons.includes('checkmark-circle')) return 'uploaded';
  if (icons.includes('alert-circle')) return 'failed';
  if (icons.includes('close')) return 'ready';
  const hasSpeed = texts.some(value => Array.isArray(value) && String(value[0]).trim() === '上传速度');
  if (hasSpeed && nodes.some(node => node.type === 'ActivityIndicator')) return 'uploading';
  assert.fail('Unrecognized video state');
}

function readScreen(tree) {
  const nodes = [...elements(tree)];
  const texts = nodes.filter(node => node.type === 'Text').map(node => node.props.children);
  const buttons = nodes.filter(node => node.type === 'Pressable').map(node => {
    const children = [...elements(node.props.children)];
    const text = children.find(child => child.type === 'Text');
    const spinner = children.some(child => child.type === 'ActivityIndicator');
    const label = text?.props.children ?? (spinner ? 'busy' : '');
    return { label, enabled: !node.props.disabled, onPress: node.props.onPress };
  });
  const draftLabel = texts.indexOf('Post 草稿已创建');
  const state = {
    video: videoStatus(nodes, texts),
    postId: draftLabel === -1 ? null : texts[draftLabel + 1],
    completed: texts.includes('动态已发布。'),
    buttons: buttons.filter(button => button.label).map(({ label, enabled }) => ({ label, enabled })),
    texts: texts.filter(value => typeof value === 'string'),
  };
  return { buttons, state };
}

async function mount(product, trace, options = {}) {
  const { React, createRoot } = product;
  const { act } = React;
  const transport = createTransport(trace, options);
  const alerts = [];
  let beforeRemove;
  let screen;
  function back() {
    let prevented = false;
    beforeRemove?.({ preventDefault() { prevented = true; } });
    if (!prevented) trace.exits++;
  }
  const navigation = {
    goBack: back,
    addListener(event, listener) {
      assert.equal(event, 'beforeRemove');
      beforeRemove = listener;
      return () => { beforeRemove = undefined; };
    },
  };
  function ScrollPage({ children }) {
    React.useLayoutEffect(() => {
      screen = readScreen(children);
      trace.renders.push({ action: trace.actions.length, ...screen.state, server: { ...trace.server } });
    });
    return null;
  }
  const native = {
    'react-native': {
      View: 'View', Pressable: 'Pressable', Text: 'Text', TextInput: 'TextInput', ActivityIndicator: 'ActivityIndicator',
      StyleSheet: { create: styles => styles },
      Alert: { alert(title, message, buttons) {
        alerts.push({ title, buttons });
        trace.alerts.push({ action: trace.actions.length, title, message });
      } },
    },
    '@expo/vector-icons': { Ionicons: 'Icon' },
    'expo-router': { useNavigation: () => navigation, useRouter: () => ({}) },
    '@/components/ui': { ScrollPage, TopBar: 'TopBar', IconBadge: 'IconBadge' },
    '@/theme': { colors: {}, radius: {} },
    '@/auth/AuthProvider': { useAuth: () => ({ accessToken: syntheticAccess, isAuthenticated: true, status: 'ready' }) },
    '@/location/ActivityLocationProvider': { useActivityLocationCache: () => ({ locationResult: null }) },
    '@/api/location': {
      getActivityLocationFromVideoAsset: async () => null,
      getCurrentActivityLocation: async () => ({ location: { source: 'unavailable' } }),
      coarseLocationFromActivityLocation: () => ({}),
      formatActivityLocation: () => '',
      formatActivityLocationStatus: () => '',
    },
    'expo-image-picker': {
      UIImagePickerPreferredAssetRepresentationMode: { Current: 'current' },
      async requestMediaLibraryPermissionsAsync() {
        trace.picker.push('permission');
        return { granted: !options.denied };
      },
      async launchImageLibraryAsync() {
        trace.picker.push('open');
        if (options.canceled) return { canceled: true, assets: null };
        const { duration = 2000 } = options;
        return { canceled: false, assets: [{ ...asset, duration }] };
      },
    },
  };
  const modules = product.load(native, transport);
  const root = createRoot({ nodeType: 1, tagName: 'DIV', addEventListener() {}, ownerDocument: { addEventListener() {} } });
  const unmount = async () => act(() => root.unmount());
  await act(() => root.render(React.createElement(modules.Screen)));

  async function action(label, handler) {
    const step = { number: trace.actions.length + 1, label, before: screen.state };
    trace.actions.push(step);
    // Let React commit pending state before each response. Awaiting the entire
    // handler in the first act would deadlock on the deliberately held request.
    let outcome;
    await act(async () => {
      outcome = Promise.resolve(handler()).then(() => ({}), error => ({ error }));
    });
    while (transport.pending.length) {
      assert.equal(transport.pending.length, 1, 'overlapping requests before response');
      assert.ok(trace.requests.length < 20, 'request loop');
      await act(async () => { transport.pending.shift()(); });
    }
    const result = await outcome;
    if ('error' in result) throw result.error;
    step.after = screen.state;
    step.server = { ...trace.server };
    return screen.state;
  }

  function press(pattern) {
    const matches = screen.buttons.filter(button => pattern.test(button.label));
    assert.equal(matches.length, 1, 'Expected one button matching ' + pattern);
    const button = matches[0];
    assert.ok(button.enabled, 'Disabled button ' + button.label);
    return action(button.label, button.onPress);
  }

  return {
    transport, modules, action, unmount,
    pick: () => press(/^选择手机视频$/),
    publish: () => press(/^(发布|重试发布)$/),
    cancel: () => press(/^取消草稿$/),
    back: () => action('back', back),
    confirmExit: () => action('取消上传并退出', alerts.at(-1).buttons.find(b => b.style === 'destructive').onPress),
  };
}

module.exports = { mount };
