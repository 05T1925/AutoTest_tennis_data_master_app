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

## 复检 4ad23da 与修复 df0b9c4

使用历史单机前台归档中 B 就绪、接收两份真实 Maestro JUnit 做只读格式检查。两份 testcase.file 均为仓库相对路径。原设备入口传入绝对路径作为预期值，两份历史报告均被误拒。改为以登记的相对路径为准，两份报告均通过路径、设备和结果核验。历史报告仅用于格式对照。

新增 5 项 worker 回归，串起 RunRecorder、固定 flow 阶段、消息发送、原件索引和离线检查。Maestro 输出、设备、HTTP、数据库与清理均由替身提供。通过设备代码分支的合成收据只作为专项测试材料。

| 输入 | 修复前 | 修复后 |
| --- | --- | --- |
| 登记 flow 相对路径 | B 就绪被拒，0 POST | 两阶段通过，1 POST |
| 登记 flow 的当前 checkout 绝对路径 | 通过 | 通过，另验证原图缺失和损坏 |
| 同名 flow 来自其他目录 | 拒绝 | 拒绝，0 POST |
| 就绪阶段仅有个人页截图 | 误通过，1 POST | 拒绝，0 POST |
| 接收阶段仅有空会话截图 | 缺少专用断言 | 接收失败，API 成功，1 POST，禁止重发 |

归档原图缺失时，独立索引命令现在拒绝通过，恢复检查同时给出 `evidence_incomplete` 和 `evidence=incomplete`。图像校验覆盖指定截图路径、唯一性、PNG 首尾和内容摘要，聊天内容由当步页面树验证。单测使用合成图片，未运行图像内容识别。

复检的私有记录位于 `artifacts/recovery-message/review-4ad23da/`。修复前的反例见 `verified-before/` 和 `missing-source/`。最终 `full-final.log` 为 301 项通过，`final-1/` 和 `final-2/` 各 32 项通过，`final-comparison.json` 的逐场景比较一致。Python 编译、28 个入口帮助、Bash、Node、git diff 检查及 Maestro 2.14.0 的 25 个 YAML 语法检查通过。

复检前比对八场 API 归档中记录的九份源码摘要，全部匹配 4ad23da 和产品 206b5e9。修复后只读重算的 `matrix-final-review.json` 与原矩阵逐项一致。历史总计 7 次 POST、37 次业务 GET、6 次 SIGKILL 和 8 份成功清理。复检新增真实业务写入、设备运行和数据库实验均为 0。

## 变更选例复查

对 df0b9c4 修改的 5 个 Python 文件执行 single_plan.py plan，原结果为 5 个 unmapped，直接命中 0 项。补齐映射后，同一输入命中 message.recovery、message.dispatch 和 message.ios.single.foreground，unmapped 为 0。仅修改恢复测试时选出离线检查。实际预检缺少专用库和设备配置，后端与 iOS 单列缺项，execution 为 not_run。两个新增反例均先失败后通过，选例测试 10 项通过，最终全量 303 项通过。私有复核目录见上节，文件为 plan-before.json、plan-final.json 和 full-with-plan.log。

## 代码边界与下一步执行提示语

单次 sender 仅增加 owner 与阶段钩子，数据库 verifier 增加事务内中断点。共享 artifact_index 与 process_recovery 增加消息专属检查、恢复观察核验和锁诊断。原始恢复分支、Activity、账号隔离、post-video 和产品仓的专项路径均独立。内部调研的本机路径、证据等级及访问结果仅保存在 research-private.json、research-access.json、research-gitlab.json。

下一轮按 [单 Simulator 前台验收提示语](RECOVERY_MESSAGE_RUNNER.md#下一轮执行提示语) 接手。后续 Activity 恢复按 owner 和唯一活动 ID 核对软删除，为保存与删除分别登记 intent。Post 恢复绑定媒体摘要、草稿和唯一帖子 ID，分别记录上传与发布确认。

## 2026-12-27 真实消息与预算复检

本轮沿用 `codex/recovery-message-runner`，产品仓只读。新增 `tests/test_recovery_message_timeout.py` 3 项替身测试，并在 `scripts/run_recovery_message.py` 中将设备 supervisor 从固定 550 秒改为 stage 进度事件和有界预算。设备 stage 预算覆盖 Maestro 420 秒、hierarchy 预算与余量，worker 无响应时记录阶段、预算、最后事件、退出码和是否回收，cleanup 使用独立 stage 事件。

正常设备基线使用唯一 Booted 的 `Tennis-AutoTest-A`（UDID `C5EBAF30-0E57-4B25-9002-8E504B8EF86B`，iOS 27.0）、Expo Go 54.0.7、Expo SDK 54.0.0、Maestro 2.14.0、Java 17 和产品 commit `206b5e9`。Metro bundle SHA-256 为 `ed8076660cbfa747e71c3f33957ea82ea34cf05fce0512915fb77bc77295b909`。

| run | 结果 | POST | worker | recovery | UI/API/数据库/清理 | 证据 |
| --- | --- | ---: | ---: | --- | --- | --- |
| `82f8622bdab6` | 正常基线通过 | 1 | 0 | `passed` | UI 两阶段 1/1、API 201、唯一 DB 行、cleanup 通过 | `artifacts/recovery-message/ios-real-baseline-20261227221259/` |
| `796c5672cbf7` | after_receive 预期中断 | 1 | -9 | `evidence_incomplete` | B receive 1/1 与接收截图已完成，verifier 未封存，cleanup 通过 | `artifacts/recovery-message/ios-real-after-receive-20261227221737/` |

基线的 `artifact_index.py` 和 `recovery_message_adapter.py` 在独立进程中均退出 0，摘要不变，`replay_allowed=false`。after_receive 的独立索引和 recovery 均退出 1，原因是原始 verifier/terminal stage 未完成，恢复只读 receipt 找到同一 message_id、B history=1、数据库 `count=1`、`status=sent`、`deleted_at=null`，没有重发。两场的 fixture schema、临时目录、fixture 进程和设备锁均独立回读清理。

首次真实尝试在 Metro 随 exec 会话结束而被回收，run `ios-real-baseline-20261227221130` POST=0，保留 worker stderr、child 和 cleanup 证据，没有重放业务写入。

公司调研路径和证据等级已记录在 `artifacts/recovery-message/research-kstack-*.txt`、`research-verun-*.txt` 及 `docs/RECOVERY_MESSAGE_RUNNER.md`。KStack 18243/18032/18224 正文可读，Verun repo metadata 可读，KDev 短查询被服务拒绝，未推断正文。
