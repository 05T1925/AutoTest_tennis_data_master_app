# Post 短视频离线回归

在 AutoTest 根目录指定产品 Git checkout。使用 Node.js 和产品已有的 `app/node_modules`。本轮已验证 Node 24、26，React 与 React DOM 19.1.0，TypeScript 5.9.3。

```bash
APP_REPO=/path/to/tennis_data_master_app
node tests/post_video/run.cjs --app-repo "$APP_REPO"
node tests/post_video/run.cjs --app-repo "$APP_REPO" --case publish-retry
```

每个用例使用独立的 React 根节点和内存传输。TypeScript 在内存中转译产品发布页、退出保护、client、posts 和 uploads。React 负责状态更新、ref、闭包和重渲染。每次从最新的元素树选择唯一可用的 Pressable，分步放行异步响应。相册、定位、导航、原生控件、认证上下文、apiRequest、FormData 和 XHR 使用合成数据或替身。结果覆盖前端代码和模拟契约。设备、真实 HTTP、媒体处理及数据库需要另行验收。

每次运行输出 `artifacts/post-video/<run_id>/result.json`，包含版本、产品 HEAD、运行前后文件 SHA-256、渲染快照、按钮、请求和断言。请求前的数字是动作序号，1 选择视频，2 首次发布，3 起为后续动作。计数依次取创建草稿、上传文件和发布请求，上传在 `XHR.send` 处计数。状态 0 表示接收文件前触发网络错误，503 为一次性的明确失败。任何断言失败或产品版本漂移都会非零退出。

## 基线复现

产品 `b6b157f315fba9dbb9f25f39eff4bc38b9d913cd` 实测 16 项，13 通过，3 失败。全量和单跑 `publish-retry` 均返回 1。

| 用例 | 预期 | 实际 | 实际顺序 |
| --- | --- | --- | --- |
| normal | 1/1/1 | 1/1/1 | 建稿 201 → 上传 200 → 发布 200 |
| upload-retry | 1/2/1 | 1/2/1 | 建稿 201 → 上传 0 → 用户重试 → 上传 200 → 发布 200 |
| publish-retry | 1/1/2 | 1/2/1 | 建稿 201 → 上传 200 → 发布 503 → 用户重试 → 同 ID 上传 409 |

- `publish-retry` 要求沿用原草稿直接重试发布。产品 `app/app/create-post.tsx` 第 330–355 行先写入 uploaded，随后 catch 读取点击时的 ready 快照，回写 failed。再次点击命中第 308 行的上传分支。模拟服务按 `backend/app/uploads/service.py` 第 837–843 行返回 `409 VIDEO_ALREADY_UPLOADED`，用户无法完成发布。建议按最新视频状态做函数式更新，保留已确认的 uploaded，单独呈现发布错误。
- `cancel-clears-upload-error` 和 `cancel-clears-error` 在 DELETE 成功、草稿 ID 与视频清空后仍看到前次上传或删除错误。建议在 `cancelAndCleanup` 第 141–144 行成功清理时一并清空页面错误，删除失败时继续保留草稿与错误。

相册对照覆盖拒绝授权、取消选择、未知时长、600000 和 600001 毫秒。草稿对照核对删除 ID、失败保留、再次删除和退出确认。完成后检查发布禁用、取消入口消失和返回行为。`--case duplicate-upload-409` 通过额外的 API 探针检查真实上传错误解析。`--case negative-controls` 验证断言会拒绝错视频 ID、错 Post ID、重复请求及提前发布。
