# AI 自动化测试执行方案

## 目标与当前实现

目标是让 AI 根据自然语言任务读取真实 App 页面、操作控件、检查页面状态，并用独立业务查询核验重要操作。消息案例为 A 登录发消息，B 在另一设备收到相同正文，服务端只有一条正确归属的记录。

AutoTest 提供 Android 与 iOS Maestro 游客流程、共享导航步骤、双设备消息运行器、隔离 fixture、只读 verifier 和跨仓 API probe。本轮 AutoTest d64cbf6 / 产品 b6b157f 完成 iOS agent_cli_step 实时逐步导航：Agent 在最新页面观察后各选择关注页「去登录」和登录页「关闭登录」，两条后置断言通过；真实消息页拒绝同名登录控件且零点击。随后独立 fixed CLI 回放 1/1 通过。双账号消息 runner 的 finalize 证据读取和 timeout budget 加固通过 87 项全量单测。隔离 PostgreSQL 上私有练习 Activity API 以及 iOS/Android 消息 API/cleanup probe 实际通过。详情与证据按来源分列在 [iOS 验收记录](IOS_VALIDATION.md)。

## AI 如何操作 App

下一轮增设逐步 CLI 操作实验。当前 Agent 可以通过已获准的本地 Maestro CLI 读取实时页面、选择一次受控游客动作，再观察结果。每步由 Agent 在看到最新页面后选择，记录为 agent_cli_step。整段 YAML 回放记为 fixed_cli，宿主直接调用 Maestro MCP 记为 agent_mcp。三种方式分别验收。[实验设计和反例](RESEARCH_AND_NEXT_PHASE.md) · [下一轮执行提示语](../NEXT_PHASE_EXECUTION_PROMPT.md)

计划使用现有开发窗口中的 AI Agent，通过 Maestro CLI 自带 MCP 优先连接专用 iOS Simulator，Android AVD 条件满足后沿用同一任务。Agent 接收自然语言目标，调用 inspect_screen 读取最新无障碍页面树，结合 take_screenshot 查看界面，再通过 run 执行有界点击、输入、滚动、等待和断言。每次动作都遵循 fresh observation，工具不可见、设备未登记或审批不可用时不执行设备写操作。[AI MCP 执行规范](AI_MCP_RUNBOOK.md)记录 requestId、设备 owner、证据和 CLI 对照边界。[Maestro MCP 源码](https://github.com/mobile-dev-inc/Maestro/tree/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp)

Agent 在探索时从最新页面树取文案和控件 ID，每次变更页面后重新观察。成功操作路径沉淀为 AutoTest 中可审阅的 YAML，后续日常回归调用固定 flow。定位失败需要保留原失败结果，Agent 提出的修复先作为代码改动审查，再以新 run 验证。消息发送等写操作失败后先查询结果和本地尝试记录，避免自动重发。

Maestro MCP 是 stdio 服务，须由 AI host 注册后才是 Agent 的可调用工具。CLI initialize、tools/list 和 list_devices 只证明服务及协议可用，不能证明当前 AI host 已暴露工具，更不能证明 Agent 调用过设备。PoC 记录真实工具调用以及 device_id 的本地别名。

AI 的可交付结果包括新增场景、探索操作记录、候选 flow 和失败分析。自动判定通过需要显式 UI 断言及业务核验。消息数据库唯一性检查和 B 的认证历史查询可以独立发现乐观 UI、账号串用或重复写入。

## 工具选择

| 组件 | 本项目用途 | 当前状态与采用条件 |
| --- | --- | --- |
| Maestro CLI/YAML | 可访问树定位、模拟器操作、稳定流程回归、JUnit 与失败产物 | iOS Expo Go 游客回放通过，双端设备验收待执行 |
| Maestro MCP + AI Agent | 自然语言探索、页面观察、即时操作、候选 YAML 生成 | 下一阶段做单设备游客 PoC，记录完整工具调用与实际结果 |
| Python 编排与 backend adapter | A/B 串行阶段、fixture 边界、只读核验、产物与退出码 | 已迁入 AutoTest，导入指定产品 checkout 的业务模块 |
| Midscene | 截图视觉定位和自然语言操作的候选方案 | 官方项目提供视觉 Agent 和移动端能力，只有出现无法用可访问语义表达的具体场景时才做受控对照 |
| Appium / Appium MCP | 平台驱动、真机或特殊原生场景的候选方案 | 官方 MCP 能观察与操作 Android/iOS，出现明确设备能力缺口时再评估接入成本 |

Midscene 官方 README 说明其视觉模型操作、自然语言用例与报告能力，支持自选模型或兼容 endpoint。具体模型质量、截图成本、设备支持和敏感信息处理需用项目自己的场景测量，官方示例费用不作为预算承诺。[Midscene 官方仓库](https://github.com/web-infra-dev/midscene)

Appium MCP 官方 README 提供设备 session、截图、UI 交互和测试生成能力。引入后还需管理 Appium server/driver 生命周期。同一设备在任一时刻由一个执行器控制，Agent 探索和 CLI 回归之间显式释放执行器，记录 device_id。[Appium MCP](https://github.com/appium/appium-mcp)

公司本地 `kwai-mobile-mirror` GitLab checkout 提供了设备 owner、登记测试白名单、Agent 审批、只读业务真值和清理回读的参考。我们借鉴其边界设计，继续由 Maestro 执行固定 flow，未引入 Mobile Mirror 的 Appium provider 或运行时。调研来源、复用决策及下一阶段 gate 见[公司与开源方案调研](RESEARCH_AND_NEXT_PHASE.md)。

## 以消息为例的执行过程

1. AutoTest fixture 在专用本机 PostgreSQL 库中创建唯一 schema、A/B 合成账号和空会话。
2. Agent 的首次探索读取登录页和聊天页真实页面树，尝试完成游客入口与正常 UI 登录，生成候选 flow。
3. 已审阅的三段 flow 由 Python 串行驱动 B 就绪、A 发一次消息、B 等待正文。后续回归使用同样资产。
4. verifier 使用独立只读连接检查 sender、conversation、正文和唯一记录。客户端消息键仅作约定辅助检查。
5. 保存 AI 操作轨迹、flow、JUnit、截图、App build、两仓库版本与 run_id。失败归类为环境、定位、产品功能或夹具/断言问题，有证据才能确定原因。
6. 停止 fixture，独立确认 schema 已删除。前台稳定后使用新 run 验后台恢复。

后台恢复成功的结论限于页面恢复结果。若要确认 WebSocket、REST 或 OS Push 的参与，需要额外诊断。当前产品尚无 APNs/FCM 送达能力，验收条件以现有产品功能为准。

## 仓库与产品集成

AutoTest 维护测试行为与适配代码，产品 checkout 提供 App build、业务 API、认证与数据库 schema。运行器使用 --app-repo 显式读取产品配置，fixture 通过 Python 导入产品现有模块。接入产品新版本时先验证 UI 定位约定和接口差异，再更新 AutoTest 的兼容说明。

本轮迁移基于产品 b6b157f。产品侧仅需已存在的两个 testID 与有效构建配置，旧测试目录暂留为快照。后续产品 CI 或团队脚本可检出固定 AutoTest commit 并传入产品路径，确认本地流程可靠后再确定 CI 接口。

## 下一阶段实测项目

- 复用 iOS Expo Go 游客回放，观察登录页关闭前后及消息、我的游客拦截。取得可信应用 ID/构建后再验证独立 iOS 和 Android 入口。
- 在同一游客任务上执行一次 Agent + Maestro MCP PoC，记录页面观察、工具调用、耗时、模型调用量、误操作与最终断言，确认会话释放后 CLI 可以接管。
- 连续完成前台双账号消息，再执行独立后台恢复。成功率统计只计真实设备执行。

本轮核对 Maestro 2.14.0 MCP、公司 GitLab Mobile Mirror、Android/iOS 主站测试目录和公开的 Appium MCP、Detox、React Native testing、Midscene 资料。用户级 Codex 已注册 Maestro MCP，但当前 Agent 工具目录没有 Maestro。此前非交互 `codex exec` 的 list_devices 调用以 `interactive approval is unavailable in exec mode` 取消。Android SDK 36 工具和镜像已校验安装，license 尚未由用户接受，因此没有 AVD。Expo `applicationId`/APK 仍缺。KStack 和主站内部自动化接入文档均重定向公司 SSO，本轮没有读到正文。

游客创建场景的失败树能给出稳定语义（例如发布按钮使用完整 accessibilityLabel），因此这一轮不引入 Midscene。当前交互会话重新检查工具目录，仍无 list_devices、inspect_screen、take_screenshot 和 run。保存的页面树和截图均来自固定 CLI 回归，调用记录应标为 Agent 设备操作未执行。后续在能列出四个工具的会话上，从游客关注任务开始，并与 CLI 串行使用专用模拟器。
