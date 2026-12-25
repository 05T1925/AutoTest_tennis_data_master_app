# 账号会话切换与本地数据隔离回归

产品基线为 `b6b157f315fba9dbb9f25f39eff4bc38b9d913cd`，AutoTest 测试提交为 `548a62d4f8686e25cef3c293680a32b17166a69f`。两次运行逐项一致，34 项中 19 项通过、15 项断言失败，跳过和取消均为 0，退出码为 1。失败包含 14 项运行时反例和 1 项源码契约，部分反例指向同一处缺陷。

## 复跑与证据

在 AutoTest 根目录设置 `APP_REPO` 指向已安装 App 依赖的产品 checkout。使用 Python 3.11 和 Node 24，可用 `--node` 指定 Node 可执行文件。

```bash
python3.11 -B tests/account_session_isolation/run.py --app-repo "$APP_REPO" --node node
```

运行器在 `artifacts/account-session-isolation/` 下创建独立目录。每次的 `run.json` 包含两仓 HEAD、文件 SHA-256、实际 Node 命令、退出码、逐场景状态和运行前后摘要比对。`node.log` 与 `node.junit.xml` 保留 Node 断言和栈。2026-12-25 UTC 的本机复核目录为 `20261225T185156Z-i5253pwr`，提交前的 `20261225T185046Z-fg95dz8w` 另含本轮静态检查记录 `static.json`。两次 `same_inputs` 均为真，目录均由 Git 忽略。[运行器](../tests/account_session_isolation/run.py)

- 使用产品依赖 TypeScript 5.9.3 加载真实模块。测试通过公开入口调用业务逻辑，在 API 或存储边界确认旧请求已经进入后切换身份，随后释放响应。测试比较原始键值，避免非活动账号的空游标掩盖写入。
- 认证组用产品 React 和 React DOM 19.1.0 挂载 AuthProvider，通过 useAuth、accountScope 和 storage 三处观测。聊天组挂载真实 ChatScreen，以可切换的 useAuth 替身驱动同一房间，保持页面挂载和聚焦，读取 React 属性与发送参数。导航、原生组件、存储和 API 均为替身。真实导航栈是否保留同一页面有待设备验证。
- 模块重载用新模块实例及合成存储内容，认证存储采用可选模块接口替身。未运行 App 冷启动、Expo Go、原生 SecureStore、设备 UI、真实后端或数据库。没有真实账号、设备写入或隔离 fixture，设备与后端 cleanup 不适用。React 根在用例结束时卸载，内存数据随测试进程释放。
- 已对照产品 `app/auth/accountScope.test.ts` 的 generation、显式分区读写和旧键筛选。它只作源码参考。本轮另外运行产品两份消息静态检查。下表按 Node 测试文件内的顺序列出观察结果。

## 认证与恢复

凭据标记用账号和登录次序表示，例如 `A-1` 表示首次 A 登录生成的合成值。每次迟到响应前先断言目标状态，再检查释放后的 Context、活动账号和存储。[认证用例](../tests/account_session_isolation/auth.test.cjs)

| 触发顺序 | 结果 | 预期与观察 |
| --- | --- | --- |
| 缺少可选存储模块，写入 A，重载 storage | 通过 | native-memory 在原实例可读，新实例为空。 |
| A 保存草稿，登出，A 重登 | 通过 | 登出清空认证，旧 generation 失效，新会话可读原草稿。 |
| 持有已保存 A 的新 Provider，在线校验成功 | 通过 | A 已认证且已激活，恢复原草稿。 |
| 同样的存储，启动校验返回离线错误 | 失败 | 应恢复草稿。Context 为 authenticated 和 A，但活动身份无效，Outbox 拒绝恢复并报 inactive account session。 |
| A 更新资料，登出，B 登录，A 返回 | 失败 | 应保持 B-2，Context 和存储回到 A-1，活动账号变为 A。 |
| A 更新资料，登出，A 重登，旧 A 返回 | 失败 | 应保持 A-2，Context 和存储回退到 A-1。仅比较 userId 会漏掉这个反例。 |
| A 上传头像，登出，B 登录，A 返回 | 失败 | 应保持 B-2，Context 和存储回到 A-1，活动账号变为 A。 |
| A 刷新，登出，刷新返回 | 失败 | 应保持未登录和空存储，实际恢复 A-stale，活动账号为 A。 |
| 启动读取 A，校验挂起，登出，B 登录，旧校验返回 | 失败 | 应保持新实例的 B-1，Context 和存储回到 A-1。 |
| A 登出请求挂起，B 登录，旧登出完成 | 失败 | 应保持 B-2，实际未登录，活动账号和存储都为空。 |

## 聊天页面

A 和 B 使用同一个合成房间。发送只到达替身，表中 sent 是替身确认后产品写入的本地状态。[组件用例](../tests/account_session_isolation/chat.test.cjs)

| 触发顺序 | 结果 | 预期与观察 |
| --- | --- | --- |
| B 预存 draft B，A 输入 draft A，推进 300 ms，登出，B 登录，提交 | 失败 | 提交前 B 存储仍为 draft B。输入框应恢复 B，却显示 draft A。发送参数中的身份和客户端 ID 前缀属于 B，正文为 draft A，B 的 Outbox 写入 draft A 和 sent。 |
| 暂停 A 媒体重试读取，登出，B 登录，释放读取 | 失败 | B 的重试列表为空，应无预览。Image 属性却包含 A 的 synthetic-A.mp4。 |
| 暂停 A 首屏请求，登出，B 登录，释放请求 | 通过 | B 的排队加载执行，FlatList 只有 B 的记录。 |
| A 请求更早历史，登出，B 首屏完成，A 历史返回 | 失败 | 预期列表仅有 synthetic-B，实际出现 history-A 和 synthetic-B。 |
| A 已读出草稿及失败消息，延迟恢复回调到 B 登录后 | 通过 | 输入框是 B 的草稿，列表没有 A 的失败消息。 |

## 消息分区与队列

[存储用例](../tests/account_session_isolation/outbox.test.cjs)

| 触发顺序 | 结果 | 预期与观察 |
| --- | --- | --- |
| A 与 B 各写不同会话，再分别读取 | 通过 | 草稿、队列正文、客户端 ID、媒体重试、设备 ID、cursor 和 event IDs 分区。 |
| A 处于 sending，重载模块后恢复 | 通过 | A 转为 queued 并保留设备 ID，B 分区可读且原字节保留。 |
| 阻塞 A 草稿读，再排入 A 消息，切 B 后释放 | 通过 | 切换前只进入一次读取，两个旧写入都被拒绝，setItem 调用为 0，随后 B 可写。 |
| 同样排队，A 登出再重登后释放 | 通过 | 两个旧写入均被拒绝，原草稿可读，新 generation 可写。 |
| A 旧游标已进入 setItem，重登写 new，最后完成旧写 | 失败 | 预期保留 new，实际 cursor 和 event IDs 都从 new 回退为 old。该替身允许写入乱序完成，原生存储的完成顺序未实测。 |
| A 分区 JSON 损坏，B 已有草稿 | 通过 | 只移除 A 的坏键，A 返回空列表，B 原值保留。 |
| A 的 getItem 挂起，切 B 排入新写，A 读取失败 | 通过 | A 收到错误，最终只有 B 的键和 B 的正文。 |
| A 的 setItem 挂起，切 B 排入新写，A 写入失败 | 通过 | A 收到错误，B 后续写入成功且内容正确。 |
| 并发清理两次，成功后再调一次 | 通过 | 只调用一次 multiRemove，精确删除 tennis.message-outbox.v1、tennis.message-media-attempts.v1、tennis.message-sync.v1，保留 A/B 分区、v2 和其他键。 |
| multiRemove 首次拒绝，随后恢复存储并重试 | 失败 | 应共调用 2 次且只留分区键。实际仅 1 次，第二次复用首次失败，三个旧键仍在。 |

## 消息同步

[同步用例](../tests/account_session_isolation/sync.test.cjs)

| 触发顺序 | 结果 | 预期与观察 |
| --- | --- | --- |
| A 同步正常完成 | 通过 | 保存 next-A 和 event-A，checkpoint 使用同一设备 ID。 |
| A 事件页请求已发出，切 B 后返回 | 通过 | 拒绝旧响应，原始存储一致，未调用 checkpoint。 |
| A 事件页请求已发出，登出后返回 | 通过 | 旧 generation 失效，存储一致，无 checkpoint。 |
| A 事件页请求已发出，登出并以 A 重登后返回 | 通过 | 旧 generation 失效，存储一致，无 checkpoint。 |
| A 已提交本地游标，切 B 后才完成 checkpoint | 失败 | 应丢弃失效结果，实际返回 A 的 event-A 和 next-A。 |
| A 收到过期游标错误，恢复查询期间切 B，A 会话列表返回 | 失败 | 应丢弃失效结果，实际返回 room-A 及未读数 4。 |

最后两项切换后的存储快照一致。产品 `app/messages/MessageRealtimeBridge.tsx` 的 onWake 忽略同步返回值，观察到的风险限于调用方收到旧结果。

## 聊天源码契约与静态检查

| 检查 | 结果 | 观察 |
| --- | --- | --- |
| 存储调用实参 | 通过 | AST 检查 9 种入口共 17 处，指定账号位置均传递 userId。 |
| Outbox 恢复 effect | 通过 | 依赖账号和会话，异步恢复有 disposed 检查和 cleanup。 |
| 登出清草稿与保存依赖 | 失败 | 无访问凭据分支未重置 draft 和 draftRef，保存 effect 依赖只有 conversationId 和 draft，三个断言值均为 false。 |

7 个 CJS 文件的 Node 语法检查、ESLint 推荐规则、Python 编译、产品 6 个受测入口及依赖的 TypeScript 无输出检查、`message_outbox_static.py` 与 `message_sync_static.py` 均通过。Node 24.24.0 运行回归，首次使用该 Node 加载 ESLint 的原生解析器时遇到签名限制，改用本机 Node 26.15.1 运行静态检查。产品 ESLint 退出 0，聊天页有 4 条警告，448、524、980 行缺少 userId 依赖，891 行有未使用的 sendRetryState。[源码用例](../tests/account_session_isolation/source.test.cjs)

## 产品侧最小修复建议

1. AuthProvider 在资料、头像、刷新、启动校验和登出请求发起时捕获当前会话版本，在写回或清空前检查版本。登出立即使旧版本失效，避免旧请求完成后清空后来登录的账号。恢复有效本地会话时同步激活消息身份。
2. 聊天页按账号、会话和会话版本重置编辑器、媒体、历史分页与相关 ref，撤销旧防抖任务。等新账号恢复完毕再启用自动保存。媒体与历史回调写入 React 状态前再次检查身份。
3. 将同账号游标写入串行化，入队捕获版本、执行时复核。checkpoint 和恢复请求结束后再检查原 generation。legacy 清理失败时释放缓存的 Promise，允许下一次调用重试。
