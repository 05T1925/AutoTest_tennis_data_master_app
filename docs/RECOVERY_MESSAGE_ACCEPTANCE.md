# 消息恢复专项验收

分支 codex/recovery-message-runner 以 caccc3f8574e57f7e0d74bf0038ae9586c278e1f 为起点。产品只读 checkout 为 206b5e9609143fb49fcc2b9ab71b206c05ce1907。以下路径相对专项 worktree 的 artifacts/recovery-message/。本机原始证据由 Git 忽略。复跑方法见 [runner 说明](RECOVERY_MESSAGE_RUNNER.md)。

## 实际执行

- 最终替身 final-1/ 与 final-2/ 各 27 项通过。final-comparison.json 按场景检查退出码、POST、恢复次数、状态、cleanup 和索引摘要。两轮源码 SHA-256 一致。全量 296 项通过，Python compileall、28 个 --help、两个 Bash、Node 和 diff 检查通过。见 validation-final/000.log、checks.json。此次没有新增 Maestro YAML。
- 真实 API 运行在独立 PostgreSQL 17.12、开发回环服务以及每次新建的 schema、会话和合成 A/B 上。最终八场见 api-final/cluster.json 和 matrix-final.json。执行时 HEAD 为 277071e 加本轮 worker 修复，experiment.json 内按文件记录实际 SHA-256。此前的八场独立验证保存在 first-matrix.json。最终复验重新创建了全部 fixture。
- 专用 Simulator 已启动，未取得当前 checkout 的 Metro 及安全游客起点证据。固定 Maestro CLI、脚本化 Agent CLI 和 Agent MCP 均未执行。以下 B 接收证据来自 API。真实 UI 为 not_run。所有真实场景的整体 CLI 退出码均为 1。矩阵检查退出 0，逐个核对预期中断、收据和恢复边界。

| api-final/ 下的场景 | worker 退出 | 消息 POST | 业务 GET | 恢复次数 | PostgreSQL 证据 | 原始索引 | recovery |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| none | 0 | 1 | 4 | 3 | 原始唯一 | 通过 | evidence_incomplete |
| before_post | -9 | 0 | 4 | 3 | 恢复查无记录 | 未封存 | manual_review_required |
| after_post | -9 | 1 | 4 | 3 | 恢复唯一 | 未封存 | unknown |
| response_lost | 0 | 1 | 4 | 3 | 原始唯一 | 通过 | unknown |
| before_receive | -9 | 1 | 5 | 3 | 恢复唯一 | 未封存 | evidence_incomplete |
| after_receive | -9 | 1 | 6 | 3 | 恢复唯一 | 未封存 | evidence_incomplete |
| verifier_running | -9 | 1 | 6 | 3 | 恢复唯一 | 未封存 | evidence_incomplete |
| cleanup_running | -9 | 1 | 4 | 2 | 原始唯一 | 未封存 | evidence_incomplete |

GET 统计 A 的 by-client-id 和 B 的会话历史，包括中断后的只读查询。after_post 在请求返回和 dispatch 发布之间终止。response_lost 在真实服务完成请求后向 sender 注入超时。实际网络断链未测试。cleanup_running 在 fixture 退出后、worker 独立回读前中断。6 个 SIGKILL 均由父进程回收。各场原始证据摘要在重复恢复后保持一致。每场的子进程 stdout、stderr、child.json、experiment.json、independent-cleanup.json、run/stages.jsonl 和 run/.recovery/ 保存在同名目录。worker 中断时，恢复读数见 recovery-history.json 与 recovery-db.json，cleanup_running 使用已有 verify.log。原生到达记录在 artifacts/backend/fixture-lifecycle/ 各 run 目录中。

## 反例与修复

- 全量复跑曾有一个并发进程打开 .recovery.lock 遇到 ENOENT。initial-failure/observed.txt 是当时命令输出摘录，当次临时目录已释放，缺少其他子进程独立输出。initial-failure/lock-injection.log 保存注入复现。仅对两种锁文件的首次创建有界重试一次，根因尚未确定。lock-recheck/ 含 15 轮并发及注入，validation-final/recovery/ 保留四份输出、退出码、回收结果和日志。
- harness-failure-1/ 保留早期汇总失败，index-repro/unittest.log 保留旧 sender 绕过 owner、独立索引未识别观察文件及失败 JUnit 遮蔽 API 的反例。现按 fixture owner 限制发送，失败 JUnit 只能对应失败事件，恢复文件须通过链和摘要核对。
- api-verified/none/run/cleanup.json 保留 worker 的 NameError。该场原始 cleanup_failed，父进程独立资源回读通过。worker-repro.log 先复现，worker-fixed/ 验证修复。api-verified/after_post/fixture.log 保留一次准备阶段 OSError，服务没有输出 prepared 身份，该批次数据库独立回查测试 schema 为 0。该次缺少完整 fixture 身份与独立 cleanup 收据，未列入矩阵。
- 全部四个临时集群均已停机并移除。最终八场各有 schema、临时文件、fixture 退出回读，设备锁不适用。替身测试另有设备锁缺失反例。真实 API 实验仅处理本轮自建子进程。

## 代码边界与下一步执行提示语

单次 sender 仅增加 owner 与阶段钩子，数据库 verifier 增加事务内中断点。共享 artifact_index 与 process_recovery 增加消息专属检查、恢复观察核验和锁诊断。原始恢复分支、Activity、账号隔离、post-video 和产品仓的专项路径均独立。内部调研的本机路径、证据等级及访问结果仅保存在 research-private.json、research-access.json、research-gitlab.json。

下一轮从远端 codex/recovery-message-runner 接手，先读取 AGENTS.md、本说明及 runner 说明。只读复核 matrix-final.json 与原始日志。先核对设备 owner、游客状态、Metro bundle 与 SDK，再以新 fixture 验证固定 B ready 和 B receive 的设备 JUnit、截图、页面树与锁回读。另开独立 worktree 设计 Activity 和 Post 的适配器。Activity 以 owner、唯一活动 ID 和软删除字段为准，保存和删除分别登记 intent。Post 绑定发布请求、媒体摘要与唯一帖子 ID，区分上传完成与发布确认。先用替身覆盖迟到、重入和未知结果，再安排新隔离实验，已结束 run 只读复核。
