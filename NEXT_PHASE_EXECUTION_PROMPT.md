# App 自动化测试下一阶段设备执行提示语

把本文件交给执行窗口。本阶段把已验证的本地双账号消息 fixture 接到真实 Android UI，执行游客启动、A→B 前台私聊和 B 后台恢复。不能把 backend API probe 说成设备端到端成功。

执行前先阅读本文件、同目录的 AUTOMATION_TEST_STRATEGY.md、PROJECT_ARCHITECTURE.md 和 EXECUTION_PROMPT.md。产品仓库为 https://github.com/annanliannan/tennis_data_master_app.git。

## 已确认基线

- 产品分支 codex/app-mobile-message-fixture 的基线提交是 f27d984，包含 Maestro 游客 smoke 和本地消息 fixture。确认当前远端分支 HEAD 后，从它创建本阶段功能分支。
- backend/tests/mobile_message_fixture.py 已实现 serve 和只读 verify。它限制专用本机 PostgreSQL DSN、开发环境、127.0.0.1 监听、合成 A/B 账号、消息关系、临时凭据及退出清理。
- 上一轮实际执行的本地 PostgreSQL 验证通过：A 经产品 API 发送一条消息，B 用自己的认证读取。只读核验确认发送人、会话、正文和唯一持久化记录正确；空会话核验失败、匿名读取为 401；SIGTERM 后独立核对本次 schema 已删除。
- 上述 A/B 是后端 API probe，probe client ID 不是 App 生成的消息键。前台 Android UI 收发和后台恢复均没有执行。
- app/app.json 与 app/app.config.ts 没有可信 Android package。Maestro CLI、Android Emulator 命令和连接设备上一轮均缺失。JDK 17 已安装，默认 Java 为 11。开始前重新检查，不填猜测的 package。
- 现有 App 页面包含登录手机号/验证码输入、消息列表、会话行和带“输入消息”“发送消息”语义的 composer。按实时源码复核控件后写 flow，不为方便测试重构页面。
- 消息页面已接入 MessageRealtimeBridge，并保留聊天页轮询和 REST 恢复。APNs/FCM 没有实现。
- 上轮另有一项既有手机号搜索测试的匹配断言失败，相关代码未改。若仍失败，保留准确结果，不顺手改无关功能。

## 本阶段交付

1. 在可信 Android package、可安装本地 debug build 和专用模拟器齐备时，实际执行现有游客 smoke。
2. 复用现有 mobile_message_fixture，不重写其账号、关系或数据库验证逻辑。修复只针对可复现的问题，并保留局部 diff。
3. 用两台专用 Android 模拟器及真实 App 登录 UI 完成 A 向 B 发送唯一文字消息，B 前台看到正文，fixture verify 确认数据库中恰有一条真实 App 写入的记录。
4. 前台闭环稳定后，用新的 fixture run_id 单独验证 B 后台期间收到 A 的消息，并在恢复 App 后看到消息。不能把 UI 结果归因于 WebSocket、Push 或其他通道，除非拿到明确诊断证据。
5. 交付两端独立的截图、日志和 JUnit 结果，记录执行环境、检查命令、fixture 清理结果和未完成依赖。

本阶段不扩展图片/视频消息、群聊、Post、Activity/视频、权限矩阵、教练工作流、iOS、CI 或云设备。

## Gate 0：环境和应用 ID

1. 查看产品工作目录、分支、HEAD、远端及所有本地改动。保留现有工作，不 checkout 覆盖用户文件。检查 codex/app-mobile-message-fixture 的远端最新提交。
2. 搜索 app.json、app.config.ts、全部可信 release branch、原生目录、构建、签名和发布配置，确认是否存在明确 android.package。不能猜包名或新增未经确认的发布身份。
3. 检查 Maestro 2.14.0、adb、SDK platform-tools、Emulator、Android 36 系统镜像、JDK 17、Node 22/24、Expo 依赖和 AVD 状态。需要准备缺失工具时使用可复核的官方发布物与校验值，不依赖 EAS 云构建。
4. package 不明时，不运行会进入包名提示或生成原生身份的 Expo 命令。完成可信配置搜索后，停止设备步骤并报告需要产品负责人提供的准确 package/build。继续独立的文档、flow 语法和静态检查，但不将它们计为设备通过。
5. 不连接用户给出的测试服务器、生产 API、共享 PostgreSQL 或个人账号做写操作。

## Gate 1：游客 smoke

1. 按产品仓库 .maestro/README.md 准备专用 AVD。把第一个终端打印的 TENNIS_APP_NETWORK_CONFIG 完整路径复制到运行 Maestro 的另一个终端，不能假设环境变量跨终端共享。
2. Expo build、Metro 和 Maestro 解析到的临时配置必须一致。Android Emulator API origin 使用 10.0.2.2 加宿主机专用 API 端口，FastAPI 仅监听 127.0.0.1。
3. 先运行 Maestro check-syntax .maestro/android-guest-smoke.yaml，再安装同一 build 并运行 bash .maestro/run-android-smoke.sh。
4. 保存 Maestro 实际设备执行状态、JUnit、screenshots、debug 和命令日志。将语法检查、脚本 preflight、设备执行分别报告。

## Gate 2：前台双账号消息

### Fixture 启动

- 复用 .maestro/README.md 中的专用空 PostgreSQL 数据库与 mobile fixture 命令。TENNIS_MOBILE_TEST_DSN 必须指向本机 127.0.0.1 的 tennis_mobile_e2e_* 数据库。先检查命令使用的 shell 不带 PG* 环境变量。不要打印 DSN 或 PostgreSQL 密码。
- 在本地设置 TENNIS_API_ENV=development，按指南复制临时配置到本地 config/network.json。服务健康检查需显示 environment=development 和 database=ok。
- fixture 启动会输出 fixture.json 的临时绝对路径。通过本机私有方式读取账号字段和验证码，不能把凭据复制到 YAML、Git、共享报告或一般日志。不要展示 login screenshot 中的手机号。
- Fixture API 已通过本地测试创建合成账号并建立互相关注及 B 允许关注者私信的规则。除非设备流程实际失败，不重复发送 fixture API 写请求。

### UI 顺序

使用两台已启动的专用模拟器，记录 serial 的本机别名 A/B，并用同一个可信 Android build、同一个本地 API 配置。

1. 先清除 B 的本地 App 状态并登录 B。打开 A 的空会话，确认页面停在该聊天。让 B 的 Maestro flow 干净退出，保持 App 在前台。
2. 在 A 设备上清除本地 App 状态并登录 A。打开 B 会话，在“输入消息”输入 mobile-e2e-<run_id>，只点击一次“发送消息”。
3. 不依赖第二个设备上的并行控制进程。在 B 设备上运行接收断言 flow，等待完整唯一正文出现，并保留截图和报告。用条件等待，不用固定长 sleep。
4. 运行 python -m backend.tests.mobile_message_fixture verify 加该次 fixture.json 的绝对路径。核验只读，对照当前 run、A/B 会话成员、sender、唯一正文、已发送状态和唯一持久化行。
5. 明确记录这是 App 真实 UI 生成的 client_message_id，而非 backend probe。若只有 API 记录、没有 A 的 UI 发送或 B 的 UI 接收，只报告后端验证，不能通过此 gate。

可以按三段 Maestro flow 编排 B 建立会话、A 发送、B 断言。Flow 初始状态和 app 生命周期要可预期，A/B 命令全部显式指定各自设备 serial。若某个现有 label/placeholder 在 Android 可访问树中不稳定，才给对应控件添加最小的 accessibilityLabel 或 testID。

### Fixture 清理

正常使用 Ctrl+C 或 SIGTERM 结束服务。等待 fixture 输出独立查询确认 schema 不存在，并确认临时 fixture.json 与媒体/日志目录删除。强制退出或清理未确认时，只核对和清理本次输出中的 schema 和目录。禁止宽范围删除。

## Gate 3：B 后台恢复

仅当前台 Gate 2 完整通过后执行。启动一个新的 fixture run，避免复用前台消息正文和既有数据库计数。

1. B 登录并打开该 run 的 A 会话后，将 B App 放入后台。
2. A 从真实 UI 发出该 run 唯一的第二条消息。
3. 让 B 回到前台，等待实际聊天页面显示完整正文。
4. 对该新 fixture 执行只读 verify，并确认本次 schema 清理成功。
5. 只有采集到明确诊断证据时才报告观察到 WebSocket 唤醒或 REST 恢复。系统 Push 送达不在验收中。

## 检查和报告

- 对本次实际改动运行对应 Node 测试、TypeScript、后端隔离测试、YAML 语法、Bash 语法和 git diff --check。若手机号搜索断言仍失败，记录其确切失败行与本次基线对照。
- 原生设备证据要求真实安装包、已启动 AVD 和 Maestro CLI。Expo config 解析、静态 YAML 解析或 API probe 都不能替代设备结果。
- 不记录原始手机号、DSN、访问令牌、密码、私人正文和存储路径密钥。Maestro 命令输出、屏幕截图可能包含合成账号信息，默认留在私有本机目录；分享前脱敏。
- 分开记录游客流程、A UI 发送、B UI 接收、read-only verify 和 fixture teardown。报告 Android 版本、build 标识、serial 别名、run_id、产物目录和准确命令。
- 完成审查后，在基于 codex/app-mobile-message-fixture 的本阶段 feature branch 提交并推送到产品远端，Git author/committer 使用 GitHub 账号 05T1925 对应的 noreply 身份。不要改写 main、不要强推已有分支、不要建立 PR。

## 禁止事项

- 不对共享或真实用户发消息，不使用个人账号。
- 不在产品包加入万能 token、development 登录旁路或隐藏 fixture API。
- 不猜 android.package，不创建 Expo 项目或 EAS 关联，不启动计费构建。
- 不向生产/共享数据库写数据，不修改未登记 schema，不直接 SQL 伪造消息。
- 不因后台恢复成功就声称 APNs/FCM 或 WebSocket 已送达。
- 不将 CV/统计结果数值准确性加入本阶段。

通过标准是游客 smoke 实际设备运行通过，并且 A 真实 App UI 发出的消息由 B 真实 App UI 收到，fixture 只读核验确认唯一记录且退出后 schema 清理成功。任一设备门槛未满足时准确说明阻塞，不声称通过。
