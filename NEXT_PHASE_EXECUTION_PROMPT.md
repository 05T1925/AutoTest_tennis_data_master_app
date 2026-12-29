# 任务 E · 游客收据正式消费与私有练习全流程验收

请在原 AutoTest 专项分支直接完成本任务的复核、必要开发、回归、一次完整 iOS Simulator 正常场、清理、文档和分批推送。目标是把任务 D 的游客收据第一次正式用于 Activity，证明一张收据只允许一个准备请求继续，并能从同一份归档追溯到最终删除。交付后等我回传工作报告再安排下一项。

## 1. 复核起点

- 读 [协作约定](AGENTS.md)、[README](README.md)、[执行架构](PROJECT_ARCHITECTURE.md)、[任务 C/D 验收](docs/ACTIVITY_RECOVERY_ACCEPTANCE.md) 和 [本轮调研](docs/RESEARCH_AND_NEXT_PHASE.md)。核对 `codex/activity-recovery-adapter`、本地和远端 SHA、`78efec7` 的祖先关系、工作区及产品实际版本。产品基线 `206b5e9`，原仓只读。保留原有改动、配置、其他工作树和来源不明的进程。
- 旧归档只读。`guest-ready-13` 只验证启动与回查，签发时限 900 秒。任务 C 的 `9440cb45e5ba` 为正常对照，`b9081acdc725` 中断后预期 `evidence_incomplete`。用现有 `inspect` 复核兼容性。若本机缺历史材料，注明缺口并继续独立工作。
- 从 `scripts/expo_go_readiness.py`、`activity_guest.py`、`run_ios_expo_go_fixture_flow.py`、`run_single_experiment.py` 和 `inspect_single_run.py` 追踪参数、锁、登记和业务派发。先写能复现以下问题的最小反例，再修改现有入口。

## 2. 让正式交接可验证

1. **参数与身份**　新 Activity 的正式准备必须显式提供本轮 `--guest-receipt`。缺失时在业务动作前明确停止。兼容历史归档与已有调用约定，旧流程如有必要须明确标识。保存、回看、删除和消息阶段保持各自参数。让收据 ID 与摘要、实际 run、业务 request UUID、准备 attempt、设备、项目、API、bundle 和源码身份能相互核对。现有 `<run_id>:activity-prepare` 只用于描述阶段。提前拒绝已结束、冲突或已有意图的 run，避免误占新收据。
2. **一次性登记**　复用 `device_lock.py` 的同机同用户私有目录原则，让同一 ID 跨工作树、复制目录和进程竞争时最多一个正式使用者。保留原收据、旧标记及其判定能力。区分登记、派发和已确认的结果，处理各落盘边界的失败和中断。见到单边标记、损坏或状态不明时只读诊断，禁止删标记后重试。单测使用临时登记根，不污染运行目录。
3. **新鲜观察**　在同一设备锁内复查游客个人页两次和首页。派发前再次确认有效期、收据摘要、设备和 Metro 身份仍匹配，监听归属需能识别 PID 复用。覆盖开始回查时有效、结束时已过期的情况。单独回查只做页面导航与核验，保持正式使用机会。
4. **原件与归档**　Bootstrap、Profile、Home 和正式回查分目录保存 JUnit、日志、页面树及截图，防止同名覆盖。核验必需证据清单、路径、摘要、设备和 flow。将原始收据、回查结果、消费凭据与准备阶段建立可离线复核的关联。新协议在 `inspect` 和 `finalize` 缺少必要证据时拒绝完整通过。保留首因和旧版本结果。

## 3. 先做离线反例，再做一次设备正常场

- 用真实子进程和隔离临时目录验证两个工作树同时使用同一 ID、复制后重复使用、登记中断、登记完成但派发前退出、错 run 或错 request、缺失 JUnit、收据超时和设备变化。计数至少覆盖正式登记成功数、准备派发数和业务写入数。对照验证只读回查后仍能正式使用。旧消息流程及 Activity 后续阶段单独验证。此组故障注入全部离线。
- 执行专项与全量 unittest、Python 编译和相关入口帮助、Bash 与 Node 语法、Maestro 2.14.0 全部 YAML 语法、变更选例和差异检查。先提交已验证的执行代码，再在干净 HEAD 上实测。记录真实代码、产品、bundle、工具和设备身份。改动执行代码后使用新 run 重新验收。
- 使用本轮可独占的新 iOS Simulator、Expo Go 54.0.7、SDK 54、JDK 17、固定 Maestro CLI、隔离产品副本、自有 Metro 和本机专用空库。先确认唯一 Booted 和设备锁，再按 README 签发全新收据。启动新 iOS fixture 后执行 `fixture_flow activity-prepare --guest-receipt "$GUEST_READY_DIR/guest-readiness.json"`。后续命令省略收据参数。只使用本场合成 A。旧账号、遮罩或对象归属不明时停止当前路径，保留现场。

| 检查点 | 通过条件 |
| --- | --- |
| 正式准备 | 原件摘要一致，消费只成功一次，先登记再派发，阶段 JUnit 成功。收据、run、request 与 attempt 可追溯。认证到达另计。 |
| 保存和详情 | 精确标题 `AutoTest private practice <run_id>`，`activity.title-input` 与 `activity.save`，创建 POST 1 次 201，原始创建收据、保存绑定、owner、ID 和只读数据库一致，私有无视频。 |
| 回看和删除 | 从“我的”内部训练分栏确认唯一目标行、行内唯一启用的 `profile.activity.delete`、弹窗语义和唯一确认控件。确认一次，DELETE 1 次 200。底部训练页读取 mock 数据。 |
| 最终核验 | 同 ID 详情 404 且错误码 `TENNIS_ACTIVITY_NOT_FOUND`，Profile 列表 200、匹配 1 → 0，独立只读查询原行 1、已软删除、视频 0。正常场完成 collect、独立 cleanup、finalize 与离线 inspect。 |

写入结果未知时只按原身份及到达记录回查。保留 `unknown` 或证据缺口，禁止补写历史成功、重发保存或再次确认删除。准备失败也要独立回读已创建的资源。清理仅限本轮可证明归属的 fixture、schema、临时目录、监听、锁和自建设备，复核原设备状态及产品配置摘要。

## 4. 交付

更新 README、架构、验收和实际复跑命令。检查暂存区、敏感信息及私有产物忽略状态。仅提交本任务的 AutoTest 改动，以 `05T1925 <188855832+05T1925@users.noreply.github.com>` 作为作者和提交者，按批正常推送原专项分支并回读 SHA。报告分别列出离线故障注入、真实准备与业务动作计数、各层判定、首次失败、清理结果、私有证据路径、提交链接和未验证项。
