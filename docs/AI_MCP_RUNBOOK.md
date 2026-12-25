# AI + Maestro MCP 执行规范

这份规范用于 AutoTest 的首次 AI 设备操作和后续受控探索。Maestro CLI 负责固定 YAML 回放，Maestro MCP 只在当前交互式 Agent 会话中执行已登记的游客任务。CLI 协议握手、工具列表或设备枚举不能替代 Agent 实际调用。

## Maestro 2.14.0 能力边界与对照实验

inspect_screen 返回紧凑页面树。run 接受 device_id 和 yaml、files、dir 三选一，还支持传入环境变量。首次 PoC 仅批准可核对的单步游客导航。下文的任务登记、观察有效期、请求去重均是 AutoTest 希望提供的约束，现阶段由操作者核对，原生 run 接口没有这些强制检查。MCP 会按设备缓存会话，单次调用返回后仍可能持有设备。交接前通过宿主结束对应会话并确认释放，无法确认时记录交接受阻。[观察](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp/tools/InspectScreenTool.kt) · [执行](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp/tools/RunTool.kt) · [会话](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp/McpMaestroSessionManager.kt)

### 2026-12-25 当前会话能力检查

本轮宿主实际调用了 Maestro MCP 的 `list_devices` 与 `inspect_screen`：连接设备为 Tennis-AutoTest-A（iOS 27.0），页面树成功读到已登录训练页、底部导航和创建入口。没有调用 `run`、`take_screenshot` 或任何写入动作，因此这次检查不构成 Agent MCP 业务验收。沙盒内 `simctl` 曾报告 CoreSimulatorService connection refused；随后在设备锁内以只读命令复核成功并确认该 UDID 为 Booted。Maestro CLI 环境默认 Java 11，而 Maestro 2.14.0 要求 JDK 17，未在错误环境启动写操作。

Activity UI stages are serial and stateful: `activity-prepare` → `activity-save-detail` → `activity-open-profile` → `activity-open-training` → `activity-delete`. The bottom `训练` tab is a mock dashboard in the current product; backend Activity evidence must come from the authenticated `我的` ProfileActivityRow and the independent verifier.

The later isolated Activity attempt kept the original failed JUnit when the prepare anchor was absent. Two subsequent MCP `inspect_screen` calls reported an unreachable device; a lock-held read-only `simctl` query later showed the simulator as Booted, but no write action was retried or promoted to a pass.

先用相同的脱敏页面树比较固定选择器和 AI 建议。对照组保留原始完整标签，实验组一次只改一个条件。分别记录唯一合法目标的命中数、应停止时的错误派发数、模型请求数与耗时，报告分母。页面文字只作定位数据。截图可解释遮罩，最终断言沿用预设目标。

| 样例 | 预期 |
| --- | --- |
| 完整标签唯一，目标启用 | 固定流程直接命中，零模型请求 |
| 已确认没有派发过动作，唯一游客导航目标改名 | 先只输出候选建议，保留原失败。后续单独评估一次建议、一次导航和固定后置断言，恢复成功记 recovered |
| 说明文案与按钮同前缀、两个可点击候选同名、禁用、空树、遮罩、审批后页面已变化 | 排除说明文案。无法确认唯一合法目标或观察失效时停止，零点击 |
| 发送、验证码、发布、上传或上一动作结果未知 | 停止模型恢复，沿用固定业务流程的只读诊断 |

自动恢复默认关闭。未来由受控入口将当前观察内的候选编号映射到预先登记的选择器，执行前重新核对页面、设备归属与预算。建议阶段不得转发模型任意 YAML。执行后旧观察作废。首次失败、建议、恢复和新一轮固定回放分别保留。

## 允许的首个任务

在一台专用 iOS Simulator 上，以游客身份完成以下步骤。

1. 打开本地网球 App，确认推荐页。
2. 进入关注，打开登录页，再关闭登录页。
3. 确认登录标题消失，关注登录提示和去登录按钮恢复。
4. 进入消息和我的，确认游客登录门槛。
5. 切回首页，打开创建菜单，进入网球日记，检查练习、比赛和课程，返回后取消，确认回到首页。

任务只允许观察、点击、等待和断言。不能输入手机号、验证码、账号、密码、消息正文或任意 API 参数。消息发送、双账号验证和媒体写入仍由固定 runner 与隔离 fixture 执行。

## 前置门禁

- 当前 Agent 工具目录必须同时出现 list_devices、inspect_screen、take_screenshot 和 run。只有 stdio initialize/tools/list 通过时，不得开始设备操作。
- 使用专用设备和可信构建。先核对项目 checkout、bundle ID、Metro/API origin、Simulator UDID 和设备状态。设备只能由一个 MCP 或 CLI 执行器占用。
- 使用交互式宿主完成每次写设备调用的审批。codex exec 无法展示交互审批时，记录为 host gate 未满足，不改成永久自动批准。
- MCP server 配置保存在仓库外。共享日志只能包含公开的流程名、设备别名、工具名和结果，不能包含 UDID、手机号、验证码、token、DSN 或完整页面敏感文本。

## 操作协议

每一步严格按 inspect_screen → 选择唯一节点 → run → inspect_screen 执行。每次操作后丢弃旧观察和候选编号。候选编号只在本次观察内有效，由 AutoTest 定义。按照 Mobile Mirror 的语义动作约束，节点缺失、状态不明、观察过期或页面有意外遮罩时停止动作并保存现场，不能按同名文本重新猜测或降级到坐标点击。

Agent transcript 每一行记录一个有界事件，至少包含：

    {"step":3,"tool":"inspect_screen","observation":"local-3","selector_source":"accessibility tree","expected":"登录网球账户 visible","result":"ok","duration_ms":842}

完整记录还应包含 request_id、run_id、任务版本、flow/catalog revision、设备别名、构建摘要、开始和结束时间、每次动作的结果、失败原因和证据文件相对路径。AutoTest 共享 manifest schema 位于 scripts/run_manifest.py，设备运行器在动作前创建 claimed 记录，UI 与业务 verifier 完成后记 verified，独立清理回读完成后才允许 finalize 为 passed。不要把宿主的 accepted 或 started 状态写成测试通过。Agent 结果依据前后观察和页面断言。固定回放另查 JUnit，涉及写入时另查业务 verifier。

## 幂等、取消和证据

计划由 AutoTest 为每个 AI run 生成新的 UUID request_id。相同 request_id 只能返回原执行记录，输入变化必须报冲突，不能隐式复跑。宿主崩溃、取消、设备断开或未知写入都归为 inconclusive，先释放设备并保留原日志，不能自动重放。

私有材料建议放在 artifacts/ios-run/ai-mcp/<request_id>/，目录权限为 0700。最少保存：

- manifest.json，记录任务版本、checkout SHA、构建摘要、平台和证据清单。
- transcript.jsonl，记录工具调用前后的安全摘要和断言。
- screenshots/，只保存必要的离散截图。
- junit.xml 或最终 CLI 回放结果。
- cleanup.json，记录设备释放和临时资源清理。

Agent 探索成功后，先保存候选步骤，再由人工审核选择器和断言，最后写入 Maestro YAML。固定 CLI 回放必须使用同一构建和同一场景。Agent 结果与 CLI 结果分开报告，只有两者都满足各自门禁时才把场景纳入回归。

## 与公司 Mobile Mirror 的复用边界

AutoTest 采用其已验证的登记目标、设备 owner、fresh observation、requestId 幂等、证据分级和独立 cleanup 思路。当前不移植 Mobile Mirror 的 Workbench、Appium provider 或第二套 runner。测试行为继续由 AutoTest 的 Maestro flow 和 runner 维护，MCP 只承担受控的 AI 探索入口。


## 本机锁与 Agent CLI 交接

2026-12-24 的实际设备结果：脚本化 Agent CLI 在 `Tennis-AutoTest-A` 上完成首页→关注→登录→关闭返回，run `dd41158f082e`、request `e0cbdd0f-8073-49ce-bb2e-4bf0847e11be`，3 次动作派发且 0 错误点击。该运行使用本机设备锁、fresh hierarchy 和页面后置断言，证据路径为 `artifacts/ios-run/agent-recovery.zvb52L/agent/`。当前交互宿主没有暴露 Maestro MCP 四个工具，故 Agent MCP 仍标记未运行，不能以 CLI 结果代替。

日记任务的决策输入必须包含当前 `request_id`、唯一 `observation_id`、`run_id`、设备和页面指纹；执行器把练习、比赛、课程三个候选全部交给决策方，取消登录前重新观察，取消后验证三类候选完整恢复。错选、过期 observation、错 request/device 或候选集合变化均失败并保留 transcript，不自动重选。

AutoTest 使用同一用户跨 checkout 的 flock，键为平台和设备；iOS UDID 统一大小写。受控入口从设备准备持有到最后一份证据写完。设备命令继承锁描述符，父进程被杀时仍在运行的命令继续持锁。最后一个持有者退出后内核解除锁；保留锁文件，PID 和时间戳只用于诊断，禁止按时间删锁。外部 Maestro MCP、裸 CLI 和人工操作不继承锁。操作前明确 owner，等待上一个操作和驱动结束，再从新观察开始；锁忙返回失败，不抢占。

Agent CLI 使用每次观察新建的 observation_id 绑定 request、设备和 page_fingerprint。决策失效零派发；动作前重读并比对语义指纹，已知 Expo Bottom Sheet 遮罩仅留证据。日记任务提交三个候选和目标，故意错选时按失败保存，不重选。替身测试、真实 Agent CLI 和真实 Agent MCP 必须分别登记。本轮会话没有暴露四个 Maestro MCP 工具，无调用，无 Agent MCP 设备验收。

页面指纹只由页面路由锚点、稳定导航地标、候选语义、路径与 enabled 状态构成。滚动 feed 的加载或网络错误文案变化不应使同页有效决策失效；若页面锚点或候选变化，仍须拒绝。首次 hierarchy 超时可以留截图并停止，但不得回放写动作来恢复结果。

Maestro CLI 的 --device 不能单独证明 XCTest listener 归属；Agent CLI 现在要求锁内只有一台 Booted Simulator，并在启动和每次动作前检查设备清单。Agent 启动门禁等待首页语义，并将 Expo Developer Menu 的 Bottom Sheet 视为 host overlay；没有可读关闭语义时零派发停止。
