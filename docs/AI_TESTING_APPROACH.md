# AI 自动化测试执行方案

## 目标与当前实现

目标是让 AI 根据自然语言任务读取真实 App 页面、操作控件、检查页面状态，并用独立业务查询核验重要操作。消息案例为 A 登录发消息，B 在另一设备收到相同正文，服务端只有一条正确归属的记录。

固定 Maestro CLI 已覆盖 iOS Expo Go 游客导航、私有练习保存及删除、B 前台接收 A 经 API 发送的消息。两条业务路径均有正常对照和真实进程中断。脚本化 Agent CLI 已完成关注、登录、关闭返回及三个日记类别的游客拦截评测。消息页同名登录入口触发零点击停止。日记三类别的固定 CLI 配对回放、MCP 业务操作和原生双设备收发待验收。[iOS 验收记录](IOS_VALIDATION.md)

## AI 如何操作 App

当前 Agent 可以通过已获准的本地 Maestro CLI 读取实时页面、选择一次受控游客动作，再观察结果。逐步操作记为 agent_cli_step，注明选择来自实时 Agent 还是脚本。整段 YAML 回放记为 fixed_cli，宿主直接调用 Maestro MCP 记为 agent_mcp。三种方式分别验收。[实验设计和反例](RESEARCH_AND_NEXT_PHASE.md) · [下一轮执行提示语](../NEXT_PHASE_EXECUTION_PROMPT.md)

计划使用现有开发窗口中的 AI Agent，通过 Maestro CLI 自带 MCP 优先连接专用 iOS Simulator，Android AVD 条件满足后沿用同一任务。Agent 接收自然语言目标，调用 inspect_screen 读取最新无障碍页面树，结合 take_screenshot 查看界面，再通过 run 执行有界点击、输入、滚动、等待和断言。每次动作都遵循 fresh observation，工具不可见、设备未登记或审批不可用时不执行设备写操作。[AI MCP 执行规范](AI_MCP_RUNBOOK.md)记录 requestId、设备 owner、证据和 CLI 对照边界。[Maestro MCP 源码](https://github.com/mobile-dev-inc/Maestro/tree/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp)

Agent 在探索时从最新页面树取文案和控件 ID，每次变更页面后重新观察。成功操作路径沉淀为 AutoTest 中可审阅的 YAML，后续日常回归调用固定 flow。定位失败需要保留原失败结果，Agent 提出的修复先作为代码改动审查，再以新 run 验证。消息发送等写操作失败后先查询结果和本地尝试记录，避免自动重发。

Maestro MCP 是 stdio 服务，须由 AI host 注册后才是 Agent 的可调用工具。CLI initialize、tools/list 和 list_devices 只证明服务及协议可用，不能证明当前 AI host 已暴露工具，更不能证明 Agent 调用过设备。PoC 记录真实工具调用以及 device_id 的本地别名。

AI 的可交付结果包括新增场景、探索操作记录、候选 flow 和失败分析。自动判定通过需要显式 UI 断言及业务核验。消息数据库唯一性检查和 B 的认证历史查询可以独立发现乐观 UI、账号串用或重复写入。

## 工具选择

| 组件 | 本项目用途 | 当前状态与采用条件 |
| --- | --- | --- |
| Maestro CLI/YAML | 可访问树定位、模拟器操作、稳定流程回归、JUnit 与失败产物 | iOS Expo Go 游客、Activity 与单端前台消息已有实测 |
| Maestro MCP + AI Agent | 自然语言探索、页面观察、即时操作、候选 YAML 生成 | 历史记录含设备枚举与只读观测。工具可用性按当次宿主实查，操作验收需真实调用与后置断言 |
| Python 编排与 backend adapter | A/B 串行阶段、fixture 边界、只读核验、产物与退出码 | 已迁入 AutoTest，导入指定产品 checkout 的业务模块 |
| Midscene | 截图视觉定位和自然语言操作的候选方案 | 官方项目提供视觉 Agent 和移动端能力，只有出现无法用可访问语义表达的具体场景时才做受控对照 |
| Appium / Appium MCP | 平台驱动、真机或特殊原生场景的候选方案 | 官方 MCP 能观察与操作 Android/iOS，出现明确设备能力缺口时再评估接入成本 |

Midscene 官方 README 说明其视觉模型操作、自然语言用例与报告能力，支持自选模型或兼容 endpoint。具体模型质量、截图成本、设备支持和敏感信息处理需用项目自己的场景测量，官方示例费用不作为预算承诺。[Midscene 官方仓库](https://github.com/web-infra-dev/midscene)

Appium MCP 官方 README 提供设备 session、截图、UI 交互和测试生成能力。引入后还需管理 Appium server/driver 生命周期。同一设备在任一时刻由一个执行器控制，Agent 探索和 CLI 回归之间显式释放执行器，记录 device_id。[Appium MCP](https://github.com/appium/appium-mcp)

公司本地 `kwai-mobile-mirror` GitLab checkout 提供了设备 owner、登记测试白名单、Agent 审批、只读业务真值和清理回读的参考。我们借鉴其边界设计，继续由 Maestro 执行固定 flow，未引入 Mobile Mirror 的 Appium provider 或运行时。调研来源、复用决策及下一阶段 gate 见[公司与开源方案调研](RESEARCH_AND_NEXT_PHASE.md)。

## 原生双设备消息的目标流程

当前单端实验用原始 client message ID 查询服务端，B 在真实模拟器接收，详见 [单端消息协议](RECOVERY_MESSAGE_RUNNER.md)。以下为取得可信原生构建后拟验证的双端路径。

1. AutoTest fixture 在专用本机 PostgreSQL 库中创建唯一 schema、A/B 合成账号和空会话。
2. Agent 的首次探索读取登录页和聊天页真实页面树，尝试完成游客入口与正常 UI 登录，生成候选 flow。
3. 已审阅的三段 flow 由 Python 串行驱动 B 就绪、A 发一次消息、B 等待正文。后续回归使用同样资产。
4. verifier 使用独立只读连接检查 sender、conversation、正文和唯一记录。客户端消息键仅作约定辅助检查。
5. 保存 AI 操作轨迹、flow、JUnit、截图、App build、两仓库版本与 run_id。失败归类为环境、定位、产品功能或夹具/断言问题，有证据才能确定原因。
6. 停止 fixture，独立确认 schema 已删除。前台稳定后使用新 run 验后台恢复。

后台恢复成功的结论限于页面恢复结果。若要确认 WebSocket、REST 或 OS Push 的参与，需要额外诊断。当前产品尚无 APNs/FCM 送达能力，验收条件以现有产品功能为准。

## 仓库与产品集成

AutoTest 维护测试行为与适配代码，产品 checkout 提供 App build、业务 API、认证与数据库 schema。运行器使用 --app-repo 显式读取产品配置，fixture 通过 Python 导入产品现有模块。接入产品新版本时先验证 UI 定位约定和接口差异，再更新 AutoTest 的兼容说明。

产品 `206b5e9` 的已用 testID 和菜单聚合问题见 [定位审查](ACCESSIBILITY_AUDIT.md)。新窗口先确认实际设备、锁和页面。工具目录、历史测试数量及旧版本构建信息均按对应运行记录查阅。任务 D 的游客回查由固定 Maestro CLI 导航，未使用 Agent。下一项沿用固定流程验证 [新收据正式消费与私有练习闭环](../NEXT_PHASE_EXECUTION_PROMPT.md)。
