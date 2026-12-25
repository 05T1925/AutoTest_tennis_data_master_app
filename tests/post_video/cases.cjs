const assert = require('node:assert/strict');
const { asset, syntheticAccess } = require('./transport.cjs');

const cases = new Map();
function scenario(name, options, run) {
  cases.set(name, { options, run });
}

function sequence(requests) {
  return requests.map(({ action, kind, status, code }) => [action, kind, status, code].filter(v => v != null).join(' '));
}

function counts(requests) {
  return ['create', 'upload', 'publish'].map(kind => requests.filter(r => r.kind === kind).length);
}

function verifyRequests(requests, expected, { postId, videoId }) {
  assert.deepEqual(sequence(requests), expected, 'request order, action or result');
  for (const request of requests) {
    if (request.kind !== 'upload') assert.equal(request.postId, postId, 'wrong Post ID');
    if (['create', 'upload'].includes(request.kind)) assert.equal(request.videoId, videoId, 'wrong video ID');
  }
}

function button(state, pattern, enabled) {
  const matches = state.buttons.filter(b => pattern.test(b.label));
  assert.deepEqual(matches.map(b => b.enabled), enabled === null ? [] : [enabled], String(pattern));
}

const publish = /^(发布|重试发布)$/;
const cancel = /^取消草稿$/;
const pick = /^选择手机视频$/;
const normal = ['2 create 201', '2 upload 200', '2 publish 200'];
const uploadFailure = ['2 create 201', '2 upload 0 NETWORK_UPLOAD_FAILED'];
const publishFailure = ['2 create 201', '2 upload 200', '2 publish 503 PUBLISH_UNAVAILABLE'];

async function selectVideo(ui, trace) {
  const selected = await ui.pick();
  assert.deepEqual(trace.picker, ['permission', 'open']);
  assert.deepEqual(trace.requests, []);
  assert.equal(selected.video, 'ready');
  assert.ok(selected.texts.includes(asset.fileName));
  button(selected, publish, true);
}

function verifyCompleted(trace, ui, action) {
  const final = trace.actions[action - 1].after;
  assert.equal(final.completed, true);
  assert.equal(final.video, 'uploaded');
  assert.equal(final.postId, ui.transport.postId);
  assert.deepEqual(trace.alerts, [{ action, title: '发布成功', message: '动态已发布。' }]);
  assert.deepEqual(trace.server, { post: 'published', video: 'uploaded' });
  button(final, publish, false);
  button(final, cancel, null);
  button(final, pick, null);
}

function publishCase(name, duration, fault, expectedCounts, expectedSequence) {
  scenario(name, { duration, faults: fault ? [fault] : [] }, async (ui, trace) => {
    await selectVideo(ui, trace);
    const first = await ui.publish();
    // Always exercise the explicit retry before evaluating the first failure snapshot.
    if (fault) await ui.publish();
    const expected = { counts: expectedCounts, sequence: expectedSequence, completed: true };
    const actual = {
      counts: counts(trace.requests), sequence: sequence(trace.requests), completed: trace.actions.at(-1).after.completed,
    };
    if (fault) {
      expected.firstVideo = fault === 'upload' ? 'failed' : 'uploaded';
      actual.firstVideo = first.video;
      assert.equal(first.postId, ui.transport.postId);
      assert.equal(first.completed, false);
      button(first, publish, true);
      button(first, cancel, true);
      const message = fault === 'upload' ? 'Network error while uploading video.' : 'publish temporarily unavailable';
      assert.ok(first.texts.includes(message), message);
      assert.deepEqual(trace.actions[1].server, { post: 'draft', video: fault === 'upload' ? 'pending' : 'uploaded' });
    }
    trace.expected = expected;
    assert.deepEqual(trace.requests[0].body.videos, [{
      original_filename: asset.fileName, file_size_bytes: asset.fileSize,
      mime_type: asset.mimeType, video_duration_ms: duration,
    }]);
    const uploading = trace.renders.filter(frame => frame.video === 'uploading');
    assert.ok(uploading.length > 0);
    for (const frame of uploading) {
      button(frame, /^busy$/, false);
      button(frame, cancel, false);
    }
    if (fault === 'publish') {
      assert.ok(trace.renders.some(frame => frame.action === 2 && frame.video === 'uploaded' && !frame.completed),
        'Upload must be visible before the publish failure');
    }
    assert.deepEqual(actual, expected);
    verifyRequests(trace.requests, expectedSequence, ui.transport);
    verifyCompleted(trace, ui, fault ? 3 : 2);
  });
}

publishCase('normal', 2000, null, [1, 1, 1], normal);
publishCase('upload-retry', 2000, 'upload', [1, 2, 1], [...uploadFailure, '3 upload 200', '3 publish 200']);
publishCase('publish-retry', 2000, 'publish', [1, 1, 2], [...publishFailure, '3 publish 200']);
publishCase('duration-limit', 600000, null, [1, 1, 1], normal);

function verifyEmpty(state) {
  assert.equal(state.postId, null);
  assert.equal(state.video, null);
  assert.equal(state.completed, false);
  assert.ok(state.texts.includes('0/1'));
  button(state, publish, false);
  button(state, cancel, null);
  button(state, pick, true);
}

for (const [name, options, title, message] of [
  ['permission-denied', { denied: true }, '无法选择视频', '请允许访问相册后再发布动态。'],
  ['picker-canceled', { canceled: true }],
  ['duration-unknown', { duration: null }, '无法读取时长', '请选择能读取到时长的视频后再发布。'],
  ['duration-over', { duration: 600001 }, '视频过长', '动态视频暂时不能超过 10 分钟。'],
]) {
  scenario(name, options, async (ui, trace) => {
    verifyEmpty(await ui.pick());
    assert.deepEqual(trace.picker, options.denied ? ['permission'] : ['permission', 'open']);
    assert.deepEqual(trace.alerts, title ? [{ action: 1, title, message }] : []);
    assert.deepEqual(trace.requests, []);
  });
}

for (const [name, faults, staleMessage] of [
  ['cancel-draft', ['publish']],
  ['delete-retry', ['upload', 'delete']],
  ['cancel-clears-upload-error', ['upload'], 'Network error while uploading video.'],
  ['cancel-clears-error', ['publish', 'delete'], 'delete temporarily unavailable'],
]) {
  scenario(name, { faults }, async (ui, trace) => {
    await selectVideo(ui, trace);
    const draft = await ui.publish();
    assert.equal(draft.postId, ui.transport.postId);
    assert.equal(draft.completed, false);
    const uploaded = faults.includes('publish');
    const expected = uploaded ? [...publishFailure] : [...uploadFailure];
    if (!uploaded) assert.equal(draft.video, 'failed');
    const failDelete = faults.includes('delete');
    if (failDelete) {
      const kept = await ui.cancel();
      assert.equal(kept.postId, draft.postId);
      assert.equal(kept.video, draft.video);
      assert.ok(kept.texts.includes(asset.fileName));
      assert.ok(kept.texts.includes('delete temporarily unavailable'));
      assert.deepEqual(trace.server, { post: 'draft', video: uploaded ? 'uploaded' : 'pending' });
      button(kept, cancel, true);
      button(kept, publish, true);
      expected.push('3 delete 503 DELETE_UNAVAILABLE');
    }
    const cleared = await ui.cancel();
    verifyEmpty(cleared);
    expected.push(failDelete ? '4 delete 200' : '3 delete 200');
    verifyRequests(trace.requests, expected, ui.transport);
    assert.deepEqual(trace.server, { post: 'deleted', video: 'canceled' });
    assert.deepEqual(trace.alerts, []);
    if (staleMessage) {
      assert.ok(trace.actions.at(-1).before.texts.includes(staleMessage));
      assert.ok(!cleared.texts.includes(staleMessage), 'Stale error after successful deletion: ' + staleMessage);
    }
  });
}

scenario('exit-uploaded-draft', { faults: ['publish'] }, async (ui, trace) => {
  await selectVideo(ui, trace);
  await ui.publish();
  await ui.back();
  assert.equal(trace.exits, 0);
  assert.equal(trace.alerts.at(-1).title, '放弃当前内容？');
  verifyRequests(trace.requests, publishFailure, ui.transport);
  verifyEmpty(await ui.confirmExit());
  verifyRequests(trace.requests, [...publishFailure, '4 delete 200'], ui.transport);
  assert.equal(trace.exits, 1);
  assert.deepEqual(trace.server, { post: 'deleted', video: 'canceled' });
});

scenario('completed-locked', {}, async (ui, trace) => {
  await selectVideo(ui, trace);
  await ui.publish();
  assert.throws(ui.publish, /Disabled button/);
  assert.throws(ui.cancel, /Expected one button/);
  await ui.back();
  assert.equal(trace.exits, 1);
  verifyCompleted(trace, ui, 2);
  verifyRequests(trace.requests, normal, ui.transport);
});

scenario('duplicate-upload-409', {}, async (ui, trace) => {
  await selectVideo(ui, trace);
  await ui.publish();
  // Exercise the real XHR error parser independently of the page's retry decision.
  await ui.action('duplicate upload API probe', () => assert.rejects(ui.modules.uploads.uploadVideoFile({
    accessToken: syntheticAccess, videoId: ui.transport.videoId,
    file: { uri: asset.uri, name: asset.fileName, mimeType: asset.mimeType },
  }), { status: 409, code: 'VIDEO_ALREADY_UPLOADED', message: 'Uploaded videos cannot be overwritten.' }));
  verifyRequests(trace.requests, [...normal, '3 upload 409 VIDEO_ALREADY_UPLOADED'], ui.transport);
  verifyCompleted(trace, ui, 2);
});

scenario('negative-controls', {}, async (ui, trace) => {
  await selectVideo(ui, trace);
  await ui.publish();
  verifyRequests(trace.requests, normal, ui.transport);
  const [create, upload, publishRequest] = trace.requests;
  for (const [name, changed, reason] of [
    ['wrong-video', [create, { ...upload, videoId: 'wrong' }, publishRequest], /wrong video ID/],
    ['wrong-post', [create, upload, { ...publishRequest, postId: 'wrong' }], /wrong Post ID/],
    ['duplicate', [create, upload, upload, publishRequest], /request order/],
    ['premature', [create, publishRequest, upload], /request order/],
  ]) {
    assert.throws(() => verifyRequests(changed, normal, ui.transport), reason);
    trace.rejected.push(name);
  }
});

module.exports = { cases, counts, sequence };
