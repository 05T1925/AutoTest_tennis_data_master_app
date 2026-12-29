# 历史交接 · 消息 runner 接入

该项已有 [消息实测](RECOVERY_MESSAGE_ACCEPTANCE.md)。下文仅保留原始范围，当前执行请读 [任务 E](../NEXT_PHASE_EXECUTION_PROMPT.md)。

继续推进 AutoTest 的跨进程恢复与证据核验，使用 codex/process-recovery-evidence-gate 独立 worktree。先读取 AGENTS.md、PROCESS_RECOVERY_AND_EVIDENCE.md 和 PROCESS_RECOVERY_ACCEPTANCE.md，并以现场 Git 状态和私有原始收据为准。

1. 核对 AutoTest 分支、HEAD、远端分支、origin/main 和产品只读 checkout，记录受保护文件摘要。保留并行账号隔离、Activity、视频发布工作区和运行资源。
2. 从 artifacts/process-recovery 的本轮收据中读取原始失败、恢复历史和清理状态。优先追查 validation-final/000.log 中曾出现的一次并发子进程失败，复核新增的完整 stdout/stderr 诊断和提前失败时的子进程回收。后续 120 轮定向压力复核与两次全量通过仍需和原失败一起保留。原始日志、manifest、index、intent 和观察收据持续保留。
3. 在独立适配器中设计实际消息 runner 对 recovery_contract v1 的最小接入。首先添加替身反例，按真实现有 stages 与正常入口产出身份和原始 artifact 摘要。共享 runner 的改动需逐项列出原因，并保持历史 manifest 和 run.json 的读取能力。
4. 为按 client_message_id 查询的 API 与数据库只读 verifier 增加显式适配器。每次查询生成新收据文件，核对 run、fixture、sender、conversation、message_id、sent 状态和 deleted_at。查询不可用或未找到对象时保留 unknown 与人工复核结论。
5. 使用 doctor 和设备锁确认可用的专用新 fixture 与 Simulator 后，再决定是否执行一轮新的恢复实验。每次实验创建新的 run_id，业务 POST 前发布不可覆盖 intent。进程中断后只读 recovery 使用原 ID 核验。UI、API、数据库、index、cleanup 和 recovery 分别报告。
6. 为实际 cleanup 适配器补齐 schema、fixture 临时文件、实际进程和设备锁的独立只读证明。记录原失败及每次新的 cleanup 观察。
7. 单独设计 Activity/Post 的业务证据协议和 verifier 接口，按各自唯一 ID 核验。先以替身证明兼容边界，再安排新的隔离真实实验。
8. 在两个新输出目录运行专项测试并比较逐场景状态、进程退出码、写入计数和恢复收据。执行全量单测、Python 编译、脚本 --help、Bash/Node 静态检查及适用的 Maestro syntax。
9. 更新验收记录。提交前核对敏感信息、忽略产物、产品保护文件和并行路径差异。使用 05T1925 noreply 身份推送当前专项分支，回读远端 SHA。

本轮原始证据和调研元数据位于 Git 忽略目录。接手时先确认本机文件存在，Git checkout 本身只提供测试基础设施与说明。真实设备结论需要对应构建、设备身份、JUnit、业务 verifier 和独立 cleanup 收据。
