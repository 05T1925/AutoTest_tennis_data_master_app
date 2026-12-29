# 任务 B Activity 恢复协议验收

## 范围与版本

本轮在独立工作树 `/Users/lwt/Desktop/AutoTest-activity-recovery-adapter` 的 `codex/activity-recovery-adapter` 分支完成。任务 A 基线为 `884c5d330bdcc349be326fea588c8e98088266d7`。产品仓 `/Users/lwt/Desktop/tennis_data_master_app` 保持只读，分支为 `codex/app-android-message-flows`，HEAD 为 `206b5e9609143fb49fcc2b9ab71b206c05ce1907`，工作区没有改动。

主要可执行代码提交为 `bb218600f82cf3f78607bb0f58b05ebb22359b76`，已推送到 `origin/codex/activity-recovery-adapter`。随后在文档提交 `4880f2ccaf9bb59c3945d8f52e53f88bccff87c8` 中补齐 `single_plan.py` 对两个新增测试文件的选例映射，并提交本轮验收记录。

真实正常 Activity 基线 `bc7f3da04ad2` 的 manifest 记录 `autotest_commit=884c5d330bdcc349be326fea588c8e98088266d7`。该设备执行发生在 `bb21860` 提交之前，运行时工作树包含当时的未提交专项代码。因此，下面的真实 UI 结果用于兼容性和现场证据复核，不能写成 `bb21860` 已经完成设备验收。`bb21860` 的设备级验收仍待一个新的干净运行。

## 代码变化

- fixture ASGI 边界在请求抵达时分别记录 Activity 创建 POST 和删除 DELETE，并追加服务端响应状态、对象 ID、重复计数和未配对响应。
- Activity recovery contract v1 将保存和删除 intent 绑定到 `run_id`、manifest `request_id`、独立 `attempt_id`、owner、设备、App、bundle 和源码摘要。
- `activity_recovery_adapter.py` 和 `activity_recovery_evidence.py` 支持离线索引、只读恢复、同一 Activity ID 绑定、重复业务写入拒绝和原件不可覆盖。
- `activity_recovery_supervisor.py` 在 `after_confirm_before_verify` 屏障只终止本轮 worker，核对真实退出码 `-9`，恢复只允许 GET 和数据库只读查询，业务重放计数固定为 0。
- Activity Maestro 阶段和 cleanup 记录有界预算、阶段开始结束和 `timeout-diagnostic.json`。
- `single_plan.py` 现在覆盖 Activity recovery、Activity fixture arrival、超时测试和消息 dispatch 共享夹具测试，当前变更集合 `unmapped=[]`。
- 新增 Activity recovery、supervisor、timeout 和到达计数替身测试。

## 替身与静态验证

| 检查 | 结果 | 证据或命令 |
| --- | --- | --- |
| AutoTest 单测 | 318 项通过，0 失败，0 错误 | `PYTHONPATH=. /Users/lwt/Desktop/AutoTest/.venv/bin/python -B -m unittest discover -s tests -q` |
| supervisor 子进程故障注入 | 通过 | 真实子进程 `SIGKILL`，退出码 `-9`，恢复未派发业务写入 |
| `single_plan.py plan` | 通过 | `execution=not_run`，Activity、recovery、dispatch 选例齐全，`unmapped=[]` |
| Python 编译 | 通过 | `py_compile` 覆盖 `scripts/` 和 `adapters/tennis_backend/` |
| Bash/Node 语法 | 通过 | `bash -n` 和 `node --check scripts/ios-target.cjs` |
| Maestro YAML | 通过 | Maestro 2.14.0，25 个文件，0 errors |
| diff 检查 | 通过 | `git diff --check` |

这些检查只证明代码、协议和替身边界。它们不替代真实 Simulator、真实 API 到达、真实数据库或设备级清理证据。

## 真实正常 Activity 基线

运行目录为 `artifacts/ios-run/activity-task-b-baseline-2`。

| 项目 | 读数 |
| --- | --- |
| run_id | `bc7f3da04ad2` |
| manifest request_id | `7970d24c-e91e-4702-b118-3dd895126c5c` |
| 标题 | `AutoTest private practice bc7f3da04ad2` |
| owner | `56502360-521e-4132-bf9b-72f4d40bc046` |
| Activity ID | `79f9d804-13eb-4717-a0ec-75546a45db72` |
| 设备 | Tennis-AutoTest-A，UDID `C5EBAF30-0E57-4B25-9002-8E504B8EF86B`，iOS 27.0 |
| App | Expo Go `54.0.7`，bundle `host.exp.Exponent` |
| Metro | SDK `54.0.0`，bundle SHA-256 `d04704d1e601d444732663f2ed89132af9ceb2b6ef855b667e9b0966bafd044f` |
| API origin | `http://127.0.0.1:18086` |
| 保存到达 | POST 1 次，HTTP 201 |
| 删除到达 | DELETE 1 次，HTTP 200 |
| 响应收据 | 2 条，均与同一 Activity ID 配对 |
| UI 阶段 | `activity-prepare`、`activity-save-detail`、`activity-open-profile`、`activity-open-training`、`activity-delete` 均为指定设备 JUnit 1/1 通过 |
| 列表回看 | `我的 → 内部训练` 的唯一目标行匹配精确标题，行内唯一启用 `profile.activity.delete` |
| 删除确认 | 弹窗内标题、不可恢复语义、取消和唯一确认删除控件均已核对 |
| 删除后 API | 同一 ID 详情从 200 变为 404，错误码 `TENNIS_ACTIVITY_NOT_FOUND` |
| 删除后列表 | Profile 内部训练匹配从 1 变为 0 |
| 数据库 | 同一 ID 唯一原行 `deleted_at` 非空，0 个视频，状态 `activity_soft_deleted` |
| cleanup | schema、fixture 临时目录和本轮资源均已独立确认清理 |

固定 Maestro、API probe、只读数据库 verifier 和 cleanup 收据分别保存在上述运行目录以及 `artifacts/backend/fixture-lifecycle/bc7f3da04ad2`。`finalize` 退出码为 0，原始 manifest 状态为 `passed`。

## 只读恢复复核

在不启动业务写入、不重新登录、不重放 UI 的情况下执行了以下两个新进程命令。

```bash
PYTHONPATH=. /Users/lwt/Desktop/AutoTest/.venv/bin/python -B \
  scripts/activity_recovery_adapter.py recover \
  artifacts/ios-run/activity-task-b-baseline-2
PYTHONPATH=. /Users/lwt/Desktop/AutoTest/.venv/bin/python -B \
  scripts/activity_recovery_adapter.py inspect \
  artifacts/ios-run/activity-task-b-baseline-2
```

两个命令均退出 0。恢复收据为 `.activity-recovery/000001.json`，`status=passed`、`recovery_count=1`、`replay_allowed=false`、`write_count=2`，并再次确认 UI、API、数据库和 cleanup 均为 `passed`。

原始 `activity-arrivals.jsonl` 在保存阶段封存时只含 POST 事件。恢复适配器发现 immutable fixture lifecycle 中同一 run 的最终四条事件，使用 `arrival_source=fixture_lifecycle_legacy` 做只读兼容回查，没有覆盖原始快照，最终确认创建和删除各 1 次。该路径验证了新增 Activity 归档跨工作树复核的兼容边界。

## 保留的真实失败

以下运行均在 `activity-prepare` 阶段失败，没有创建或删除业务写入。原始 JUnit、页面日志和 fixture lifecycle 日志均保留。

| run_id | 首个失败 | Activity POST | Activity DELETE | 清理 |
| --- | --- | ---: | ---: | --- |
| `8353f1491720` | 首页没有出现 `打开创建菜单` 或 `先选择这次记录的类型` | 0 | 0 | fixture lifecycle `teardown_verified` |
| `16a3676968fc` | 登录页状态不符合准备阶段断言 | 0 | 0 | fixture lifecycle `teardown_verified` |
| `6b92234ad127` | 已处于上一账号的已认证练习页面，预期 `需要登录` 门禁不可见 | 0 | 0 | fixture lifecycle `teardown_verified` |

没有依据截图推断对象已创建，也没有重发保存或删除。

## 中断场景与未执行项

替身 supervisor 已验证屏障、`SIGKILL`、退出码 `-9`、只读 API/DB recovery、独立 cleanup 和零 replay。

真实设备的 `after_confirm_before_verify` 场景本轮未执行。当前 Simulator 在 post-commit 检查后停留在 Expo Go Development Servers 页面，无法证明新的合成账号会话、页面状态和目标 Activity 归属。没有安全的干净起点，也没有真实设备 barrier、worker `SIGKILL`、设备 recovery receipt 或中断后的原始 verifier 缺口，因此本项标为未执行，不写成设备通过。

Agent CLI、Agent MCP 和消息前台实验没有被用来替代 Activity 固定 Maestro。任务 B 的真实 UI 证据来自固定 Maestro CLI，API 和数据库结论来自独立 probe/verifier，协议故障注入来自 Python 子进程替身。

## 调研与证据边界

本轮继续只读检查本机 `kwai-mobile-mirror`、`merchant-ai`、`ios-client` 和 `android-client` 的相关文档、源码入口和版本摘要，借鉴设备 owner、登记流程、request 幂等、只读真值与证据分层。没有复制公司内部代码、配置、凭据或设备产物到本仓库。

KStack 正文仍受公司 SSO 限制，本轮没有读取正文，也没有从标题或 URL 推断技术结论。公开材料只引用 Maestro 官方源码与文档。公司材料读取路径和证据等级继续保存在本机调研记录中。

## 清理与工作区

post-commit 现场 fixture `249258c36336` 只完成 `prepared`、`seeded`、`serving`，没有 Activity 阶段和业务写入。它由本轮持有并已停止，独立 cleanup 收据为 `artifacts/ios-run/cleanup-249258c36336.json`，其中 schema、临时目录和 Activity 到达数均为 0。

当前分支工作区在文档提交前只包含本轮文档和 `single_plan.py` 映射改动。产品工作区保持原样。Metro 8003 和 PostgreSQL 55499 进程仍在运行，因无法证明它们只属于本轮且可能服务其他并行现场，没有强制终止。

## 2026-12-28 任务 B 复检补充

复检从 `e6169a4` 开始。`f573c3c` 修复跨工作树的相对路径解析，校验恢复收据前序摘要、保存绑定和请求响应身份。`68346529ebafb6d04ec88b202c5140b89e2662fa` 加固确认屏障、进程归属、恢复会话传递、到达日志及清理。产品版本为 `206b5e9609143fb49fcc2b9ab71b206c05ce1907`。

### 隔离 API 实验

首次临时产品导出缺少后端所需的 CV 模块，fixture 启动失败。随后 `9a6d8e1b8606` 创建和删除分别返回 201、200，客户端立即读取到达日志时遇到 `EvidenceError`。两个失败目录保存在 `artifacts/backend/review-activity-readback-chbzzfe4/` 和 `artifacts/backend/review-activity-readback-23l1sz5g/`。各自的 API 和 PostgreSQL 端口已关闭，临时目录已移除。

fixture 现在收到完整的 ASGI 末块后，先持久化应用生成的响应元数据，再向下游发送该块。响应记录证明服务端生成了结果，客户端是否收到响应仍由调用方确认。分块未结束时保留未配对请求。删除目标取自请求路径，响应对象 ID 独立取自响应体。保存阶段的原始快照与生命周期日志必须满足字节前缀关系。

修正后的隔离 API 实验 `b795807ce263` 使用 `f573c3c` 加当时工作树改动。POST 和 DELETE 各 1 次，HTTP 201、200，详情 404，列表匹配从 1 降至 0，同一 ID 唯一原行软删除，视频数 0，回查新增写入 0。独立清理确认 schema、fixture 文件、API 和临时集群均已释放。私有收据为 `artifacts/backend/review-activity-readback-m26750hq/result.json`。

### 提交 6834652 的中断联调

在干净代码提交上运行了 UI 替身、真实 Python worker、产品 HTTP 服务和 PostgreSQL 17 联调。临时驱动在设备边界替换 Maestro 命令、截图和 hierarchy，使用虚构设备标识和模拟 Metro 元数据。保存与确认边界调用本机隔离产品 API。实际执行了阶段登记、intent、删除 worker、管道交接、屏障检查、进程终止、恢复查询、归档和清理。20 个 manifest 源码与 flow 摘要均与提交一致。

| 核验项 | 结果 |
| --- | --- |
| run 与对象 | `3d0617d43f3b`，`59004f3e-8735-492a-82db-71867d174e20` |
| Activity 到达 | POST 1 次 201，DELETE 1 次 200，未配对数 0 |
| 故障点 | `after_confirm_before_verify`，worker 真实退出 `-9` |
| 恢复 | 只读查询详情 404 且 `TENNIS_ACTIVITY_NOT_FOUND`，Profile 200 且匹配 0，原行唯一且 `deleted_at` 非空，视频数 0 |
| 写入差量 | 恢复前快照和清理时到达日志摘要一致，新增业务写入 0，`replay_allowed=false` |
| 原始证据 | 删除阶段保持 started，缺少原始 post-delete verifier，整体 `evidence_incomplete` |
| 跨进程复检 | inspect、recover、inspect 各退出 1，恢复次数 1 → 2 → 2，47 份原件字节保持一致 |
| 清理 | fixture 收到 SIGTERM 后退出 130，teardown verified，临时 schema、文件、进程均消失，替身设备锁释放，API、PostgreSQL 端口关闭 |

私有证据目录为 `artifacts/backend/review-synthetic-ui-9f0_pgao/`，范围见 `result.json` 及 `run/synthetic-ui-only.json`。固定 Maestro 设备操作、真实 Simulator 中断、Agent CLI、MCP 与独立原生构建均未在此次复检运行。

### 回归与历史兼容

- 全量 unittest 333 项通过。Python 编译、24 个显式 Python 入口的 `--help`、2 个 Bash 脚本、Node 语法及 Git diff 检查通过。JDK 17 与 Maestro 2.14.0 检查 25 个 YAML，0 errors。14 个变动的实现与测试路径选例结果为 `unmapped=[]`、`execution=not_run`。
- 五个归档目录共 250 份文件的复检前后摘要一致。Activity `72a55e49f70b` 和 `bc7f3da04ad2` 的历史正常结果通过。准备阶段失败的 `6b92234ad127` 保留 0 写入与 `evidence_incomplete`。任务 A 消息 `82f8622bdab6` 通过，`796c5672cbf7` 保留 `evidence_incomplete`。历史设备基线仍按各自 manifest 的版本归档。
- 参考 ASGI HTTP 响应末块与断连行为、Python 子进程 FD 继承和信号退出码。内部实践用于设计故障断点、回查口径与设备会话检查，内部原文与私有收据仅在本地保存。[ASGI HTTP 规范](https://asgi.readthedocs.io/en/latest/specs/www.html#response-body-send-event) · [Python subprocess](https://docs.python.org/3.11/library/subprocess.html#subprocess.Popen)

## 任务 C · 真实 iOS Simulator 对照与中断

代码提交 [29257f0](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/29257f050891c3cf46b2fbce267747d7cf83b7da)，产品 `206b5e9609143fb49fcc2b9ab71b206c05ce1907`。两场串行使用独立的 iPhone 17 模拟器，iOS 27.0、Expo Go 54.0.7、SDK 54、JDK 17、固定 Maestro CLI 2.14.0。两份 manifest 分别记录 20 项运行源码和 flow 摘要，独立游客收据再记录 2 项。Metro 的 iOS 非开发 bundle 共 6,641,471 字节，SHA-256 为 `1cea40a8133a3b56d5e2c3717eb385e85e5a16375425d3f764975443a4e7954a`。

### 启动与现场失败

- 首次试开项目时未先完成设备锁和 bundle 核验，临时产品工作树的依赖软链导致 Metro 红屏。保留 `metro-open.png`。改用同版本依赖实体副本，在设备锁内重新核对项目根、API、SDK 和实际 bundle。早期 Java 环境错误产生的空 hierarchy 已排除。
- 原专用 A 在两份新树中均恢复历史合成会话。菜单只暴露一个聚合节点，无独立“设置”按钮。正常场封存删除结果后，在服务仍在线时也复现了这一问题。两次均止于菜单。保留原设备数据，两个场景分别从本轮自建的干净设备开始。菜单证据见 `menu01/` 和 `normal/handoff/`。
- 正常场首次 bootstatus 等待 100 秒超时，随后复核 Booted。原设备关机后 get_app_container 返回 405，改用关机前已核实的安装包。新设备上的 Expo Go 开发者引导只暴露两个同名 Bottom Sheet，截图可见的 Continue 无可操作节点。冷启仍有遮罩。Maestro 2.14 拒绝 shake 指令，未产生 JUnit。通用开发菜单参数也未解除遮罩。诊断保存在 `normal/{location,developer,cold,shake,sdk-launch,ready-open,guest-launch,foreground}/`。
- 对照 Expo Go SDK 54 官方源码，在本轮自建的干净设备上用 `xcrun simctl launch <UDID> host.exp.Exponent -EXHomeIsNuxFinishedDefaultsKey YES` 设置进程启动参数，随后定向打开已验证的本地 exp URL。实测树中遮罩消失。该参数只用于测试宿主引导，仍须另行验证业务游客状态。参考 [Expo Go EXRootViewController.m](https://github.com/expo/expo/blob/sdk-54/apps/expo-go/ios/Client/EXRootViewController.m)。

### 复跑条件

在独立临时产品工作树和专用空库中按 [设备步骤](ACTIVITY_RECOVERY_NEXT_PHASE.md) 设置环境。先核验唯一 Booted、设备锁、Expo 版本、Metro 身份与实际 bundle，再使用语义定位进入“我的”。运行 `PYTHONPATH=. "$PY" -m scripts.activity_guest --device "$IOS_DEVICE_ID" --output "$NEW_GUEST_DIR"`。入口独立持锁，连续采两份游客树和截图，固定 flow 回首页后再核对“推荐”和创建入口。每次使用新目录。确认通过后才为每场启动新 fixture。prepare 在输入合成凭据前核对页面 API 地址。保存和删除沿用原 runner，第二场在列表核验后直接交给 supervisor。历史 ID 仅供离线复核。

### 两场证据

证据根为本工作树忽略目录 `artifacts/ios-run/task-c-65skcn/`。以下用 normal 和 interrupt 标识子目录。设备 UDID、容器、账号、request_id 及完整运行参数见各自的 `target.json`、`guest/guest.json` 和 `run/manifest.json`。两台设备的 doctor 均为 snapshot_match，实际执行由 JUnit 的设备字段、锁内清单、页面树和截图核实。

| 核验 | normal | interrupt |
| --- | --- | --- |
| 设备名 | Tennis-TaskC-normal-65skcn | Tennis-TaskC-interrupt-65skcn |
| run_id | 9440cb45e5ba | b9081acdc725 |
| Activity ID | 14a4144b-3488-46bf-8bf9-9a831312b557 | 43ac09e6-868b-4730-aeb8-6489da52e9c9 |
| fixture PID | 34527 | 84994 |
| 固定 CLI | 游客返回首页 1 项与业务 6 项 JUnit 均成功 | 同样 7 项成功，删除 attempt 保持 started |
| 创建和删除 | POST 1 次 201，DELETE 1 次 200 | POST 1 次 201，DELETE 1 次 200，恢复新增 0 |
| API | 详情 200 → 404，Profile 200、目标 1 → 0 | 通过管道交接会话，GET 回查与正常终态一致 |
| 只读 PostgreSQL | 原行 1，软删除，视频 0 | 恢复查到原行 1，软删除，视频 0 |
| 清理 | schema 和临时文件消失，锁释放 | schema 和临时文件消失，锁释放，worker 已退出 |
| 原始结果与复核 | passed，cleanup、finalize、inspect、recover 各退出 0 | evidence_incomplete，supervisor、inspect、recover、inspect 各退出 1 |

两场保存前均无意图、同名行或 Activity 到达。保存后核对创建收据、owner 和详情，再核对“我的”内部训练列表唯一目标行及其启用的 `profile.activity.delete` 子控件。确认前核对弹窗不可恢复正文、取消和唯一确认控件。确认 JUnit 均核对列表目标及删除按钮消失。详情 404 的错误码均为 `TENNIS_ACTIVITY_NOT_FOUND`。每场服务边界另有两次 phone-login，分别来自 UI 登录和删除前核验，logout 与 refresh 均为 0。夹具内部 seed 单列在 fixture.log。原始到达日志在 `artifacts/backend/fixture-lifecycle/<run_id>/`，认证日志仅记录运行号、阶段和操作名。

中断场由 supervisor 按动态预算 1440 秒启动唯一删除 worker。在 `after_confirm_before_verify` 核实确认 JUnit 摘要、设备、请求、attempt、对象与 PID 后，worker 97970 收到 SIGKILL，实际退出 -9。独立核对 `run/activity-before-recovery.json` 和 cleanup 的到达摘要一致，两次写入均有配对响应。确认前至清理时认证日志摘要也一致，见 `auth-observation.jsonl`。原始删除后 verifier 缺失，未补写或 finalize。三次独立复核的唯一缺口均为 `original post-delete verifier`，errors 为空，replay_allowed=false，recovery_count 为 1 → 2 → 2。归集器保留 ui=unknown，API、数据库和 cleanup 均为 passed。故障注入符合预期。

分场核验见 `audit.json`、`review-*.stdout` 与对应 .rc。正常场 101 份、中断场 107 份原件在独立复核前后摘要一致。原始树、截图、JUnit 和阶段收据在各场 run 下的阶段目录。复跑只读检查可执行 `PYTHONPATH=. "$PY" scripts/activity_recovery_adapter.py inspect "$RUN_ARTIFACTS"`。

### 环境与范围

专用 PostgreSQL 17 PID 56145 绑定 127.0.0.1:55498，两场 API 串行绑定 127.0.0.1:18088。Metro PID 60265 用 --host localhost 启动，项目访问走 127.0.0.1:18089，收尾 lsof 显示实际监听为 *:18089。两场 fixture 均在 SIGTERM 后退出 130，独立复读 schema 和原 TMPDIR。三个监听均已消失。临时数据库、产品工作树、两个自建模拟器已移除，原 A 恢复 Booted 并核对原 Expo 容器。记录见 services.json、restored.json 和 cleanup-environment.json。产品原仓工作区干净，本机网络配置摘要前后一致。

本轮实测范围为 Expo Go 的固定 Maestro CLI、产品 HTTP 服务、PostgreSQL 只读 verifier 与真实进程中断。Agent CLI、Agent MCP、独立原生构建、同设备合成账号登出与单独的 API probe 均未执行。后续产品可将“设置”从父级聚合节点拆出，暴露独立可访问按钮，以验证同设备退出交接。

### 复检

先保留旧会话、重复控件、遮罩、系统弹窗、超时及认证到达反例，再实现门禁。最终 Activity 专项 52 项、fixture 到达 8 项、全量 unittest 339 项通过。Python 编译、24 个 Python 入口帮助、Bash、Node、固定 Maestro 26 个 YAML 语法和 diff 检查通过。变更选例 unmapped=[]，execution=not_run。全量命令为 `PYTHONPATH=. "$PY" -B -m unittest discover -s tests -v`。检查日志见 `checks-j5dohtr_/`。

## 任务 D · Expo Go 启动准备与游客交接

本轮沿用 codex/activity-recovery-adapter，产品仓保持只读。执行代码分批提交并推送到 GitHub。

| 提交 | 内容 |
| --- | --- |
| [4191103](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/4191103346aaeee53c800eccf89d978aacacdf0e) | 收据必填身份字段校验、工作树内登记、跨 run 目录防重、Profile 复核入口 |
| [f483faa](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/f483faae0a1a3ef25a4109c5f3091a15c9294767) | Profile flow 接受已在游客 Profile 的复核起点 |
| [d79b786](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/d79b786da6b66d24932c7d1234c4ae67c7cf4923) | Bootstrap 接受已在游客 Profile 的 Expo Go 启动状态 |

### 离线验证

- 目标替身测试 27 项通过。全量 unittest 在 f483faa 上为 349 项通过，最终 YAML-only 提交后的目标测试仍为 27 项通过。
- Python 编译、Bash 语法、Node --check、git diff --check 通过。Maestro CLI 2.14.0 与 JDK 17 检查 29 个 YAML，0 errors。
- single_plan.py plan 返回 execution=not_run、unmapped=[]。
- 新增反例覆盖收据缺身份字段、过期、源码变化、顺序重复消费和复制到另一 artifact 目录后的重复消费。测试中的消费 marker 位于被忽略的私有目录，已在收尾删除。

### 真实 Simulator 验收

设备为 Tennis-TaskD-readiness-110504，UDID 3591697C-2A6D-4AF5-B06C-3025C88B9325，iOS 27.0。Expo Go 54.0.7，SDK 54.0.0，Maestro 2.14.0，JDK 17。临时产品副本为 /private/tmp/tennis-task-d-readiness/app，API origin 为 http://127.0.0.1:18092。Metro PID 49275，工作目录为该 app 目录，实际监听 *:18093，bundle 为 6,641,471 字节，SHA-256 为 13a5208fa08cb2823926ae1a10f2289472128281069bd18d2fb5a41464884822。

最终通过证据位于 artifacts/ios-run/task-d-readiness/guest-ready-13/。guest-readiness.json 的 receipt ID 为 7d47bba3-10a5-469b-88ff-4c149fae6754，状态为 passed。该场完成受控 Expo Go 启动、系统弹窗处理、游客 Profile 两次观察、回首页、“推荐”和唯一创建入口核验。只读回查位于 guest-ready-13/recheck/，重新验证了同一设备、同一安装身份、同一项目根、同一 bundle 和监听 PID，并再次采集 Profile 与 Home 证据。

保留的失败证据为 guest-ready-11/ 和 guest-ready-12/。前者首因是复核时 Profile flow 无条件等待首页“推荐”，后者首因是设备已停在游客 Profile 而 Bootstrap 只接受首页入口。两次均在业务写入前停止，分别保存了原始 JUnit、Maestro 日志、hierarchy、截图和 XCTest 诊断。修复后从新提交和新证据目录重跑通过。

本轮没有输入账号凭据，没有创建 fixture，没有运行 activity-prepare，没有创建或删除 Activity，没有发送消息，也没有执行 API/数据库业务 verifier、Agent CLI 或 Agent MCP。正式消费收据的路径已由替身覆盖并在 activity-prepare 入口实现，但本轮按任务边界只做只读 handoff recheck，因此最终真实收据未写入消费 marker。

### 清理与环境状态

- 已停止本轮 Metro 与专用 PostgreSQL，18092、18093、55512 均无监听。
- 已删除 Tennis-TaskD-readiness-110504 Simulator 及 /private/tmp/tennis-task-d-readiness 临时产品副本。保留 artifacts/ios-run/task-d-readiness/ 私有证据。
- Tennis-AutoTest-A 已恢复 Booted。没有清除原设备账号、Keychain 或应用数据。
- 产品仓仍为 codex/app-android-message-flows、HEAD 206b5e9609143fb49fcc2b9ab71b206c05ce1907，工作区保持原样。AutoTest 远端分支已回读为 d79b786da6b66d24932c7d1234c4ae67c7cf4923。

### 交付后独立复检 · `78efec7`

- 重新执行全量 unittest 349 项通过，固定 Maestro 2.14.0 语法检查 29 个 YAML 全部通过。此处只读复核历史设备材料。
- `guest-ready-13` 的 `autotest_commit` 为 `d79b786`。签发收据权限 0600，6 项源码和 8 项直接证据摘要全部一致。分别用 `require_page` 复核签发和回查各 3 份页面树，检查对应 6 份 PNG 文件头。该目录 61 份文件在复检前后摘要一致。原收据旁及本工作树登记目录均无该 ID 的消费标记。
- 4 份成功 JUnit 的设备与 flow 身份通过复核，分别为 bootstrap、独立 Profile 导航、签发回首页及回查回首页。`check_guest` 内部两次调用共用 `junit.xml` 和 `maestro.log`，成功时只保留最后一次的同名输出。`recheck/` 留有 UI 观察材料，未见独立保存的监听对比结果。历史运行报告中的 PID 回查无法单凭这组页面材料复算。
- `guest-ready-11` 保留 Profile 错误 JUnit，`guest-ready-12` 保留 bootstrap 错误 JUnit。二者均独立于成功目录。
- 额外离线实验使用临时目录与合成 ID，直接调用 `consume_guest_handoff`。同一登记根下 4 个线程、4 个收据目录，1 次占用成功，3 次拒绝。切换到另一临时工作树根与新目录后，相同 ID 再次占用成功。实验只检查登记函数，未执行完整 runner 或设备流程。

下一步见 [任务 E · 正式消费与 Activity 验收](../NEXT_PHASE_EXECUTION_PROMPT.md)。

## 任务 E · 游客收据正式消费与私有练习闭环

### 起点与执行版本

本轮使用 `codex/activity-recovery-adapter`，执行代码起点 `f65ef274fb8f410eb10365c2bd06606713e70fc3`，产品只读版本 `206b5e9609143fb49fcc2b9ab71b206c05ce1907`。Task C 的 `9440cb45e5ba` 正常归档和 `b9081acdc725` 中断归档均只读 inspect 复核，未重放业务写入。

### 离线反例与执行代码

Task E 新增收据根文件的 manifest evidence 索引，并让 Activity recovery adapter 兼容历史 `database_read_only=true` 只读收据。替身覆盖两个真实子进程并发登记、复制工作树重复消费、单边 marker、损坏 marker、错 run、状态转换和缺失 guest receipt。最终全量 unittest 为 355 项通过。Python compileall、Bash、Node、`git diff --check` 通过，`single_plan.py plan` 返回 `execution=not_run`、`unmapped=[]`。本机最终 PATH 没有 `maestro` 可执行文件，未重复执行 CLI 语法检查。此前同一分支已用 Maestro 2.14.0 检查 29 个 YAML、0 errors，Task E 未修改 YAML。

### 真实正常场

真实证据目录为 `artifacts/ios-run/task-e-47eaa92a433f-retry/`，首次目录 `artifacts/ios-run/task-e-47eaa92a433f/` 保留了私有目录权限失败，失败发生在 manifest 创建前，没有进入 Maestro 业务动作，也没有消费收据或写入 Activity。修正权限后复用同一尚未消费的 receipt 和 fixture 完成运行。

| 核验项 | 结果 |
| --- | --- |
| receipt | `3a40018d-d16c-41c0-833f-7701c6a48cd1`，签发有效期 900 秒，注册、派发、确认各一次 |
| run / request / attempt | `47eaa92a433f` / `81a8a028-fb52-4450-bdda-c1063a0b7b6d` / prepare `efba1fec-5939-4565-9802-4e568ccb06b1` |
| 设备与 bundle | `Tennis-TaskE-activity`，`78EBB2B3-9145-4FF8-9AA5-1EFDC73AF143`，Expo Go 54.0.7，SDK 54.0.0，bundle SHA-256 `9bcf2f82392dc46d541115747c0e501e57fa014f0306bf4f11b74b806bf5691f` |
| Activity | `58c968f7-8483-48e2-9230-79f02766b65a`，标题 `AutoTest private practice 47eaa92a433f`，owner `622dad1d-d584-4530-b2c2-c30ee0560524` |
| 到达计数 | POST 1 次 / 201，DELETE 1 次 / 200，响应 2 条，未配对 0，消息 POST 0 |
| UI | prepare、保存详情、Profile、内部训练列表、删除确认均为指定设备 JUnit 通过，列表目标唯一且只确认一次 |
| API | 删除后同 ID 详情 404，错误码 `TENNIS_ACTIVITY_NOT_FOUND`，Profile 目标从 1 变为 0 |
| 数据库 | 原行唯一，`deleted_at` 非空，`activity_soft_deleted`，视频 0，独立只读 receipt 已封存 |
| 归档与清理 | `finalize` 通过，`activity_recovery_adapter inspect` 通过，schema、fixture 文件和到达日志清理通过 |

收据、run、request、attempt、设备、项目、API、bundle、源码摘要、Activity ID、保存/删除 intent、UI 阶段 JUnit、截图、hierarchy、API 和数据库证据均可从该目录离线关联。`guest-handoff.json` 和 `guest-handoff-state.json` 已进入 manifest evidence index。

### 未执行与边界

本轮没有执行 Agent CLI、Agent MCP 或消息实验，没有重新发送保存或删除，没有修改产品仓。真实设备中断场未执行，本轮目标是正常闭环。最终设备、Metro、PostgreSQL 和临时产品副本在收尾时按 PID、端口和 UDID 逐项清理，原有 `Tennis-AutoTest-A` 状态保持不变。
