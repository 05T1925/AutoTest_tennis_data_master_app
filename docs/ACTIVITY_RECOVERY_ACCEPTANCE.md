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

## 下一步

下一阶段提示语见 [ACTIVITY_RECOVERY_NEXT_PHASE.md](ACTIVITY_RECOVERY_NEXT_PHASE.md)。它只安排新的隔离 fixture 和真实 `after_confirm_before_verify` 中断，并要求先取得可证明的干净 Simulator 会话。
