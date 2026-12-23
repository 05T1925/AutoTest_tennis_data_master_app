# 下一阶段执行提示语 · iOS 游客 AI 实操与消息测试接入

你在 AutoTest main 继续工作，目标是让 Agent 在专用 iOS Simulator 上读页面、点控件、验证功能结果，再由固定 Maestro flow 独立回放。按 AGENTS.md 小步迭代，完成可执行项后以 05T1925 <188855832+05T1925@users.noreply.github.com> 作为 author 和 committer 提交并正常推送 main，核对远端 SHA。测试资产优先放在 AutoTest，保留已有工作区改动。产品 checkout 路径通过 APP_REPO 显式指定。

先读 [iOS 实测及准备命令](docs/IOS_VALIDATION.md)、[研究记录](docs/RESEARCH_AND_NEXT_PHASE.md)、[AI 方案](docs/AI_TESTING_APPROACH.md)、[AI MCP 执行规范](docs/AI_MCP_RUNBOOK.md)、README 和 PROJECT_ARCHITECTURE。核对两仓 HEAD、工作区、origin/main。产品兼容基线 b6b157f，AutoTest 起点为 82561b8，开始后取实际 HEAD。关注功能操作和权限，排除推荐内容准确率、画面美观与模型预测质量。

## Gate 0 · 独立检查

1. 运行 .venv/bin/python -m unittest discover -s tests -v、PYTHONPYCACHEPREFIX=/tmp/tennis-autotest-pycache .venv/bin/python -m py_compile scripts/*.py adapters/tennis_backend/*.py、三个 Python 入口 --help、两份 Bash -n、node --check scripts/ios-target.cjs、git diff --check。用 JDK 17 和 Maestro 2.14.0 跑 check-syntax maestro/*.yaml maestro/message/*.yaml。当前基线为 31 项单测、11 个 YAML，按实际数量报告。
2. 产品基线有 76 项 App Node、8 项网络配置、TypeScript 检查。消息静态脚本 21/22，message_send_resilience_static.py 的 async-storage 字符串断言失败。变更相关路径时核实契约。
3. API 探针旧 run_id=6825403a598b 只证明后端。若两仓相关代码无变化，沿用已有记录。当前 Agent 工具目录需现场重查。

## Gate 1 · 先用 iOS，独立推进

1. 按 iOS 实测文档复用 Tennis-AutoTest-Guest 的完整 UDID，确认专用设备、SDK 54 对应 Expo Go、同一 checkout 的本地 Metro 和网络配置。以 --no-dev --minify 启动，运行 bash scripts/run-ios-smoke.sh "$APP_REPO" --expo-go 8003。检查 target.txt、JUnit、步骤和截图。Expo Go 宿主 ID 仅供宿主入口。若首次引导遮挡，结合失败截图和树定位，首次与再次运行分开留证。
2. 对有可信 ios.bundleIdentifier 和来源可核验的 Simulator .app 的版本，核对构建、摘要、网络、安装身份，再跑省略 --expo-go 的原生入口。独立报告冷启动。Android 许可和包名只影响 Android。
3. 有余力时扩展游客「打开创建菜单 → 查看可选操作 → 取消 → 回到原 tab」，核对 app/app/create.tsx 并实读页面树。先覆盖取消和登录拦截，再规划合成视频的 Activity、Post、跨账号可见性与删除。

## Gate 2 · 交给交互式 Agent 的任务

> 在已完成游客 smoke 的同一专用 iOS 模拟器上，打开本地网球项目。作为游客从推荐切到关注，进入登录页，再关闭。确认登录标题消失且游客提示、去登录按钮恢复。进入消息和我的，逐页确认登录门槛。只做导航，不输入账号、验证码或发送内容。

1. 按 AI MCP 执行规范确认当前会话 Maestro MCP 的 list_devices、inspect_screen、take_screenshot 和 run 均可用，遵循宿主交互审批。CLI 结束后再交接同一台设备。当前会话缺工具或无法审批时，记录实际状态，继续固定回归和下一节适配。
2. list_devices 精确匹配目标。每个动作前先 inspect_screen，确认目标唯一且可用。树与遮罩可能冲突，必要时截图。一次只操作一个控件，转场后重新读树并验证目标页面。树空、多个候选或意外弹窗时保留现场；最多重新观察两次，不盲点坐标。
3. 私有记录包含步骤、前后观察、选择器来源、设备别名、耗时、动作及断言。结束会话释放设备，再用同一 CLI 入口回放。分别记录 Agent 与 CLI 结果、重试数和差异。无 MCP 时可做 AI 阅读 CLI 页面树的辅助分析，标明执行工具。

## iOS 消息适配与 Android 独立路径

1. 先为 adapters/tennis_backend/mobile_message_fixture.py、probe_message_api.py 设计显式平台参数，默认兼容 Android。两份配置必须同端口、同 origin，后端固定 127.0.0.1。iOS 仅允许相同端口的本机回环地址。增加正反例后，在专用空库各自运行 probe，独立核验清理。禁止把旧 Android 探针当作 iOS 测试。
2. 将现有双端编排中的顺序、唯一发送、核验和前台证据复用到 iOS。要求两台不同专用 UDID、可用且 Booted、相同原生构建摘要、登录隔离。审阅 open-empty-chat.yaml 的 launchApp、clearState 和键盘行为。Expo Go 不能直接使用这套清状态登录 flow。先用替身验证错误设备、版本不一致及失败不重发。
3. Android 独立按 [Android 验收](docs/ANDROID_VALIDATION.md) 复核 SDK 36、用户的镜像许可决定、可信 applicationId 与 APK 来源和签名。用户自行审阅许可。条件满足才创建专用 A/B AVD，并按 README 设置 10.0.2.2、同 APK、显式 serial，先做游客 smoke。以下命令对应 Android 现有入口。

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

更新对应平台验收记录。报告两仓 SHA、设备别名和系统版本、构建身份或宿主版本、接口环境、JUnit/截图、MCP 实际调用、双端 UI、唯一消息 verifier、清理及阻塞项。原始 UDID、账号、页面树、DSN、截图及公司内部材料留在私有目录。停止本轮启动的进程和设备。给出提交链接、远端核对结果和下一步。
