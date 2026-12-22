# 下一阶段执行提示语：首个真实 Android AI PoC

在 AutoTest 主仓继续测试开发，并优先完成首个 iOS Simulator 游客回归，再推进 Android AI 设备操作 PoC 和设备回归。读取 AGENTS.md、README.md、PROJECT_ARCHITECTURE.md、AUTOMATION_TEST_STRATEGY.md、docs/AI_TESTING_APPROACH.md、docs/ANDROID_VALIDATION.md、docs/IOS_VALIDATION.md 与 docs/RESEARCH_AND_NEXT_PHASE.md。

测试 flow、运行器、fixture adapter 和验收文档优先在 AutoTest 开发。产品 checkout 作为明确指定的 App/API 来源。产品侧缺陷或必要 testID 另作最小变更。

## 已完成基线

- AutoTest 当前已推送基线为 b473858，API probe 的独立证据和原始执行结果来自 9dfc0de。开始前确认 main HEAD 与产品 checkout 状态，保留工作区改动。
- 产品兼容基线为 codex/app-android-message-flows 的 b6b157f，含 login-verification-code 和 player-messages-tab 两处定位支持。
- AutoTest 已有 Android 七个 Maestro flow、iOS 游客 flow、游客与双设备运行器、mobile message fixture、跨仓 API probe 和 16 项运行器/API probe/iOS 编排防护测试。
- 9dfc0de 的 probe 已在专用 PostgreSQL 17 空库实际通过。空会话核验/匿名 401、A API 发一次、B 认证读取、只读 verifier、SIGTERM 后 schema 与凭据目录独立清理均通过。run_id 为 6825403a598b，backend-probe client ID 是 API probe 生成，不是 App 发送证据。没有代码或产品基线变化时不要重复 probe。
- Maestro 2.14.0 官方 CLI 已安装到用户目录并注册到 Codex，七个 YAML 语法通过。当前 Agent 工具目录没有 Maestro 项；此前 `codex exec` 发现 list_devices 后因 `interactive approval is unavailable in exec mode` 取消调用。不是 AI PoC。
- 官方 Platform 36 r02、Build Tools 36.0.0、Emulator 37.3.10、NDK 27.1.12297006 和 Google APIs arm64-v8a image revision 7 已校验并安装。Hypervisor 检查通过；Android SDK image license 尚未由用户接受，尚未创建 AVD。开始时重新核实 SDK 与 license 状态。
- Expo App 没有可信 applicationId 或可验证来源的 APK，也没有已连接 Android 设备。竞赛分支的 Capacitor ID 不适用。
- 产品本轮 TypeScript、网络配置 8 项、App Node 76 项通过；消息静态脚本 21 项通过、1 项失败，失败是未改动基线中的 async-storage 字符串断言。重跑时按现状记录，不扩大到无关产品修复。
- 公司 GitLab Mobile Mirror 的调研与可复用边界见 docs/RESEARCH_AND_NEXT_PHASE.md。该项目的 Appium/MirrorService 不迁入本项目；复用设备 owner、Agent 审批、登记流程、业务 verifier 和清理分层。提供的 KStack 文档受 SSO 保护，本轮未读到正文。

## 工作方式

- 小步修改沿用 AutoTest 当前 main，验证后追加 commit 和正常 push。
- 独立功能、并行工作或需隔离评审才建分支。同一工作项的多个 commit 复用同一分支。
- author 和 committer 使用 05T1925 对应的 GitHub noreply 身份。
- 不重写 main 历史、不因每个 commit 新建分支、不强推。

## Gate 0：应用身份和设备环境

1. 核对 AutoTest HEAD、产品 checkout HEAD、远端、工作区状态，设置 APP_REPO。所有测试 flow、运行器、产物和文档改动留在 AutoTest。
2. 复核产品 app.json、app.config.ts、release branch/tag、原生目录与可验证构建记录。现有证据未发现 Expo Android ID。请产品负责人提供准确 applicationId 与构建配置，或提供来源可信的可安装 debug APK。不能猜包名、借用 Capacitor ID，也不能只凭文件名确认 APK 来源。
3. 若收到 APK，用 apkanalyzer manifest application-id 或 aapt dump badging 读取内部 package，并核对产品方 build 来源、API origin 和签名。ID/来源不匹配则停止设备验收。
4. 重查 JDK 17、Maestro 2.14.0、adb、sdkmanager 及 Gate 0 中已安装的 Google SDK 组件，核实下载校验与 source.properties 收据。组件已经安装时不要重复下载。
5. Android image license 尚未接受。只有用户在交互终端审阅条款并自行作出接受决定后，才运行 sdkmanager --licenses 接受并创建 A/B AVD。Agent 不代用户接受许可，也不跳过许可门禁。
6. Apple Silicon 用 arm64 Android 36 Google APIs image，Intel 用 x86_64。创建并启动 A/B 两台专用 AVD，启动后从 adb devices -l 确认 serial。所有 adb 和 Maestro 设备命令明确指定设备。
7. 按 AutoTest README 设置两份一致的本地网络配置。不能覆盖已存在的 config/network.json。API 在宿主机只绑定 127.0.0.1:18080，模拟器用 10.0.2.2:18080。

如 applicationId/APK 仍未取得，或用户尚未决定 Android image license，完成不依赖设备的回归与文档更新后停止设备步骤。在 docs/ANDROID_VALIDATION.md 记录所需应用身份、许可状态和本轮完成检查。不把 API probe、YAML 语法或静态测试说成设备通过。

## Gate 1：游客 UI 和 CLI 回归

1. 运行 13 项 AutoTest unittest、三个 Python 入口的 --help、Python compile、Bash syntax、产品 TypeScript、网络配置测试、App Node 测试和消息静态检查。既有消息静态断言 21 通过/1 失败单独记录。
2. 取得可信应用 ID 与可安装 build 后构建 App。Metro、Expo config 和本地 API origin 一致。相同 debug build 安装到 A/B，记录 APK SHA-256、Android 版本与设备别名。
3. 在 AutoTest 根目录运行 Maestro check-syntax maestro/android-guest-smoke.yaml maestro/message/*.yaml。语法结果单独报告。
4. 选择 A 设备运行 bash scripts/run-android-smoke.sh "$APP_REPO"。保留实际 JUnit/debug/截图/log。失败时定位最早错误后有界重跑。

## Gate 1-iOS：游客 Simulator 回归

1. 复核产品 ios.bundleIdentifier、iOS Simulator UDID、iOS 版本和本地 API origin。产品当前没有可信 bundle ID，不能从 Android 包名或仓库名推断。
2. 启动专用 Simulator 并安装来源可信的 iOS debug build。确认 xcrun simctl get_app_container 能读取同一个 bundle ID。
3. 在 AutoTest 根目录运行 maestro check-syntax maestro/ios-guest-smoke.yaml。
4. 设置 IOS_DEVICE_ID 与 TENNIS_APP_NETWORK_CONFIG 后运行 bash scripts/run-ios-smoke.sh APP_REPO。保存 JUnit、截图、debug 输出和 Simulator 版本。
5. iOS Simulator 的 API origin 使用 127.0.0.1 或 localhost。不要复用 Android 的 10.0.2.2。
6. iOS 游客 smoke 通过后，再考虑复用消息 flow。先给运行器增加 iOS UDID、simctl 健康检查和 iOS build hash，再运行双设备消息。

## Gate 2：Agent + Maestro MCP AI PoC

Maestro 2.14.0 MCP 通过 stdio 提供 list_devices、inspect_screen、take_screenshot 与 run。AI host 需要预先注册 server 才会向当前 Agent 暴露这些工具。单独跑 CLI initialize/tools/list/list_devices 不代表 Agent 会话已接入。[官方 MCP 接入文档](https://docs.maestro.dev/get-started/maestro-mcp)

1. Maestro 已在用户级 Codex 注册。本地 server 配置不需要重复写入或提交。确认当前交互式 Agent 工具目录确实可见 list_devices、inspect_screen、take_screenshot 和 run。注册状态不能代替当前会话工具可用状态。
2. 使用可显示并完成宿主交互审批的 Agent 会话。`codex exec` 不能显示 interactive approval，不能用它尝试真机写动作，也不能永久把真机 MCP 改为自动批准。若当前运行窗口无法批准，记录为宿主交互门禁未满足并停止设备操作。
3. Gate 1 游客 smoke 通过后，给 Agent 一个专用空白 AVD。目标仅为游客打开关注、进入登录页、关闭后返回，不输入账号、不发写请求。
4. Agent 先 list_devices，选择一个真实 device_id。每次操作前后用 inspect_screen 读取最新无障碍树。只有树无法表达状态时才截图。selector 必须来自实际页面，不生成虚构文案。
5. 用 MCP run 执行小步点击和有界页面断言。页面变化后重新观察。PoC 操作轨迹、工具名、设备别名、断言、耗时和截图存私有 artifacts。模型用量若 host 不提供则写 unavailable。
6. 结束 MCP host/session，确认该设备释放，再用 Maestro CLI 回放相同游客 YAML。记录 Agent 与 CLI 的分开结果。同一设备任何时候只由一个 runner 控制。
7. 仅在发现具体现有无障碍语义无法完成的步骤时，评估 Midscene 视觉对照。沿用同一场景，不让两个执行器并发控制设备。

若 Gate 0/1 被阻塞，先完成 AI host 的本地配置说明和 MCP tools/list 协议证据，但明确 AI 没有操作设备。

## Gate 3：前台双账号消息

1. API probe 已通过。若 AutoTest adapter 或产品兼容基线没有变化，不重复它。若变化，先从 docs/ANDROID_VALIDATION.md 的专用空库步骤复核。
2. 使用 AutoTest adapters/tennis_backend/mobile_message_fixture.py，禁止调用产品旧 fixture 入口。使用专用本机空 PostgreSQL 库、私有 TENNIS_MOBILE_TEST_DSN、TENNIS_API_ENV=development。确认 /health 为 development/database=ok。
3. 启动新 fixture，私下读取其 fixture 路径和合成账号。凭据不能写进 flow、repo、MCP 持久对话或普通 log。
4. 在两台不同 serial 上运行 python scripts/run-android-message.py --app-repo "$APP_REPO" "$FIXTURE_FILE" --a "$ANDROID_SERIAL_A" --b "$ANDROID_SERIAL_B"。
5. 流程按 B 就绪、A 真实 UI 发一次唯一 run_id 消息、B 前台接收、只读 verifier 顺序执行。失败不自动重发。
6. UI 发送/接收截图和 JUnit、API/数据库唯一记录分别提供证据。client ID 前缀只是约定检查，不能代替 UI 证据。
7. 停止 fixture，确认输出 Teardown verified，并独立查询 schema 与临时目录已清理。

## Gate 4：后台恢复

只在 Gate 3 通过且清理成功后执行。启动新 fixture 和新 run_id，复用相同 APK。

1. 用 --background --foreground-evidence 指向已通过的前台产物目录。
2. B 打开聊天，转后台；A UI 发一条新 run 消息；B 返回并检查正文；verifier 确认唯一数据库记录。
3. flow 的 stopApp:false 表示 Maestro 不主动停止 App。若报告同一进程恢复，要比较后台前后真实 PID 和进程状态。PID 改变或被 OS 回收归类为重新启动恢复。
4. 只报告可观测的页面恢复。没有传输诊断时不声称由 WebSocket/REST 触发，APNs/FCM 尚未实现。
5. 新 fixture 结束后独立核对 schema 与临时目录清理。

## 交付

在 docs/ANDROID_VALIDATION.md 增量更新结果，分开列出 AutoTest unit、产品基线检查、Maestro syntax、游客真实设备、AI MCP 工具是否被 Agent 实际调用、双端 UI、后端 verifier 和清理验证。记录两个 repo commit、build/hash、Android 版本、设备别名、run_id 和私有 artifact 路径。截图/树可能包含合成手机号，分享前脱敏。

只做真实证据支持的范围。任一设备条件缺失时完成其他独立检查并写明阻塞。已有 API probe、MCP stdio 握手和 check-syntax 不是 Android E2E 成功。
