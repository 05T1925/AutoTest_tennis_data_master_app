# 跨进程恢复专项验收

## 交付与现场

本轮从 25cfed44c62b382b9e56db7c37ad9fce22f8c435 创建独立 worktree AutoTest-process-recovery-evidence-gate，分支 codex/process-recovery-evidence-gate。重新 fetch 后 origin/main 仍为该基线。基础设施提交为 4621d578db415f6c27f8deb485edbc1b14ef1eac。[代码提交](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/4621d578db415f6c27f8deb485edbc1b14ef1eac)

修改范围为两个新增 scripts 模块、两个新增测试文件、tests/recovery/ 和本专项三份说明。共享 run_manifest.py、mobile_message_runner.py、fixture 生命周期及 Activity 入口均沿用现场版本。

只读核对时，产品仓实际 HEAD 为 206b5e9609143fb49fcc2b9ab71b206c05ce1907，分支为 codex/app-android-message-flows，工作区干净。profile.tsx 与 create-activity.tsx 的内容摘要和交接摘要一致。该 HEAD 与交接摘要中的旧 HEAD 有差异，本轮读数保存在 workspace-receipt.json。

主 worktree 的 main 保持 25cfed4，账号隔离 worktree 保持 2e65d48 且干净。分支差异仅包含本专项新增路径，tests/account_session_isolation/、tests/post_video/ 和 Activity 测试路径的差异均为零。

## 验证结果

| 验证 | 本轮结果 | 退出码 |
| --- | --- | --- |
| 新增专项测试，delivery-1 | 33 个入口通过，75 条入口及子场景记录通过 | 0 |
| 新增专项测试，delivery-2 | 33 个入口通过，75 条入口及子场景记录通过 | 0 |
| 两轮比较 | 场景状态、退出码、源文件摘要及 10 份故障关键收据一致 | 0 |
| 最终 AutoTest 全量单测 | 268 通过，0 失败，0 错误 | 0 |
| 单独四进程恢复压力复核 | 100 轮通过，加此前定向 20 轮通过 | 0 |
| Python compileall | 通过 | 0 |
| Python 脚本 --help | 25 个通过，显式配置仓库根 PYTHONPATH | 0 |
| Bash syntax | 2 个通过 | 0 |
| Node syntax | ios-target.cjs 通过 | 0 |
| staged/unstaged diff --check | 通过 | 0 |
| 最终验证命令汇总 | 32 项通过 | 0 |

最终全量日志记录运行时长为 33.128 秒。专项运行在提交前执行，results.json 记录当时 HEAD 25cfed4 及受测文件的完整 SHA-256。文件内容摘要用于对应本轮代码提交。

### 保留的失败与待查项

首轮直接调用既有 scripts/activity_delete.py --help 时，出现 ModuleNotFoundError，退出 1。按其包导入方式设置仓库根 PYTHONPATH 后，25 个 Python 脚本全部退出 0。相关代码处于本任务保护范围，原始错误日志继续保留。

中间一次 268 项全量运行中，test_concurrent_recovery_processes 的一个子进程退出 1，整套出现 1 个失败。该版本断言仅保存 stderr，原子进程 stdout 未进入失败信息，具体失败原因仍未定位。测试现已在断言中保留完整 stdout/stderr，并在提前失败时回收全部子进程。后续全量复跑两次通过，定向 20 轮及 100 轮压力复核通过。初次失败持续作为待查记录，后续真实接入需要继续关注该反例。

## 故障注入结果

下表均为真实 Python 子进程 SIGKILL，退出码为 -9。业务服务、schema、fixture 文件、进程状态与设备锁使用本机临时文件替身。每个场景有独立 run_id，恢复执行三次，业务写入数保持原值。

| 中断点 | 已有合成业务写入数 | 首次及重复恢复 | 按唯一 client ID 读取后的结果 |
| --- | --- | --- | --- |
| fixture start | 0 | evidence_incomplete | business unknown |
| A preflight | 0 | evidence_incomplete | business unknown |
| B ready | 0 | evidence_incomplete | business unknown |
| A send 起始 | 0 | unknown | manual_review_required，business unknown |
| intent 完成、POST 前 | 0 | unknown | manual_review_required，business unknown |
| POST 已处理、result receipt 前 | 1 | unknown | unknown，business passed |
| 服务端已处理、响应丢失 | 1 | unknown | unknown，business passed |
| B receive | 1 | evidence_incomplete | business passed，UI unknown |
| verifier | 1 | evidence_incomplete | business passed，UI unknown |
| cleanup | 1 | evidence_incomplete | business passed，cleanup unknown |

上述恢复命令均退出 1，保留整体未完成或不确定状态。成功基线场景具备完整阶段、JUnit、原始收据、verify.log、result、index 和 cleanup，整体 passed，退出 0。

其他反例结果均符合严格断言。

- manifest-only、run.json-only、manifest/run 冲突、截断 JSON、rename 前临时文件、receipt 与 manifest 不一致、index 缺失均阻止通过。
- 6 进程并发 journal 追加保持完整哈希链。阶段重叠仍按失败处理，日志的原子性与阶段语义分别核验。
- 截断 journal 保留完整前缀并报告人工复核，继续追加被拒绝。损坏恢复链、编号跳跃和部分发布被拒绝。
- cleanup 在 schema sentinel 删除后被 SIGKILL，fixture 文件仍存在。显式重试和重复清理均退出 0，四个 sentinel 最终为空。恢复收据单列 cleanup passed，阶段日志仍缺少原始 cleanup 完成边界，整体保持 verified_pending_cleanup。
- schema、临时文件、进程、设备锁任一观察为未知时，cleanup_failed。独立 cleanup 观察的重复消费保持原始 receipt 字节。
- 错 run、request、设备、build、fixture、schema、message 身份以及历史 JUnit/verify/result/cleanup 证据被拒绝。四类历史文件经 CLI 核验均退出 1。
- 路径穿越、绝对路径、软链接、硬链接、空 JUnit、损坏 JSON、重复 key 和未列出文件被拒绝。
- 将摘要和日志重新构造后，重复写入数、错误 preflight、错误 message_id、非只读 verifier、软删除、非 sent 状态、失败 UI/result 等语义矛盾仍失败。
- 未知或失败历史持续保留，查询不可用继续 unknown。观察收据被覆盖后，后续恢复会拒绝消费。

状态转换和协议字段详见 PROCESS_RECOVERY_AND_EVIDENCE.md。当前 v1 支持单 UI 设备、一次消息写入的显式协议，实际 runner 与真实只读 API/数据库适配器接入留待后续阶段。

## 本机证据

以下路径相对专项 worktree，均处于 Git 忽略的 artifacts/ 下。本轮运行日志、收据、JUnit、索引与公司资料元数据保存在本机。

| 证据 | 路径 |
| --- | --- |
| 两轮专项结果与离线 JUnit | artifacts/process-recovery/delivery-1/ 与 delivery-2/ |
| 两轮逐场景及关键收据比较 | artifacts/process-recovery/delivery-comparison.json |
| 完整 index 示例 | artifacts/process-recovery/delivery-1/test_complete_run_passes_only_with_all_independent_evidence-hun2pl_p/run/artifact-index.json |
| 每个中断点的原始文件和恢复收据 | 各专项目录的 test_real_process_kill_at_each_stage_and_send_boundary-*/<boundary>/ |
| 最终全量及静态检查 | artifacts/process-recovery/delivery-validation/checks.json 与 000.log |
| 初始 --help 错误 | artifacts/process-recovery/validation/004.log |
| 中间并发失败 | artifacts/process-recovery/validation-final/000.log |
| 保留产物的全量诊断复跑 | artifacts/process-recovery/full-regression-diagnostic/ |
| 100 轮并发压力复核 | artifacts/process-recovery/concurrency-stress/ |
| 仓库状态、保护文件摘要和本轮进程回查 | artifacts/process-recovery/workspace-receipt.json |
| 本机公司资料读取路径、HEAD、摘要和证据等级 | artifacts/process-recovery/research-private.json |

## 证据等级与环境

- 真实进程证据涵盖 Python 子进程、SIGKILL、退出码、文件锁、追加日志和原子发布。离线业务、UI 收据和资源清理属于替身证据。
- 实际 Simulator UI、真实 API/数据库 verifier、固定 Maestro CLI、脚本化 Agent CLI 和 Agent MCP 本轮均未执行。现场资源隔离要求下，本轮未认领新的专用设备与 fixture。真实设备通过项为零。
- Maestro YAML 新增或修改数量为 0，check-syntax 未适用。产品源码差异为 0，产品静态检查未适用。
- 公司本机源码与文档只读研读，记录其各自证据等级。KStack 本轮可访问正文渲染摘录，CLI 部分输出截断，SSO 阻塞未出现。相关原文和内部源码进入本机阅读范围，提交中仅包含本专项原创实现与说明。
- 本轮进程回查时，恢复 worker 与 recovery CLI 存活数量为 0。真实 Simulator、Metro、PostgreSQL、fixture 和设备锁均未认领或启动。合成中断目录及服务状态文件作为诊断证据留在私有产物目录，清理替身用例的四个资源 sentinel 已独立确认清空。

下一轮按 PROCESS_RECOVERY_NEXT_PHASE.md 继续，以实际执行器原始证据与专用新 run 的资源身份为前提。
