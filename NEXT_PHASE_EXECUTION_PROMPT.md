# 下一阶段执行提示语

在 AutoTest_tennis_data_master_app 仓库继续开发，读取 AGENTS.md、README.md、PROJECT_ARCHITECTURE.md、AUTOMATION_TEST_STRATEGY.md 和 docs/AI_TESTING_APPROACH.md。目标是验证跨仓接入并完成首个真实 AI 设备操作 PoC，随后执行现有 Android 回归。所有测试资产优先在 AutoTest 迭代。

## 工作方式与基线

- 沿用 AutoTest 当前 main，在小步改动验证后正常 commit/push。只有独立功能、并行开发或需隔离评审时建分支，同一工作项的多个提交复用分支。
- 产品兼容基线为 codex/app-android-message-flows 的 b6b157f，包含 login-verification-code 和 player-messages-tab 两处定位支持。检查指定产品 checkout 的实际 HEAD，不自动切换或覆盖用户工作。
- AutoTest 已有 maestro/ 下七个 flow、scripts/ 下游客及双设备运行器、adapters/tennis_backend/ 下 mobile fixture，以及 tests/ 下十一项编排回归检查。
- 产品阶段已有 Maestro 2.14.0 七个 flow 语法通过记录和本地 PostgreSQL/API 验证。迁移后的设备与数据库集成尚需实测。Android 游客启动、前台消息和后台恢复均未运行。
- 产品 app.json/app.config.ts 和已检查发布分支中未找到可信 Android package。之前本机 SDK 只有 API 30，缺 Emulator/API 36 镜像和连接设备。开始前重新检查实际工具状态。
- 当前 AI 操作方案为现有 Agent 经 Maestro MCP 观察页面并执行操作，成功路径固化为 YAML。模型 endpoint 和 MCP 客户端配置待确认，不能宣称已接入。

## 1. 先验证两仓库接入

1. 检查 AutoTest 和产品 checkout 的 HEAD、远端及工作区。设置 APP_REPO，使用 AutoTest README 的命令，所有产物写 artifacts/。
2. 安装或复用 Python 3.11+ 独立环境，按产品 backend/requirements.txt 安装依赖。运行十一项 unittest、两个 Python 入口的 --help、Python 编译、Bash 语法和 git diff --check。
3. 使用专用本机 PostgreSQL 和空库、开发环境、私有 TENNIS_MOBILE_TEST_DSN 启动 AutoTest adapter。它从 --app-repo 导入产品 API/helper。禁止改用产品旧 fixture 入口来掩盖迁移问题。
4. 本轮独立运行一个后端 probe，验证空会话 verify 失败、匿名 API 401、A API 发一次消息、B 认证 API 读取、只读 verify 成功、SIGTERM 清理与 schema 独立回读。报告标记为后端集成验证。
5. 核对 App 临时网络配置与产品 config/network.json 的 backend host/port、public.apiBaseUrl 一致。产品后端目前固定读取其 config/network.json，优先隔离 checkout 并保留原文件。
6. 若出现适配问题只修改 AutoTest adapter/runner。业务缺陷需要产品修改时记录最小 diff 与对应测试，先解释产品侧影响。

## 2. 准备可信 Android 环境

1. 检查 JDK 17、Maestro 2.14.0、Android SDK/Emulator、API 36 系统镜像和两台专用 AVD。已知缺工具时可使用官方可核验发布物准备用户态工具与专用 AVD，记录版本和下载校验，不调用公司私有预制镜像。
2. 搜索已有构建/发布证据取得 applicationId。没有可信 ID 时准确报告这一项需要产品方决定，继续完成工具与适配检查。不得从仓库名猜测并写进产品发布配置。
3. 从可信配置构建可安装 debug APK，保持 App 和 Metro 使用相同临时 API 配置，将相同 APK 安装到两台 AVD。任何 adb 或 Maestro 命令显式指定 serial。
4. 从 AutoTest 运行七个 flow 的官方 CLI check-syntax，随后执行游客 smoke。保留 JUnit/debug/截图与准确版本。

## 3. 单设备 AI Agent + Maestro MCP PoC

1. 查阅固定 2.14.0 版本的官方 MCP 启动与工具文档。复用当前执行窗口已可用的 AI，不创建新外部账号或猜 API key。
2. 目标任务为“游客打开关注页、进入登录页、关闭并返回”。只操作专用模拟器上的本地 App。
3. 显式连接该 device_id，先 inspect_screen 读取页面树，必要时 take_screenshot，再用 run 进行有界 tap/input/wait/assert。页面变化后重新观察，selector 来自实际页面树。
4. 不同时运行 MCP 和 CLI 控制同一设备。PoC 结束释放 MCP 对该设备的执行上下文，再用 CLI 回放相同游客 flow。
5. 保留脱敏工具调用记录、观察、动作、断言结果、耗时和实际可获得的模型调用量。模型服务或设备不可用时标为未运行，不能用人工写 YAML 的结果冒充 AI 设备操作。
6. 只在观察证实存在具体视觉定位缺口时，新增一个同目标的 Midscene 对照实验。沿用相同设备、build、目标和验收标准，记录耗时、定位成功率、误操作与成本，避免同时引入多个执行器。

## 4. 真实双账号消息回归

1. 新启动独立 fixture。使用 AutoTest scripts/run-android-message.py --app-repo 指定产品路径，传入两台不同 serial。运行器检查 APK 哈希和 API 配置。
2. 前台分段 B 就绪、A 发送、B 接收，A UI 只发 mobile-e2e-<run_id> 一次。自动调用本仓库 verifier，核验 sender、conversation、完整正文、成员与唯一记录。
3. 客户端消息键前缀只作约定检查。实际 UI 发送和 B 收到必须有两端操作/截图/JUnit 证据，数据库唯一记录单独核验。
4. 停止 fixture 并核对 schema 和临时文件确实清理。result.json 当前表示 UI/DB gate，清理需独立记录，不能从 passed 字段推断。
5. 前台稳定且清理确认后用新 fixture 验后台恢复。同一 build、不同 run_id，恢复 B 使用 stopApp:false。若要声明保留原进程，额外记录并比对后台前后 PID，记录 Android 实际进程状态；若进程被 OS 回收则归为重启恢复。
6. UI 恢复后按唯一正文和 DB 核验。没有传输诊断时只报告功能恢复结果，APNs/FCM 尚未实现。

## 5. 验收与交付

- 分开报告运行器 unit test、Maestro syntax、跨仓后端 probe、游客设备回归、AI MCP 设备操作、双端前台和后台恢复。
- 两仓库 commit、产品 build、Android OS、设备别名、run_id、截图/日志/JUnit 和清理结果必须可追踪。截图/层级树可能含合成凭据，私有产物分享前脱敏。
- 敏感输入仅从私有环境与临时文件传入，不进 Git。测试只使用专用本机数据与模拟器。
- 本阶段不扩大到 Post、视频、教练业务或云 CI。完成前台设备 gate 后再决定下一业务场景。
- 用 GitHub 账号 05T1925 的 noreply 身份提交 AutoTest 当前分支并正常 push，提供可点击 commit 链接。产品仅在必要时追加最小 testID/缺陷改动，并按工作项统一处理。

若原生 ID 或设备阻塞，完成可以独立验证的适配和工具工作，准确列出阻塞与已完成产物。已有后端 probe、CLI syntax 或 unit test 不计作 Android UI 通过。
