# 公司与开源移动端自动化测试调研

## 调研范围与可访问性

本轮读取了本机公司 GitLab checkout `kwai-mobile-mirror`，当前 checkout 为 `feat/run-failure-followups`，HEAD `60401be`。参考项目文档、规格、架构决策和测试夹具实现。主要来源包括 `README.zh-CN.md`、`docs/capabilities.md`、`docs/adoption-guide.md`、`docs/mcp-hosts.md`、`docs/agent-test-run-control.md`、`docs/business-test-fixture.md`，以及 ADR 0011、0012。该 checkout 是工程参考，项目版本与其测试结论只适用于该仓库声明的环境和场景。

用户提供的 KStack 文档 URL 在当前网络请求中重定向到公司 SSO，当前会话没有可用的 KStack 或企业文档连接器，未能读取正文。没有把文档标题或 URL 推断成技术结论，也没有在仓库记录任何认证材料。后续窗口若具备已登录文档访问，可先核对该文档的实际产品名、版本、权限模型和引用范围，再决定是否补充。

本机可检查到的公司代码参考以 `kwai-mobile-mirror` 为主。本轮没有公司 GitLab 全项目搜索索引，无法证明已枚举用户有权限访问的所有项目。以下是对已读取仓库的具体研究，不代表公司全部测试系统的完整目录。

公开上游参考使用正式项目与文档：

- [Maestro CLI 2.14.0 源码与 MCP](https://github.com/mobile-dev-inc/Maestro/tree/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp) 和 [MCP 使用文档](https://docs.maestro.dev/get-started/maestro-mcp)。这是本项目当前计划中的 Android/iOS UI 执行器和 Agent 工具协议。
- [Appium](https://github.com/appium/appium) 与 [Appium MCP](https://github.com/appium/appium-mcp)。适合作为跨平台驱动生态对照，只有 Maestro 有明确原生能力缺口时才进入实测。
- [Detox](https://github.com/wix/Detox) 和 [React Native 测试文档](https://reactnative.dev/docs/testing-overview)。适合作为 React Native 深度同步、组件行为及原生集成问题的对照。现有逻辑、API 与 Maestro 分层可以先覆盖当前目标。
- [Midscene](https://github.com/web-infra-dev/midscene)。适合作为无障碍树无法表达具体场景时的视觉定位对照，不自动成为第二个默认 runner。

这些公开项目没有被拷贝进 AutoTest。当前工作区可以执行静态和单元测试，但未因本次调研下载或运行新的公开项目。

## Mobile Mirror 的可借鉴设计

Mobile Mirror 把固定 YAML 回归、Agent 入口、设备控制和业务真值放在清晰边界内。Agent 只可启动明确登记且通过项目、设备、App 和材料白名单的流程，运行结果由既有工作台判定；MCP/Agent 不能直接提交任意 YAML 或代码。对网球 App 当前阶段，安全而有用的简化形式是 Agent 先在游客场景探索，再把候选操作整理为 AutoTest flow，经评审后由固定 runner 重放。消息等业务写操作先继续通过显式 AutoTest runner 与测试 fixture 执行，暂不把它们开放为任意 Agent 写操作。

| Mobile Mirror 设计 | AutoTest 当前已有对应做法 | 下一阶段处理 |
| --- | --- | --- |
| 同一设备需要明确控制 owner | 双设备 runner 串行按 A/B 阶段执行，ADB/Maestro 命令指定 serial | 保留每台设备单执行器规则，补 MCP/CLI 交接的实际释放和占用证据 |
| Agent 只运行受限、登记的测试目标 | Flow 是仓库版本控制的 Maestro YAML，runner 只接受项目入口与 fixture 参数 | Agent PoC 只允许游客只读探索；候选 flow 审核后进入回归 |
| 接受请求与测试通过是不同状态 | API probe、Maestro syntax、UI JUnit、只读 DB verifier 分开记录 | 报告继续分开列 UI、业务核验、evidence 与清理状态 |
| 写请求幂等和失败后不隐式重放 | 消息发送失败保留尝试记录，runner 不自动重发 | Agent 不在发送结果未知时重复点击；先查询唯一 run_id 对应状态 |
| verifier 与 cleanup 需要独立结果 | PostgreSQL verifier 只读查询，fixture 停止后独立检查 schema 和临时文件 | 继续保留 API/DB 只读证据和 teardown 回读，不用 UI 提示代替 |
| MCP 证据和设备输入有范围 | 本项目 Maestro MCP 采用真实 Agent 工具调用门槛和私有产物 | 首个 PoC 不输入凭据；消息账号仅由 fixture 私有文件供 runner 使用，不送入模型提示 |
| Mock、设备和模型结论分级 | 本项目已有 unit、API、flow syntax 和设备验收分层 | 按实际来源记录每个阶段，Mock/协议通过不升级为设备通过 |

### 暂不复用的部分

Mobile Mirror 使用 Appium/MirrorService、自有工作台、Agent 工具和证据存储。AutoTest 已选择 Maestro YAML，产品接入仍处于首个设备执行前。迁移整套 Appium provider、Viewer、运行历史数据库、MCP 工具注册框架或双槽调度，会引入第二套设备 owner 和新的运维面。没有出现明确能力缺口前，不移植该实现。

Mobile Mirror 的通用报告、证据 hash、套件 journal 和跨次对照也远超当前首个游客/Messages gate。当前只需要记录 Maestro 现有 JUnit/debug/screenshots、build/hash、设备代号、run_id、verifier 和 teardown 回读。若后续需要多人共享历史报告，再基于真实用法补不可变证据清单与脱敏流程。

## 对 AutoTest 路线的调整

1. 继续以 Maestro 2.14.0 做固定 UI 流程，不因为公司仓库也使用 Appium 就切换引擎。明确 Appium、Detox 和 Midscene 的触发条件，发生具体能力缺口后做同场景、同构建、同设备对照。
2. AI PoC 必须先验证当前交互 Agent 的工具目录确实包含 Maestro，并通过宿主正常交互式审批调用。`codex exec` 中的 `interactive approval is unavailable in exec mode` 是非交互审批阻断。不能通过跳过审批、永久改成自动批准或把协议探针计作设备操作来绕过。
3. PoC 仅允许本地游客页面观察和导航。消息流程写入后端，仍由固定 runner 执行。Agent 不获得数据库凭据、fixture 文件内容或自由调用 API 的能力。
4. 用当前 fixture 为前台消息做两台设备正向 UI 检查与独立只读 verifier。先验证 B 登录和空会话，再由 A 发一个唯一 run_id，B 确认正文，之后确认仅一条服务端记录及清理完成。后台恢复用新 fixture/new run_id，与前台结果分别报告。
5. 产品方先确定 Expo 正式 Android applicationId、构建配置或可核验来源的 debug APK。Android SDK 下载恢复后才准备设备。最初游客 PoC 可使用一台模拟器；双账号场景才需要两台。安装包的 build origin、内部包名、签名与 API origin 都要留下证据。
6. 现有 AutoTest 13 项和产品 App 76 项测试可先做静态基线。产品消息静态检查的 async-storage 断言失败继续标为基线缺口，不扩成无关产品代码修改。

## 下一阶段执行出口

| 阶段 | 进入条件 | 通过证据 | 失败或阻塞时的状态 |
| --- | --- | --- | --- |
| 环境复核 | AutoTest main、产品 checkout 与工具版本可读取 | 版本、工作区状态、flow syntax 和回归记录 | 只记录阻塞，沿用已有后端 probe，不重复无变化的写测试 |
| 构建身份与 Android | 产品方提供 applicationId/配置或来源可信 APK，Android SDK 与 AVD 可用 | APK 内部 ID、来源、签名、SHA-256、Android/serial | 不猜包名、不使用竞赛 Capacitor ID；停在该 gate |
| 游客固定流程 | 已装可信 APK 的单台专用 AVD | Maestro JUnit、步骤日志和实际截图 | 保留首个失败和产物，再决定有界复跑 |
| Agent + Maestro PoC | 交互会话公开工具，宿主审批已生效，游客 smoke 通过 | Agent 真实调用 inspect/run、实际页面断言，退出后 CLI 能接管 | 若 MCP 审批不能在该会话交互完成则标未执行，不降级成 CLI 冒充 AI |
| 双设备前台消息 | 同 APK 安装在 A/B、fixture health 正常 | 两端 UI 证据、A/B 身份、唯一 DB 记录、teardown 回读 | 发送结果不明时查询，不自动重发；隔离异常 fixture |
| 后台恢复 | 前台 gate 与清理均通过 | 新 run_id 页面恢复、独立 DB 记录及新 fixture 清理 | 只按观测报告页面恢复，不推断 APNs/FCM 或未收集到的传输方式 |

运行顺序、命令和产品交接问题以 [NEXT_PHASE_EXECUTION_PROMPT.md](../NEXT_PHASE_EXECUTION_PROMPT.md) 为执行入口。验收记录继续放在 [ANDROID_VALIDATION.md](ANDROID_VALIDATION.md)。

## 来源定位

- 公司 GitLab `kwai-mobile-mirror`：[`agent-test-run-control.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/agent-test-run-control.md)（登记测试、requestId 幂等、证据授权）；[`business-test-fixture.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/business-test-fixture.md)（合成业务、只读验证与按 ID 清理）；[`mcp-hosts.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/mcp-hosts.md)（Codex 审批及非交互调用限制）；[`adoption-guide.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/adoption-guide.md)（Mock、固定 YAML、业务真值分级）；[ADR 0011](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/decisions/0011-plugin-friendly-application-runtime.md)、[ADR 0012](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/decisions/0012-evidence-consumer-and-executor-boundaries.md)（设备 runtime、执行消息和证据引用边界）。
- 公开项目：Maestro、Appium、Appium MCP、Detox、React Native testing、Midscene，详见本节上方链接。
- 公司 KStack 文档：链接要求公司 SSO；当前无可读取的正文，不列为已核验技术来源。
