const assert = require('node:assert/strict');

const origin = 'https://post.invalid';
const syntheticAccess = 'synthetic';
const asset = {
  uri: 'file:///synthetic/serve.mp4', fileName: 'serve.mp4', mimeType: 'video/mp4', fileSize: 4096,
};

function createTransport(trace, { faults = [] }) {
  const remaining = new Set(faults);
  const pending = [];
  const postId = 'post-' + trace.name;
  const videoId = 'video-' + trace.name;
  const server = { post: null, video: null };
  trace.server = server;

  function record(kind, method, path) {
    const request = { action: trace.actions.length, kind, method, path, status: null };
    trace.requests.push(request);
    return request;
  }

  function detail() {
    return {
      post: { social_post_id: postId, status: server.post },
      videos: [{ video_id: videoId, upload_status: server.video }],
    };
  }

  function apiRequest(ApiError) {
    return (path, { method, body, accessToken }) => {
      const kind = method === 'DELETE' ? 'delete' : path.endsWith('/publish') ? 'publish' : 'create';
      const request = record(kind, method, path);
      if (body) request.body = structuredClone(body);
      return new Promise((resolve, reject) => {
        pending.push(() => {
          assert.ok(accessToken === syntheticAccess, 'missing synthetic API authorization');
          if (kind === 'create') {
            assert.equal(path, '/api/v1/posts/upload-intents');
            assert.equal(method, 'POST');
            assert.equal(server.post, null, 'duplicate draft');
            server.post = 'draft';
            server.video = 'pending';
            Object.assign(request, { status: 201, postId, videoId });
            resolve({ ...detail(), max_video_duration_ms: 600000 });
            return;
          }
          request.postId = path.split('/')[4];
          assert.equal(request.postId, postId);
          assert.equal(server.post, 'draft');
          if (kind === 'publish') {
            assert.equal(path, '/api/v1/posts/' + postId + '/publish');
            assert.equal(method, 'POST');
            assert.equal(server.video, 'uploaded', 'publish before accepted upload');
          } else {
            assert.equal(path, '/api/v1/posts/' + postId);
          }
          if (remaining.delete(kind)) {
            request.status = 503;
            request.code = kind.toUpperCase() + '_UNAVAILABLE';
            reject(new ApiError(request.status, request.code, kind + ' temporarily unavailable'));
            return;
          }
          request.status = 200;
          if (kind === 'publish') {
            server.post = 'published';
            resolve(detail());
          } else {
            server.post = 'deleted';
            server.video = 'canceled';
            resolve({ id: postId, success: true });
          }
        });
      });
    };
  }

  class FormData {
    parts = [];
    append(field, value) {
      this.parts.push({ field, ...value });
    }
  }

  class XMLHttpRequest {
    upload = {};
    open(method, url) {
      this.method = method;
      this.url = url;
    }
    setRequestHeader(name, value) {
      if (name.toLowerCase() === 'authorization') this.authorized = value === 'Bearer ' + syntheticAccess;
    }
    abort() {
      this.aborted = true;
    }
    send(form) {
      const path = this.url.slice(origin.length);
      const request = record('upload', this.method, path);
      request.videoId = path.split('/')[4];
      request.parts = form.parts;
      pending.push(() => {
        assert.equal(this.url, origin + '/api/v1/videos/' + videoId + '/file');
        assert.equal(this.method, 'POST');
        assert.ok(this.authorized, 'missing synthetic upload authorization');
        assert.deepEqual(form.parts, [{ field: 'file', name: asset.fileName, type: asset.mimeType, uri: asset.uri }]);
        assert.ok(!this.aborted, 'upload aborted before response');
        this.upload.onprogress({ lengthComputable: true, loaded: 2048, total: asset.fileSize });
        if (server.video === 'uploaded') {
          request.status = 409;
          request.code = 'VIDEO_ALREADY_UPLOADED';
          this.responseText = JSON.stringify({
            detail: { code: request.code, message: 'Uploaded videos cannot be overwritten.' },
          });
        } else {
          assert.equal(server.video, 'pending');
          if (remaining.delete('upload')) {
            request.status = 0;
            request.code = 'NETWORK_UPLOAD_FAILED';
            this.onerror();
            return;
          }
          server.video = 'uploaded';
          request.status = 200;
          this.responseText = JSON.stringify({ video: detail().videos[0] });
        }
        this.status = request.status;
        this.onload();
      });
    }
  }

  return { origin, postId, videoId, pending, apiRequest, FormData, XMLHttpRequest };
}

module.exports = { asset, createTransport, syntheticAccess };
