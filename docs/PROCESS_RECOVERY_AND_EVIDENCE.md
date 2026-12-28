# 跨进程恢复与证据核验

## 入口与适用范围

实现位于 scripts/process_recovery.py 和 scripts/artifact_index.py，使用现有 run_manifest 的版本、身份校验、JUnit 校验和 manifest 写入表示。运行环境为提供 flock、O_NOFOLLOW 和目录 fsync 的同机 POSIX 文件系统。

`recovery_contract v1` 覆盖单 UI 设备、一次消息写入。初版用离线业务替身和真实 Python 子进程验证。随后 `run_recovery_message.py` 已接入隔离 API、PostgreSQL 与 B 前台 Simulator，完成正常对照和接收后中断。[消息实测](RECOVERY_MESSAGE_ACCEPTANCE.md)

Activity 的保存、删除是两次不同的写入，使用独立的 `activity_recovery_adapter.py` 和 `.activity-recovery/`。复核 Activity 时用该入口的 `inspect`，见 [任务 C 记录](ACTIVITY_RECOVERY_ACCEPTANCE.md)。下文描述消息协议。

恢复入口读取原 manifest、journal、index 和只读观察收据，追加 .recovery/NNNNNN.json。它使用独立文件锁串行化恢复，同时持有 journal 锁获得一致快照。旧文件、旧状态及每次恢复结果都保存在原处。

~~~bash
python scripts/process_recovery.py /absolute/private/run
python scripts/process_recovery.py /absolute/private/run --lookup-receipt lookup-001.json
python scripts/process_recovery.py /absolute/private/run --cleanup-observation cleanup-observation-001.json
python scripts/artifact_index.py /absolute/private/run --create
python scripts/artifact_index.py /absolute/private/run
~~~

恢复命令的退出码在 passed 时为 0，其余状态为 1。index 命令的 indexed 只表示索引与文件核验完成。调用方应分别读取 status、business、ui、evidence 和 cleanup。

## Manifest 与索引

manifest.json 优先。只有 run.json 时也能读取。两者同时存在时要求内容一致，冲突或截断进入 manual_review_required。旧 manifest 缺少 recovery_contract 时保留原 status，并报告 evidence_incomplete。现有历史验收仍由原来的 inspector 执行。

在现有 manifest 中增加以下 recovery_contract 字段。

~~~json
{
  "version": 1,
  "evidence_level": "substitute",
  "business": {
    "client_message_id": "synthetic-client-id",
    "sender": "synthetic-sender",
    "conversation": "synthetic-conversation"
  },
  "expected_writes": 1,
  "artifacts": [
    {
      "path": "result.json",
      "kind": "result",
      "stage": "verifier",
      "required": true,
      "generated_at": "2026-12-25T00:00:00+00:00",
      "sha256": "<64-character digest>",
      "size": 123
    }
  ]
}
~~~

fixture 还需包含 run_id、test_mobile_<run_id> 格式的 schema 和 fixture_id，devices 提供唯一设备身份。所有 JSON 收据携带 identity 和 stage。identity 包含 run_id、request_id、app_id、build_id、product_commit、device_ids、schema、fixture_id 和完整 business 对象。

artifact-index.json 记录 manifest 文件名与原始 SHA-256、journal SHA-256，以及每个文件的相对路径、类型、摘要、大小、生成阶段、生成时间、required 和 referenced_by_other_run。后者仅在文件通过 run 内路径、身份和单硬链接检查后记录 false。索引记录的生成时间来自执行器声明。文件的物理路径、字节、大小和摘要会在每次核验时重新读取。

索引通过临时文件、文件 fsync、原子无覆盖发布和目录 fsync 保存。--create 每个目录执行一次。收据、manifest 和 index 之间的遗漏或更新中断会阻止最终通过。恢复程序记录保留的 .tmp 路径，原子发布中断留下的文件可供诊断。

索引检查 run 内所有路径，拒绝软链接、硬链接、路径穿越、绝对引用、未列出的历史文件、非私有文件、重复路径、空文件、损坏 JSON、重复 JSON key 和错配身份。每级路径都通过 O_NOFOLLOW 打开。原始证据要求当前用户所有、0600，run 目录要求私有权限。

文件类型支持 json 阶段收据、intent、junit、verify 和 result。intent 固定属于 a-send，verify/result 固定属于 verifier，JUnit 固定属于 b-receive。JUnit 同时核验身份 properties、完整 identity 摘要、准确 flow、设备和一条成功 testcase。

## 阶段日志

阶段顺序为 fixture → a-preflight → b-ready → a-send → b-receive → verifier → cleanup。

append_event 在 .journal.lock 下向 stages.jsonl 追加完整 JSON 行并 fsync。每条记录包含身份、stage、stage_attempt、started_at、finished_at、pid、exit_code、status、业务唯一 ID、artifact 路径和摘要、cleanup、recovery_count，以及 sequence、previous_sha256 和 event_sha256。

每个阶段先记录 running，再记录终态。终态必须与起始阶段、attempt、时间和 PID 匹配。成功终态必须引用该阶段原始 receipt 的摘要。cleanup 支持递增 attempt 的显式收尾记录。业务发送阶段出现第二次 attempt、阶段交叠或顺序变化均失败。

读取日志会保留最后一个完整事件前缀，同时报告截断和摘要链错误。截断后追加会被拒绝。进程退出码由父进程的故障收据保存，中断阶段继续保持 running，保留当时无法获得终态的事实。

## 状态转换

| 条件 | 最终 status | 其他结果 |
| --- | --- | --- |
| 全部阶段、原始收据、JUnit、verifier、result、唯一写入计数、index 和四维 cleanup 一致 | passed | 各维度分别通过 |
| 原始业务失败或证据矛盾 | failed | 原失败及阶段历史保留 |
| 原发送 running 或 unknown，查询未执行或不可用 | unknown | business 仍可为 unknown |
| 原发送 unknown，按唯一 ID 找到唯一对象 | unknown | business 可为 passed，原 HTTP 状态保留 |
| 原发送 unknown，查询未找到对象 | manual_review_required | 下一步为只读复核 |
| UI 与业务均核验完成，cleanup 阶段或收据待补 | verified_pending_cleanup | cleanup 单列 |
| cleanup 某个维度失败或未知 | cleanup_failed | business 单列 |
| 必需文件、阶段、索引缺少，或存在发布临时文件 | evidence_incomplete | missing 列出缺口 |
| manifest 冲突、日志截断或恢复发布含混 | manual_review_required | 保留完整前缀与诊断 |

证据矛盾优先报告 failed。原失败、原 unknown 和 cleanup 失败会保留，后续查询成功也保留此前的恢复收据。已有失败或 unknown 恢复历史时，后续满足全部通过条件会进入人工复核。普通证据缺失可在完整证据到齐后重新核验。

passed 还要求发送 preflight 未找到旧对象、一次发送尝试、原 HTTP 成功，以及 result、独立 verifier 和最终 cleanup 观察到的写入数均为 1。verifier 核对相同 message_id、client_message_id、sender、conversation、sent 状态、deleted_at 及只读事务声明。

## 只读恢复与 cleanup

--lookup-receipt 消费独立只读适配器生成的收据。调用方每次查询使用新文件名。收据声明相同 identity、read_only=true、found、唯一 count、message_id、sent_status 和 deleted_at。查询不可用时记录 lookup_status=unavailable。命令每次最多消费一份有大小上限的本地查询结果。

本轮替身从子进程实际写入的 service.json 按 client_message_id 读取对象，再生成 lookup 收据。真实 API/数据库适配器由后续接入阶段提供。恢复程序本身的业务动作集合为空，具备写入能力的执行器需要独立授权与正常入口。

cleanup 通过独立收据分别确认 schema_absent、fixture_files_absent、processes_stopped 和 device_lock_released，并记录最终 write_count。--cleanup-observation 接收新的清理观察。原始 cleanup receipt 与新的观察都保留。历史观察的文件摘要在重复恢复时再次检查。

本轮 cleanup 实验使用 disposable sentinel 文件模拟四种资源。测试显式中断和重试这些替身资源的清理，并重复执行一次。实际进程停止、真实 schema、真实设备锁与临时 fixture 的清理需要相应平台 verifier 的运行证据。

## 可重复验证

~~~bash
.venv/bin/python tests/recovery/run_suite.py artifacts/process-recovery/new-round-1
.venv/bin/python tests/recovery/run_suite.py artifacts/process-recovery/new-round-2
.venv/bin/python -m unittest discover -s tests -v
~~~

每个专项运行要求新的输出目录，保留每个测试目录、故障触发结果、原始文件、恢复收据、源文件摘要、命令、退出码、逐场景 JSON、日志和离线 JUnit。所有场景创建独立 run_id。JUnit 的 testcase 包括子场景，results.json 同时记录 unittest 入口数量。

tests/recovery/worker.py 在阶段边界输出 READY，父测试使用有界等待后发送 SIGKILL，并核对真实 -9 退出码。恢复后检查原始日志字节与服务替身的写入数量。并发测试分别启动 6 个 journal 追加进程和 4 个恢复进程。

存储原语可参照 Python 官方 os 与 fcntl 文档。本实现以本机测试结果核对其使用方式。[os 文档](https://docs.python.org/3/library/os.html) [fcntl 文档](https://docs.python.org/3/library/fcntl.html)
