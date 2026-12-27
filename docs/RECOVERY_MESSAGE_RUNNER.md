# 前台消息与 recovery_contract v1

## 入口

从 AutoTest 独立 checkout 执行，使用已安装产品 backend/requirements.txt 的 Python 3.11+。真实实验沿用 README 的本机专用空库、开发环境和 iOS 回环配置。TENNIS_MOBILE_TEST_DSN 由启动环境提供，数据库名必须匹配 tennis_mobile_e2e_*，仅允许显式 127.0.0.1 地址、端口和用户。清空启动环境的 PG* 变量。产品本地网络文件与 TENNIS_APP_NETWORK_CONFIG 应指向相同回环 API。

~~~bash
export TENNIS_API_ENV=development
export TENNIS_APP_NETWORK_CONFIG="$APP_REPO/config/network.json"
python scripts/run_recovery_message.py --app-repo "$APP_REPO" --output "$NEW_DIR" --fault none
~~~

每次执行都会启动新 fixture，输出目录必须尚未创建。只读核验已结束实验使用下列命令。第一条读取原始文件和完整恢复历史，第二条只核验已有索引，第三条核验八个独立 API 实验。需要额外追加离线收据时使用第四条。

~~~bash
python scripts/recovery_message_adapter.py "$NEW_DIR/run"
python scripts/artifact_index.py "$NEW_DIR/run"
python tests/recovery_message/check_experiments.py "$MATRIX_PARENT"
python scripts/process_recovery.py "$NEW_DIR/run"
~~~

可选故障点为 before_post、after_post、response_lost、before_receive、after_receive、verifier_running、cleanup_running。按场景单独指定全新目录。响应丢失由传输层在真实 HTTP 201 返回后向 sender 抛出超时。其余故障由父进程等待明确检查点后向本轮 worker 发送 SIGKILL。worker 在 verifier 读完成员、查询消息前暂停，在 fixture 退出、独立资源回读前暂停。父进程持有 fixture 子进程句柄，负责等待和清理。

## 写入和恢复

- fixture 目录独占发布 recovery-owner.json，绑定 PID、原始目录和完整身份。send_once 在负向 preflight 后执行 B ready，发布 fixture 级 canonical intent，再发布 run/intent.json。POST 前复核 owner、fixture 和到达记录。消息 POST 只有 sender 一个入口。登录和准备合成账号的请求单独计数。
- A 通过 by-client-id 查询发送前状态和发送结果。B 用自己的登录态读取空历史及唯一消息。校验 message_id、client_message_id、sender、conversation、正文、sent 和显式 deleted_at。独立 PostgreSQL 只读事务检查两名活跃成员及最多两行消息，包含已软删除记录。
- worker 中断时，存活的父进程使用内存中的登录态按同一 client ID 做一次 GET，并核对 B 历史和只读 verifier。父进程退出后，离线检查只消费存档。查无对象进入 manual_review_required，响应未知保持 unknown。恢复查询确认的业务状态与原始 business_verifier 分开读取。
- run/ 下的七阶段为 fixture、a-preflight、b-ready、a-send、b-receive、verifier、cleanup。flow_revision 为 recovery-message-v1。API 模式的 evidence_level 为 api，devices 为空，build_id 是产品消息服务源码摘要，B 阶段记录接口历史。UI 为 not_run，设备锁为 not_applicable。整体验收需要 UI，因此 API 基线退出 1 且状态为 evidence_incomplete。check_experiments.py 的退出 0 表示故障矩阵断言通过。
- 两个 JUnit 只在替身和设备模式出现。设备模式需显式传入 --device，使用现有专用游客设备、同一产品 Metro、IOS_METRO_PORT、MAESTRO_BIN 2.14.0。固定流程为 message-b-ready、message-b-receive。设备锁由同一 worker 持有，ui/ 保留 RunRecorder 原始 JUnit、截图、页面树和设备信息，run/ 保存带身份属性的 JUnit 副本并校验原件摘要。
- 设备 supervisor 使用 stage-start/stage-done 进度事件。单个 UI stage 的预算是 Maestro 420 秒、hierarchy 预算和 60 秒余量，默认 hierarchy 180 秒，`MAESTRO_DRIVER_STARTUP_TIMEOUT=240000` 时为 780 秒。stage 完成后回到 60 秒管道空闲预算。超时或 worker 提前退出会保留 `timeout_stage`、`timeout_seconds`、`last_event`、`timeout_reason`、退出码和回收状态。cleanup 也发布独立 stage 事件。
- 阶段日志保存原始 PID、身份和收据摘要。完整 manifest 和索引只在流程正常收尾时封存。中断后按日志完整前缀核验已完成维度。恢复观察文件须被 .recovery/ 序号链引用且摘要匹配。schema、临时目录、fixture 进程、适用的设备锁与真实到达计数由父进程独立回读。原始失败与后续观察分别保留。

## 替身验证

~~~bash
python tests/recovery_message/run_suite.py artifacts/recovery-message/new-1
python tests/recovery_message/run_suite.py artifacts/recovery-message/new-2
python tests/recovery_message/run_suite.py artifacts/recovery-message/new-1 --compare-with artifacts/recovery-message/new-2
~~~

逐场景比较退出码、阶段、API、UI、verifier、恢复次数、POST、cleanup 字段和索引文件集合。每份索引和清理收据按原始字节校验。独立 run 的身份和时间会改变原始 SHA-256，比较文件保留两份实际摘要。替身 JUnit 仅记录 Python 测试及离线模拟 UI。

## 下一轮执行提示语

请接手 codex/recovery-message-runner，完成一轮真实 iOS Simulator 前台消息验收。用固定 Maestro CLI 让 B 在已打开的空会话内收到 A 经 API 发送的唯一消息。验收覆盖七阶段 journal、UI 原件、API、数据库、独立清理与跨进程离线复核。

1. 阅读 AGENTS.md、本文、RECOVERY_MESSAGE_ACCEPTANCE.md、IOS_VALIDATION.md 和 FIXTURE_CONTRACTS.md。核对当前分支、远端 HEAD 和产品只读 checkout，确认包含 df0b9c4。保护其他分支、既有服务、模拟器数据和历史收据。使用 Git 忽略的全新私有目录，测试凭据只通过 fixture 在本机传递。

用下列命令预检变更。确认选出 message.recovery、message.dispatch 和 message.ios.single.foreground。逐项核对 prerequisites、blocked 和 live_checks。plan 只列计划，执行结论以对应运行收据为准。

~~~bash
"$PYTHON" scripts/single_plan.py plan --changed scripts/run_recovery_message.py scripts/artifact_index.py
~~~

2. 先用替身复跑两个固定阶段。检查 stage-start/stage-done 事件和按阶段预算。设备 stage 可能串行执行 Metro、simctl、Maestro test 和 hierarchy，用可控时钟或模拟事件验证合法慢启动、hierarchy 卡死、worker 无响应、子进程异常退出和 cleanup 超时。保留超时诊断、停止和回收证明。
3. 保存最新 simctl 清单，用 single_plan.py doctor 初筛。锁内复核唯一 Booted 的专用设备、UDID、runtime、Expo Go 54、JDK 17 和 Maestro 2.14.0。按 iOS 指南启动本地 --no-dev Metro 并打开对应项目。核对项目根、SDK、回环 API、bundle 摘要和当前游客页。旧账号、系统弹窗或 Bottom Sheet 未排除时保留现场。优先使用可证明归属的新测试状态，禁止清除他人数据。
~~~bash
"$PYTHON" scripts/single_plan.py doctor --inventory "$INVENTORY" --device "$IOS_DEVICE_ID"
~~~

4. 使用新建的本机专用空库、合成 A/B 和与产品配置匹配的回环网络。由 runner 启动 fixture，记录本轮 PID 和资源归属。确认 doctor 输出及现场检查均满足条件后，按下面的正常入口运行一次，NEW_DIR 必须是尚不存在的绝对路径。PYTHON 指向满足依赖的解释器。退出非零时直接检查原目录，禁止再次调用发送入口补证据。

~~~bash
"$PYTHON" scripts/run_recovery_message.py --app-repo "$APP_REPO" --device "$IOS_DEVICE_ID" --fault none --output "$NEW_DIR"
~~~

5. 验证 B 进入本轮 A 的空聊天后才发布 intent。A 消息 POST 恰好 1 次，响应 201，by-client-id 与 B 历史、数据库的 message_id 一致。B 保持原聊天页，唯一正文出现。两个 JUnit 均为指定设备和登记 flow 的单用例成功，原件与带身份副本一致。分别核对 b-chat-ready.png、b-chat-received.png、对应 hierarchy、阶段收据和设备锁释放。数据库只读验证双方有效成员、唯一记录、sent、deleted_at 为空。独立回读 schema 和临时文件消失，fixture 和 worker 已退出。
6. 退出执行进程后，用两个新进程分别运行下列只读检查。对比检查前后的原件摘要、恢复收据数和 POST 到达记录。执行程序、索引和恢复检查均退出 0，设备级恢复报告为 passed 且 replay_allowed=false，才计为完整通过。使用 run/ 作为恢复入口，ui/ 保存同次尝试的原始材料。

~~~bash
"$PYTHON" scripts/artifact_index.py "$NEW_DIR/run"
"$PYTHON" scripts/recovery_message_adapter.py "$NEW_DIR/run"
~~~

7. UI、API、数据库、索引、恢复与清理逐项报告。阻塞时注明发生在环境、数据、用例、产品行为或证据采集的哪个环节，并保留首个失败。结果未知时只做原身份的只读恢复。设备不可用时继续完成超时边界测试和归档复核，UI 标记未运行。基线完整通过且现场具备新的独立游客起点后，另用新 fixture 做一次 after_receive，预期 worker 退出 -9、原始 verifier 未完成、恢复只读查询、总 POST 仍为 1、整体 evidence_incomplete。
8. 复跑专项两轮、全量单测、适用静态检查与 YAML 语法检查。检查变更范围、私有产物和凭据模式，更新验收记录。按 AGENTS.md 的 noreply 身份分批提交、推送当前专项分支，回读 SHA。产品仓只读。交付附每场 run_id、原始失败、实测和替身结果、收据路径及遗留阻塞。

## 本轮真实设备结果

- 设备身份为 `Tennis-AutoTest-A`、UDID `C5EBAF30-0E57-4B25-9002-8E504B8EF86B`、iOS 27.0。安装包为 Expo Go `host.exp.Exponent` 54.0.7，Metro SDK 为 54.0.0，bundle SHA-256 为 `ed8076660cbfa747e71c3f33957ea82ea34cf05fce0512915fb77bc77295b909`。现场清单和 Metro manifest 在 `artifacts/recovery-message/device-preflight/`。
- 正常基线 run `82f8622bdab6` 在 `artifacts/recovery-message/ios-real-baseline-20261227221259/`。B ready 和 B receive 各为指定设备 1/1 成功，POST=1，唯一 message_id 为 `cfbf4797-ca58-4f26-b45c-03f65676df6c`，API、数据库、UI、索引、recovery、cleanup 均通过。独立 `artifact_index.py` 和 `recovery_message_adapter.py` 均退出 0，原件摘要保持不变。
- `after_receive` run `796c5672cbf7` 在 `artifacts/recovery-message/ios-real-after-receive-20261227221737/`。B receive 真实 JUnit 和 `b-chat-received.png` 已写入后 worker 退出 `-9`。POST=1，恢复 GET 只按原 client ID，B history=1，独立数据库只读找到唯一 message_id `54882241-255b-4b83-9be9-219d3a512d62`。cleanup 通过，整体保持 `evidence_incomplete`，独立索引和 recovery 退出 1，`replay_allowed=false`。
- 首次设备尝试 `ios-real-baseline-20261227221130` 在 Metro 被前一 exec 会话回收后停止，POST=0，fixture/schema/设备锁清理通过。该失败没有重放写入，收据保留在同名目录。

## 调研证据

- `kcli kstack article 18243`、`18032`、`18224` 可读，原始输出保存在 `artifacts/recovery-message/research-kstack-*.txt`。可复用的工程原则是静态扫描只产生候选事实，真机页面状态和业务断言决定回归可信度，失败保留原始证据并先归因。
- `kcli kdev repo view 670833` 确认 `merchant/tools/verun`，输出在 `artifacts/recovery-message/research-verun-repo-view.txt`。本机 Verun skill 读取路径是 `/Users/lwt/Desktop/merchant-workspace/packages/live/skills/verun`，本机 `kwai-mobile-mirror`、`merchant-ai`、`ios-client`、`android-client` 均只读检查。
- `kcli kdev search --project 142442 --query '前置'` 因查询词不足 3 个字符退出 1，已标为访问限制，没有推断正文。

## 下一阶段提示语

继续使用全新 fixture/run_id，优先补 Activity recovery adapter 的真实列表回看与安全删除。先复用同 run 的保存 receipt、owner、Activity ID 和只读 verifier，确认设备、bundle、页面和 stable testID 唯一绑定后再操作。删除前保存当前 hierarchy、截图、确认弹窗和 delete intent，删除后用 API 详情 404、列表计数 0、独立只读数据库 `deleted_at` 和 schema/临时目录清理收据闭环。若目标不唯一、设备断连或写入结果未知，停止写操作并只读恢复。随后为 Verun 式变更选例补齐 feature map、doctor、plan、原始失败归因和证据完整度，继续区分固定 Maestro CLI、脚本 Agent CLI、Agent MCP、API probe 与替身测试。
