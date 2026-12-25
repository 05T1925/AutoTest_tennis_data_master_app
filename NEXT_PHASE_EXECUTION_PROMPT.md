# 下一阶段执行提示语 · 消息前台实验与证据恢复

接手时先读 AGENTS.md、README.md、docs/IOS_VALIDATION.md、docs/RESEARCH_AND_NEXT_PHASE.md、docs/AI_MCP_RUNBOOK.md 和 docs/FIXTURE_CONTRACTS.md。核对 AutoTest、产品仓库分支/HEAD/工作区与 AutoTest origin/main。产品 app/app/(tabs)/profile.tsx 和 app/app/create-activity.tsx 的用户改动必须原样保留。

Activity run 72a55e49f70b 已结束并清理，Activity ID 9c463c74-f6c5-42cb-8e0b-4409df5bb9cf 已软删除。不要重发保存或删除。最终 UI、API、数据库 verifier 与 cleanup 结果均通过，证据位于 artifacts/next-phase/after-6a00baa/activity-72a55e49f70b/。练习、比赛、课程的脚本化 Agent CLI 真实决策评测通过，证据位于 artifacts/next-phase/after-6a00baa/guest-fixture/；固定 Maestro CLI 配对回放仍未执行。

先审查本轮 AutoTest 代码改动和新增替身覆盖，重点验证跨进程防重在 fixture、intent 路径和 artifacts 路径变化时仍然有效，最终 POST 历史与 cleanup receipt 绑定可靠，并确认既有 v1 manifest 可读。随后完成全量单测、Python/Bash/Node 静态检查、Maestro YAML syntax 检查及适用产品静态检查。若现场仍允许，再使用全新 run 和 fixture 做单 Simulator 消息前台实验。POST 前原子发布不可覆盖 intent；先按 client ID preflight，再单次 POST，再按 client ID 核验。写入结果未知只读恢复，绝不自动重发。分别核验 sender、conversation、client ID、正文、sent 状态、deleted_at 和唯一 message_id，并分别报告 UI、API、数据库 verifier 与 cleanup。

如需固定 CLI 对照，使用新的独立 run，清楚标注其执行证据类型。Maestro MCP 只在工具实际暴露并成功调用时登记为 MCP。Agent CLI 结果不能替代固定回放。保留失败证据，清理仅限本轮 fixture。最终检查敏感信息与 diff，以 05T1925 noreply 身份在 AutoTest main 小步提交推送，回读远端 SHA 和两仓状态。

---

# 下一轮执行提示语 · iOS 证据恢复与消息前台验收

## 从 2026-12-25 最后一次验收继续

先读 `AGENTS.md`、`README.md`、`docs/IOS_VALIDATION.md` 第一节、`docs/AI_MCP_RUNBOOK.md` 和 `docs/FIXTURE_CONTRACTS.md`。核对两仓、远端 `main`、本机私有产物和设备身份。AutoTest 代码已推进到 `04ebaf1` 和 `b9844e8`，以实际远端为准。产品 `b6b157f` 有用户保留的三处 testID 和本机网络配置，保持原样。

1. 先核对 `artifacts/ios-run/activity-review-840120ddc076/manifest.json` 和 `artifacts/ios-run/single-foreground-kwao7dgp/manifest.json`。两轮已结束，均有独立 `cleanup.json`。Activity 复用保存成功的原对象，训练列表、弹窗、确认、同 ID API 和软删除回查已通过。B 在前台收到 A 的唯一消息，已有 intent 恢复发送次数为 0。禁止对已结束 run 重放保存、确认或发送。消息截图以 B 接收 JUnit 对应的 `b-chat-received.png` 为准。
2. 下一小步先用替身覆盖跨进程中断、错 run 收据、错设备 JUnit 和过期弹窗。将本轮单端私有 manifest 归集与只读恢复检查接到现有入口，恢复时保留原始失败和 HTTP unknown。实际设备上的确认超时和断线恢复仍待验收。任何已有意图都先核查原始状态。只有独立新实验才新建隔离 run。
3. 若要扩展设备范围，先核实两个同 runtime 的专用 Simulator、独立账户存储、产品原生 bundle ID、可信 .app 和构建摘要。单端实验只覆盖 B 前台 UI 与 A 的 API。缺条件时记录阻塞。脚本化 Agent CLI 与 Agent MCP 另按游客 runbook 记录。产品 `message_send_resilience_static.py:62` 的 AsyncStorage 旧断言仍失败，另行核对产品契约。
4. 单测、脚本静态检查、Maestro 语法与设备 JUnit 按实际证据登记。停本轮 fixture，独立检查 schema、临时目录与设备锁，按 05T1925 noreply 身份在 AutoTest `main` 提交推送、回读 SHA。

## 历史交接与早期任务（以下仅供查证）

- 继续沿用 AutoTest `main`，基线已推进到 `3ef3af7464129054e716a2c6d24832c3c55592f6`；产品 checkout 仍为 `b6b157f315fba9dbb9f25f39eff4bc38b9d913cd`，产品工作区的 `activity.title-input`、`activity.save` 和 Profile 删除控件改动均保留未提交。
- `scripts/run_ios_expo_go_fixture_flow.py` 现在把 malformed JUnit suite counts 记为失败收据，支持 checkout 外的绝对 artifacts 路径，并在 `main()` 中复用首次读取的 fixture，避免收尾重读被替换。
- Activity 回看必须走 `我的` → ProfileActivityRow → 内部 `训练` tab。产品底部 `训练` tab 当前渲染 mock 数据，不能用来证明后端对象出现。新增 `activity-delete` flow 只处理当前 run 标题、删除控件和确认弹窗；业务状态仍由独立 read-only verifier 判定。
- 本轮宿主实际完成 Maestro MCP `list_devices` + `inspect_screen` 能力检查，Agent MCP 写调用为 0。Activity prepare 在有效 Metro bundle 下仍因首页锚点不可见失败，随后两次 MCP `inspect_screen` 报设备不可达；设备锁内只读 `simctl` 复核显示 Booted，但没有继续写操作。默认 Java 11 不满足 Maestro 2.14.0 的 JDK 17 门禁；Activity UI 创建、Profile 回看和删除仍未通过。

- 本轮继续在 AutoTest `main` 上工作，产品 checkout 保持 `b6b157f315fba9dbb9f25f39eff4bc38b9d913cd`，产品工作区原有 `app/app/create-activity.tsx` 的 `activity.title-input` 和 `activity.save` 改动未触碰。
- `scripts/agent_cli_step.py` 现在把日记候选按练习、比赛、课程的语义类别解析，并把 `run_id` 绑定到日记决策；登录拦截同时核对类别文案和真实标题 `需要登录`。取消登录前重新获取 hierarchy，取消动作有独立的 intent、dispatch、post observation 和连续 `action_number`。取消后必须恢复完整的三个启用候选，错选、旧 observation、错 request/device、类别缺失和候选集合变化均零派发或失败留证。
- 本轮反例和全量 AutoTest unittest：117 项通过。覆盖日记三类别指纹、错类别拦截、取消后候选完整性、fresh observation、run/request/device 绑定、错选不重选和单设备门禁。
- 固定 Maestro 游客流程在专用 `Tennis-AutoTest-A`（iPhone 17、iOS 27.0、Expo Go 54.0.7、Maestro 2.14.0、JDK 17）通过 1/1，证据在 `artifacts/maestro/ios-guest-expo-go.fIM8m5/`。旧合成登录设备上的失败 JUnit 仍保留，未当作通过。
- 脚本化 Agent CLI 实际完成首页→关注→游客登录提示→登录页→关闭→关注提示恢复：run `dd41158f082e`、request `e0cbdd0f-8073-49ce-bb2e-4bf0847e11be`，3 次派发、0 错误点击、每次动作前重新读取 hierarchy，证据在 `artifacts/ios-run/agent-recovery.zvb52L/agent/`。CLI 不是 MCP；当前交互会话没有暴露四个 Maestro MCP 工具，Agent MCP 调用数为 0。
- Activity 隔离 UI fixture `de51ff4e2209` 已由 UI 创建并打开详情，独立 verifier 确认 `activity_exists_private`、0 个视频；保存和详情证据在 `artifacts/ios-run/activity-current.onjfya/prepare.xml`、`save.xml`、`create-receipt.json`。训练列表把标题、类型和“删除日记”聚合到同一个 accessibility label，随后 CoreSimulatorService 断连；未取得唯一安全删除节点，因此没有发删除，也没有把列表回看/删除写成通过。fixture server 已记录 `Teardown verified`，独立 `cleanup.json` 确认 schema 和临时文件均不存在。
- Activity API 之前的隔离生命周期 run `19a005a4986e` 仍为 HTTP、只读业务 verifier 和 cleanup 全通过的证据；当前轮没有使用共享或生产数据库。

- 复核基线为 AutoTest 930c05e，产品 b6b157f。产品仍保留 activity.title-input 和 activity.save 两个未提交 testID。
- P0 已定位为多个独立因素：Agent CLI 原来用 180 秒 hierarchy 外层预算，短于 MAESTRO_DRIVER_STARTUP_TIMEOUT=240000；固定 flow 在旧设备上遇到持久登录态，在新空白设备上遇到 Expo Go 首次资源下载和系统定位权限弹窗；Agent 首次观察还可能遇到 Expo Developer Menu Bottom Sheet。现已让 hierarchy 超时预算至少覆盖 driver 启动窗口并保留 stdout/stderr；Agent 启动先用有界首页 flow，且拒绝未清掉的 Bottom Sheet。新增单设备门禁，避免 Maestro 在多台 Booted Simulator 间复用错误 XCTest listener。
- 新建 Tennis-AutoTest-A（iPhone 17 / iOS 27.0），安装 Expo Go 54.0.7。固定游客 flow 在该空白设备上 1/1 通过；同一构建的脚本化 Agent CLI 完成主页→关注→登录→关闭返回，3 次派发、0 错误点击。Agent MCP 工具目录仍未暴露，调用 0。
- 新隔离 PostgreSQL Activity API run 19a005a4986e 通过，HTTP、只读业务 verifier、cleanup 均通过，残留 schema 为 0。Activity UI 准备 flow 在 Expo Go Developer Menu 遮罩下停止；树只有 Bottom Sheet，关闭图标没有稳定语义。没有猜坐标、没有创建 Activity、没有删除历史对象。

- Activity API 探针用独立 HTTP、业务与 cleanup 收据；写结果未知时只做有界只读回查，整轮失败。最终实现已在新建 PostgreSQL 17 专用库以 python -O 运行，run fea3538f2b2a 通过。删除数据库前独立回读测试 schema 数为零。
- AutoTest 跨 checkout 的本机设备锁已接入两平台 smoke、双端 runner 及 Agent CLI；已验证并发、崩溃和仍存活的驱动子进程。外部 MCP/直接 CLI 仍需人工交接。
- Agent CLI 新 observation ID 与页面指纹分别记录，三个日记候选交给决策方。替身验证了三个目标、过期和错选。Maestro MCP 四个工具未暴露，调用 0。
- 单设备 Expo Go Activity 保存和详情已实测，加独立 DB 和 cleanup 证据；列表无法定位本轮记录，未发删除。产品 b6b157f 加两个未提交语义 testID；最后成功 UI bundle 缺可绑定摘要，不能当作原生交接。
- 游客 Agent CLI 的 run 62605ae314f2、request 9d8d0d7f-1187-4ba2-b7ec-9ee71c62e933 拿到首页并记录了「关注」决策；真实 feed 从失败切到加载让整树指纹变化，门禁在 tap 前零点击拒绝。路由 landmark、排序无关候选指纹和类别完整性均有反例测试。锁测试曾因用了真实 UDID 与设备运行重合，后来换虚构标识和 POSIX fork；这两次修正后的设备复试 run cbcecb423b34、bb0fdb642a7c 均在 hierarchy_timeout 前 0 taps 停止。
- 合成 UDID 和 POSIX fork 锁测试隔离后，全量 AutoTest 106 项单测通过。最终 Agent CLI 复试 run bb0fdb642a7c、request 643d3581-50b3-433a-afa7-54c458869ed6 在 hierarchy_timeout 结束，截图保留在 artifacts/ios-run/agent-guest-final.8cf29v/，0 taps；没有固定 CLI 回放。

以下保留早期 Agent、双端消息和 API 探针的任务细节。当前验收状态与优先级见文件开头。

你负责在 AutoTest main 完成开发、实测、审核和提交。先读 AGENTS.md、README、[本轮研究](docs/RESEARCH_AND_NEXT_PHASE.md)、[iOS 指南](docs/IOS_VALIDATION.md)、[AI 操作规范](docs/AI_MCP_RUNBOOK.md)与[夹具契约](docs/FIXTURE_CONTRACTS.md)。产品 checkout 通过 APP_REPO 指定。核对两个仓库 HEAD 和工作区、AutoTest 的 origin/main，保留已有改动。研究基线为 AutoTest 8279ae7、产品 b6b157f，使用现场最新兼容版本。

基线已有 72 项单测、11 个 YAML、消息异常诊断、双平台前台清理复查、构建与运行清单、历史树分析器。Expo Go 已跑过练习、比赛、课程登录拦截。按以下顺序完成三个独立增量。某一项缺环境时继续其余任务。已验证的历史回归只作对照。

## 1. 首要目标 · 让当前交互 Agent 依据实时页面决定下一步

使用同一台专用 iOS Simulator、Expo Go SDK 54、同一份本地 Metro 与回环配置。复用 scripts/ios-target.cjs、scripts/run-ios-smoke.sh 的设备、宿主和项目核对。拆出可复用的启动准备，停在推荐页。原有完整 smoke 入口继续可用。确认单设备单执行者，Agent 会话与固定回放串行交接。只在获准的本机环境操作。

给实际操作者的自然语言目标如下。只把目标和当前观测交给决策方，预设断言由执行器保留。

> 以游客身份找到关注内容的登录入口，确认能打开登录页，然后退出登录页，回到刚才的关注页面。全程不输入信息、不获取验证码、不提交登录。

### 在现场选择可用入口

- 当前宿主已暴露且可以批准 Maestro 的 list_devices、inspect_screen、take_screenshot、run 时，按 MCP 规范做 agent_mcp。启动前只核对一次工具目录及目标设备。配置已注册、协议握手成功、其他插件存在同名工具均不能替代实调。
- 宿主未提供 Maestro 工具时，开发并使用独立的 agent_cli_step 模式，沿用已允许的本机 Maestro CLI。由当前 Agent 实际阅读每次观察结果，再向受控入口提交一次动作。设备操作仍走宿主正常授权。若某项操作遭拒，遵守该决定。这个实验独立报告，MCP 调用数按实际填写。
- 两种模式共用访客任务及后置断言，任选可用的一种先做实测。保留 fixed_cli 作为独立回放。跑整段 YAML、按固定数组循环下一步、离线分析历史树都不能记作 Agent 决策。

### 最小实现与验收

1. 先实测 Maestro 2.14.0 对指定 UDID 的 hierarchy 输出和单步 flow 能否连续附着当前 Expo Go 页面。默认 hierarchy 为 JSON，--compact 为 CSV。复用 scripts/analyze_ios_hierarchy.py 的遍历逻辑，保留其离线用法。MCP 的紧凑 JSON 另按实际格式读取。CLI 单步 flow 限一个登记的 tapOn 和必要的前后断言，禁止 launchApp、clearState、坐标点击和任意脚本。若驱动重连导致页面重置，保留失败，先解决附着问题。
2. 单步入口可采用持续持锁的交互进程。每步输出 observation_id、页面锚点、当前允许的候选编号及可用状态，等待 Agent 选择编号或停止。执行前复核当前设备、页面及唯一目标。候选只在当前观察有效。执行后重新读树并核验；派发结果不明时停止。设备锁要覆盖等待决策期间，退出或取消时释放。只需支持本任务，避免建设通用控制平台。
3. 同名「去登录」是重点反例。只有显示「关注内容需要登录」的当前页可进入本任务的登录页。消息游客页也有「去登录」，必须零点击。登录页只允许「关闭登录」。遮罩与树冲突、目标重复、禁用、过期观察、空树、越界操作均应停止。能在真实模拟器准备错页时增加一次真实拒绝对照，其余用脱敏样例标注来源。
4. 正例逐步核对关注提示、登录标题、关闭后标题消失且关注提示和按钮恢复。记录每步前后观察、Agent 选择、实际派发、结果和耗时，区分观察、决策与驱动启动耗时。用独立 request_id 保存私有 transcript、截图、页面树及失败现场。重启相同项目恢复相同起点，运行现有完整固定回放，只比较两者共有的断言。分别报告 Agent 步数、错误派发次数、拒绝样本数和 CLI JUnit。设备不可用时完成入口与离线正反例，标明实测阻塞点。

## 2. 消息运行器 · 修正已复现的收尾问题和超时预算

- 在 tests/test_run_manifest.py 先重现只有 manifest.json 和 cleanup.json、缺少实际 JUnit 与 verify.log 仍可 passed。修改 scripts/run_manifest.py 和相关测试。前台需要 b-ready、a-send、b-receive，后台需要 b-ready、b-background、a-send、b-restore。逐一检查阶段身份、顺序、退出码和实际报告，复用已有 validate_junit。兼容真实相对与绝对 flow 路径。核对 verify.log 的 run_id、schema、唯一数量及 message_id 与 result.json、manifest 和 cleanup 的对应关系。路径限定在本轮私有目录。损坏、缺失、混入其他轮材料时以非零退出，保留 verified 或明确标记证据不全。对缺失、错配、完整成功及重复 finalize 写回归。验证 manifest.json 和兼容 run.json 部分写入失败后的可恢复性，避免触发业务重跑。
- scripts/mobile_message_runner.py 的外层 timeout=180 秒可能先于 iOS 驱动启动预算 240000 毫秒退出。显式区分毫秒和秒，在有界启动预算上加阶段执行与收尾余量。对非法配置、超时、保留首个错误和禁止重发做快速替身测试。保留 YAML 原有业务等待。无需为测试实际睡眠数分钟。

## 3. 网球业务 · 完成无视频私有练习的本地 API 验收

对照产品 app/app/create-activity.tsx、app/api/uploads.ts、backend/app/uploads/{router,schemas,service}.py。复用 AutoTest 已有本机 fixture、合成 A/B 登录、隔离 PostgreSQL、只读连接及清理回读。提取必要共用逻辑，保留原消息入口与默认参数。先用 iOS 回环配置做一条完整链路，无需安装包或模拟器。

1. A 通过 POST /api/v1/tennis-activities 创建一条标题包含 run_id 的对打练习，activity_type=casual_hit、default_visibility=private，不带视频和课程。预期 201。只提交一次，保存返回的唯一 ID。
2. A 读取详情应为 200。核对 ID、归属、标题、can_manage、空 videos、video_count=0、analysis_status=none。在同一轮让已认证 B 读取同一对象，预期 404 和 TENNIS_ACTIVITY_NOT_FOUND，响应中无私有内容。A 再读成功，排除对象本身缺失。
3. 只读核对 schema 内唯一活动和零关联视频。A 通过产品 DELETE 删除一次，核对 success、ID、deleted_at 和之后的 404。数据库按软删除核验，本轮 schema 仍在时应能查到带 deleted_at 的原记录。单独验证重复记录、读错 ID、异常中止与清理失败。写入结果不明时先查询，禁止自动重放。
4. 无论成功或失败，停止本轮服务，独立回读 schema 和临时目录已清理。报告中分开列 api、business_verify 和 cleanup。复用 API probe 的结果约定，设备、App build 与 JUnit 字段按实际适用范围记录。后续原生 UI 再复用同一 verifier，UI 场景由用户路径创建对象。

## 交付

- 运行 .venv/bin/python -m unittest discover -s tests -v、Python 编译、入口帮助、Bash 与 Node 语法、Maestro 2.14.0 check-syntax maestro/*.yaml maestro/message/*.yaml 和 git diff --check。按实际数量报告。若修改共用 fixture，再跑受影响的两平台消息 API probe。确认旧入口兼容。
- 更新对应验收文档和新入口的复跑命令，提供真实操作、拒绝反例、固定回放、业务核验和清理的证据路径。原始截图、页面树、日志、设备标识、凭据与公司材料留在私有目录。停止本轮启动的资源，保留原始失败。
- 原生双账号 UI 按[构建交接](docs/PRODUCT_BUILD_HANDOFF.md)另行进入，已有缺项只报告变化。按 AGENTS.md 使用 05T1925 <188855832+05T1925@users.noreply.github.com> 在 AutoTest main 小步追加提交，正常推送，回读远端 SHA，报告两个仓库状态和下一步。
