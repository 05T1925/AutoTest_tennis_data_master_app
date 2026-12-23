# AI + Maestro MCP 执行规范

这份规范用于 AutoTest 的首次 AI 设备操作和后续受控探索。Maestro CLI 负责固定 YAML 回放，Maestro MCP 只在当前交互式 Agent 会话中执行已登记的游客任务。CLI 协议握手、工具列表或设备枚举不能替代 Agent 实际调用。

## 允许的首个任务

在一台专用 iOS Simulator 上，以游客身份完成以下步骤。

1. 打开本地网球 App，确认推荐页。
2. 进入关注，打开登录页，再关闭登录页。
3. 确认登录标题消失，关注登录提示和去登录按钮恢复。
4. 进入消息和我的，确认游客登录门槛。
5. 打开创建菜单，查看选项后取消，确认回到原 tab。

任务只允许观察、点击、等待和断言。不能输入手机号、验证码、账号、密码、消息正文或任意 API 参数。消息发送、双账号验证和媒体写入仍由固定 runner 与隔离 fixture 执行。

## 前置门禁

- 当前 Agent 工具目录必须同时出现 list_devices、inspect_screen、take_screenshot 和 run。只有 stdio initialize/tools/list 通过时，不得开始设备操作。
- 使用专用设备和可信构建。先核对项目 checkout、bundle ID、Metro/API origin、Simulator UDID 和设备状态。设备只能由一个 MCP 或 CLI 执行器占用。
- 使用交互式宿主完成每次写设备调用的审批。codex exec 无法展示交互审批时，记录为 host gate 未满足，不改成永久自动批准。
- MCP server 配置保存在仓库外。共享日志只能包含公开的流程名、设备别名、工具名和结果，不能包含 UDID、手机号、验证码、token、DSN 或完整页面敏感文本。

## 操作协议

每一步严格按 inspect_screen → 选择唯一节点 → run → inspect_screen 执行。页面变化后旧 observation、nodeId 或截图坐标不能继续使用。按照 Mobile Mirror 的语义动作约束，节点缺失、状态不明、观察过期或页面有意外遮罩时停止动作并保存现场，不能按同名文本重新猜测或降级到坐标点击。

Agent transcript 每一行记录一个有界事件，至少包含：

    {"step":3,"tool":"inspect_screen","observation":"local-3","selector_source":"accessibility tree","expected":"登录网球账户 visible","result":"ok","duration_ms":842}

完整记录还应包含 run_id、任务版本、flow/catalog revision、设备别名、构建摘要、开始和结束时间、每次动作的结果、失败原因和证据文件相对路径。不要把宿主的 accepted 或 started 状态写成测试通过。最终结论必须来自页面断言、JUnit 和需要时的独立业务 verifier。

## 幂等、取消和证据

每个 AI run 生成新的 UUID request_id。相同 request_id 只能返回原执行记录，输入变化必须报冲突，不能隐式复跑。宿主崩溃、取消、设备断开或未知写入都归为 inconclusive，先释放设备并保留原日志，不能自动重放。

私有材料建议放在 artifacts/ios-run/ai-mcp/<request_id>/，目录权限为 0700。最少保存：

- manifest.json，记录任务版本、checkout SHA、构建摘要、平台和证据清单。
- transcript.jsonl，记录工具调用前后的安全摘要和断言。
- screenshots/，只保存必要的离散截图。
- junit.xml 或最终 CLI 回放结果。
- cleanup.json，记录设备释放和临时资源清理。

Agent 探索成功后，先保存候选步骤，再由人工审核选择器和断言，最后写入 Maestro YAML。固定 CLI 回放必须使用同一构建和同一场景。Agent 结果与 CLI 结果分开报告，只有两者都满足各自门禁时才把场景纳入回归。

## 与公司 Mobile Mirror 的复用边界

AutoTest 采用其已验证的登记目标、设备 owner、fresh observation、requestId 幂等、证据分级和独立 cleanup 思路。当前不移植 Mobile Mirror 的 Workbench、Appium provider 或第二套 runner。测试行为继续由 AutoTest 的 Maestro flow 和 runner 维护，MCP 只承担受控的 AI 探索入口。
