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
- 两个 JUnit 只在替身和设备模式出现。设备模式需显式传入 --device，使用现有专用游客设备、同一产品 Metro、IOS_METRO_PORT、MAESTRO_BIN 2.14.0。固定流程为 message-b-ready、message-b-receive。设备锁由同一 worker 持有，ui/ 保留 RunRecorder 原始 JUnit、截图、页面树和设备信息，run/ 保存带身份属性的 JUnit 副本并校验原件摘要。设备路径本轮未实测。
- 阶段日志保存原始 PID、身份和收据摘要。完整 manifest 和索引只在流程正常收尾时封存。中断后按日志完整前缀核验已完成维度。恢复观察文件须被 .recovery/ 序号链引用且摘要匹配。schema、临时目录、fixture 进程、适用的设备锁与真实到达计数由父进程独立回读。原始失败与后续观察分别保留。

## 替身验证

~~~bash
python tests/recovery_message/run_suite.py artifacts/recovery-message/new-1
python tests/recovery_message/run_suite.py artifacts/recovery-message/new-2
python tests/recovery_message/run_suite.py artifacts/recovery-message/new-1 --compare-with artifacts/recovery-message/new-2
~~~

逐场景比较退出码、阶段、API、UI、verifier、恢复次数、POST、cleanup 字段和索引文件集合。每份索引和清理收据按原始字节校验。独立 run 的身份和时间会改变原始 SHA-256，比较文件保留两份实际摘要。替身 JUnit 仅记录 Python 测试及离线模拟 UI。
