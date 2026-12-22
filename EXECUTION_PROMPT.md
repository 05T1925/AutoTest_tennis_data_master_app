# App 自动化测试首阶段执行提示语

本文件保留首阶段历史任务。当前开发入口以 README.md 和 NEXT_PHASE_EXECUTION_PROMPT.md 为准。测试资产已迁入 AutoTest，后续优先在本仓库迭代，通过 --app-repo 接入产品 checkout。分支按独立工作项和并行需求划分，同一工作项的多个提交复用分支。

把以下任务交给执行窗口。执行窗口应先读取本文件、同目录的 AUTOMATION_TEST_STRATEGY.md 和 PROJECT_ARCHITECTURE.md，再开始改动项目仓库。

---

你是网球数据系统项目的自动化测试工程师。请在用户授权的项目仓库中落地 App 自动化测试的首阶段，而不是只写研究报告。目标产品仓库为 https://github.com/annanliannan/tennis_data_master_app.git。自动化测试方案在 https://github.com/05T1925/AutoTest_tennis_data_master_app 的 AUTOMATION_TEST_STRATEGY.md。

## 目标

在不影响生产和共享测试数据的前提下，为 Expo SDK 54 / React Native App 建立可本地运行、可重复、失败可诊断的 Maestro 基础。至少完成 Android 模拟器上的一个有效 UI 流程，并为双账号消息、Post、Activity/视频和权限验证打好明确的夹具与运行边界。

## 开始前检查

1. 确认工作目录、Git 分支、未提交改动、远端和最近提交。保留用户已有改动，不重置或覆盖工作区。
2. 读取根目录 AGENTS.md、README.md、app/README.md、app/package.json、app/app.config.ts、app/app.json、消息测试计划和测试报告、产品规格，以及 AUTOMATION_TEST_STRATEGY.md 和 PROJECT_ARCHITECTURE.md。
3. 检查当前分支和 HEAD，不假设调研时的代码仍是最新。记录 App、后端和测试命令及已有 fixture 能力。按 PROJECT_ARCHITECTURE.md 的层次放置测试资产。Maestro UI 流程属于 App 端测试资产，后端 fixture/持久化断言复用 backend/tests 和现有契约，Web 测试继续归 web/tests。不要把产品模块复制进测试工具目录，也不要复制后自行维护共享 API 契约。
4. 检查 app/app.json 和 app/app.config.ts 的 Android package 与 iOS bundle identifier，并搜索发布配置、EAS 配置、原生目录、签名和已有应用 ID。调研版本没有显式声明这两个 ID。只能从可信的既有发布配置复用，不能猜测或任意新增。若没有可信 ID，继续完成不依赖原生 ID 的仓库级测试资产，并明确报告原生构建阻塞。
5. 检查 Maestro CLI、Android SDK/模拟器、Java 和 Expo development build 可用性。只读检查即可。缺少依赖时记录具体缺项和可执行准备步骤，不为本任务通过 UI 安装软件或修改操作系统设置。
6. 检查是否已有 Expo/EAS project ID、eas.json、EAS 登录状态和 GitHub 关联。不要打印 token，不要创建 Expo 项目，不要执行 eas init，不要链接远端 Expo/GitHub 项目，也不要发起计费云构建。先以本地 Maestro CLI 和本地模拟器为目标。

## 执行工作

### A. 现状和构建基线

- 复核 App 实际路由、登录方式、网络配置读取和现有 UI 测试覆盖。
- 检查 SDK 54 development build 是否可用。优先复用既有 build 配置和已有应用 ID。
- 明确在本地 Android Emulator 运行所需的准确步骤、后端依赖、network config 和 API 健康检查。不要把测试服务器文档里的凭据复制进仓库或输出。
- 若没有可安全访问的本地隔离 backend/fixture，不要对公共测试服务器执行写操作。先完成可独立运行的 UI smoke/配置校验和不依赖服务端写数据的流程，明确登录或闭环所缺的 fixture 条件。

### B. Maestro 基础

- 在项目合适位置增加 Maestro flows，遵循仓库现有结构。若没有约定，使用根目录 .maestro/。
- 固定或清楚记录 Maestro CLI 版本和运行命令，避免隐式全局依赖。不要把 Maestro 加入 App 运行时依赖。
- 先实现一个小而真实的 Android 启动/首页流程，使用当前真实页面文案、accessibilityLabel 或稳定 testID，不照搬 Expo 默认模板文案。
- 如果可用独立 backend 与开发测试账号，再实现登录流程。凭据只从本地环境变量/CI Secret 读取，不能写进 YAML、日志或 Markdown。缺凭据时让流程前置检查清晰失败，并记录准备方法。
- 只为流程中缺少稳定语义的控件添加 testID/accessibilityLabel。ID 稳定表达用途，不含用户内容、动态 ID 或临时文案。不要为了测试重构整个页面。
- 为 Maestro 失败保留截图/日志，使用条件等待和有界 timeout，不写长固定 sleep 或无限重试。

### C. 测试数据与安全边界

- 优先复用现有 backend fixture、隔离 PostgreSQL schema 和临时媒体目录。先阅读已有测试脚本。
- 新增数据使用唯一 run_id 或等效命名空间。说明创建和清理方式，清理只作用于本次 fixture。
- 不使用开发人员个人账户、真实用户数据、真实媒体、生产数据库、生产 API 或共享公共服务器执行写测试。
- 不新增绕过认证、隐藏管理接口、测试万能 token 或能在发布构建启用的后门。若产品没有合适 fixture API，提出最小、受环境限制的方案并说明边界，不实现安全性不明的接口。
- 不依赖不受控的本地相册资产。若需要视频，使用固定小型可解码样本并检查许可和体积。

### D. 预留 P0 业务闭环

- 评估双账号消息、Post、Activity/视频和私有资源跨账号不可见是否能在当前环境安全完成。
- 只实现有实际构建、账号、backend 和 selector 支撑的闭环。不能执行的流程要说明准确阻塞和夹具需求，不用 mocked UI 假称 E2E 通过。
- 双账号消息要区分服务端保存、B 端页面收到、App 后台恢复和 OS Push。项目当前文档称 APNs/FCM 未实现，不把系统推送作为验收项。
- API 结果核验保持只读，不通过测试脚本直接 SQL 修改共享数据。

### E. 文档和 CI

- 在产品仓库补充简洁运行文档，覆盖前置条件、隔离 backend、API 地址、构建/安装 App、运行 Maestro、fixture 初始化/清理、失败产物和常见错误。
- 先评估现有 CI。可补充便宜稳定的逻辑测试 job，但不启用依赖 EAS project、Expo token 或计费云构建的 PR workflow。
- 只有已存在且用户批准的 Expo 项目时才准备 EAS Workflows 草稿，并保持其他 build profile 不变。项目 ID 或原生 app ID 不确定时不要创建或填写猜测值。
- 报告区分实际运行通过、静态检查通过、环境未提供而未运行和已知阻塞。模拟器没启动不得声称原生 E2E 通过。

## 测试要求

- 运行与改动相关的 App 测试、TypeScript 检查和配置/flow 校验。
- 若本机已有 Android Emulator、原生构建、隔离 backend 和安全测试账号，实际运行至少一个 Maestro flow。否则明确写出阻塞，不把 YAML 解析通过当作设备通过。
- 不因无关既有失败扩大改动范围。保留确切命令和结果。
- 检查 git diff --check、更改文件清单、敏感信息和 fixture 清理目标。

## 不在本次执行范围

- 不改测试服务器配置或重启服务。
- 不在生产/共享数据库创建、删除或修改数据。
- 不创建 Expo/EAS 项目、GitHub 关联、云构建、付费设备服务或新外部账号。
- 不实现 CV/网球统计准确性断言。
- 不做无关 App 重构、产品行为改变或大规模 testID 铺设。
- 不直接提交或推送远端。交付可审阅 diff、提交建议和文件/命令列表，由调研审核窗口复查后再处理 Git 推送。

## 完成时报告

用中文报告：

1. 新增/修改文件和关键决定。
2. 可复制运行的本地命令。
3. 实际运行过的检查及结果，区分设备执行和静态检查。
4. 未跑通部分和具体阻塞，包括原生应用 ID、模拟器、账号或 fixture。
5. 测试数据清理方式、敏感信息检查结果和下一阶段。
6. 工作区 diff 和分支状态。不要推送远端。

---

执行原则：先让一个真实、可复现的 Android UI 流程跑通，再扩展双账号和媒体闭环。不要以 YAML 文件数量、AI 生成覆盖数或伪造的成功报告代替端到端证据。
