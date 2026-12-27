# Activity 恢复下一阶段提示语

继续使用分支 `codex/activity-recovery-adapter`，当前代码提交为 `bb218600f82cf3f78607bb0f58b05ebb22359b76`。产品仓 `/Users/lwt/Desktop/tennis_data_master_app` 只读，保持 `206b5e9609143fb49fcc2b9ab71b206c05ce1907` 和既有工作区状态。不要重放任何已有 run 的保存或删除。

## 目标

使用全新 fixture、全新 run_id 和一个可证明的干净 iOS Simulator，完成一次 Activity 正常保存及安全删除。固定 Maestro 在最终删除确认成功、原始 verifier 开始前发布 `after_confirm_before_verify` 屏障。父进程只终止停在该屏障的本轮 worker，随后执行独立只读 API/数据库 recovery 和 cleanup。

结果必须明确区分正常业务状态和证据完整度。预期 worker 退出码为 `-9`，创建 POST 和删除 DELETE 各到达 1 次，恢复新增业务写入为 0，原始 verifier 缺口保留，整体状态为 `evidence_incomplete`。

## 进入条件

1. `single_plan.py plan` 对本轮改动返回 `unmapped=[]`，`execution=not_run`。
2. `single_plan.py doctor` 读取一份新保存的设备清单，确认只有唯一 Booted 的 `Tennis-AutoTest-A`，UDID、iOS runtime、Expo Go、SDK、Java 17、Maestro 2.14.0 和 Metro bundle 均匹配。
3. 当前页面不在 Expo Go Developer Servers、系统弹窗、Bottom Sheet 或上一账号的已认证业务页面。页面 hierarchy 必须能证明合成 A 的会话和目标入口。
4. 新 fixture 的 schema、fixture 文件、owner、API origin 和设备锁均由本轮独占。保存前检查同 run 没有 `activity-save-intent.json`、`save-intent.json`、Activity 到达记录或已有对象。
5. 产品 HEAD、AutoTest HEAD、Metro bundle SHA-256、设备身份和所有 flow/source 摘要写入新 manifest。

如果任一进入条件不可证明，停止所有业务写操作，保留诊断 hierarchy、截图、JUnit、fixture lifecycle 和 cleanup 收据。

## 执行顺序

1. 先运行替身和静态检查，确认 recovery contract、supervisor 屏障、重复 DELETE、响应丢失、错误 owner、错 ID、错设备、超时和 cleanup 中断反例仍严格失败。
2. 启动新的专用 fixture，记录 run_id、request_id、schema、owner、API origin 和 fixture PID。不要复用 `bc7f3da04ad2` 或任何历史 run。
3. 用固定 Maestro 完成 `activity-prepare` 和 `activity-save-detail`。保存前写入不可覆盖的 save intent。成功后只从同一 run 的 create receipt、owner、标题和只读 verifier 绑定唯一 Activity ID。
4. 完成 `activity-open-profile` 和 `activity-open-training`。在 `我的 → 内部训练` hierarchy 中锁内核对精确标题、owner 归属、唯一行和行内启用的 `profile.activity.delete`。禁止把底部 mock `训练` tab 当作后端列表。
5. 打开删除弹窗，保存行 hierarchy、截图和弹窗 hierarchy。核对弹窗标题、不可恢复语义、取消控件、唯一确认删除控件和同一 Activity ID。若目标聚合、标题多条、控件不唯一或设备断连，停止。
6. 最终确认前原子写入 delete intent，绑定 save intent、run_id、request_id、owner、Activity ID、设备、bundle、源码摘要，并固定 `retryTapIfNoChange=false`。
7. 用 supervisor 启动本轮唯一 delete worker。worker 完成最终确认后必须在 `after_confirm_before_verify` 屏障停住，不能先运行删除后的 API/DB verifier。父进程只对该 PID 发送一次 `SIGKILL`，记录真实退出码 `-9`。
8. worker 被终止后，父进程只做同一 fixture 和同一身份的有界 GET 及只读数据库查询。核对详情 404、`TENNIS_ACTIVITY_NOT_FOUND`、Profile 列表匹配 0、同一数据库原行 `deleted_at` 非空和 0 个视频。禁止重新登录、再次点删除、再次 POST/DELETE 或替换原始 verifier。
9. 停止 fixture，独立运行 `check-cleanup`，核对 schema、临时文件、fixture 进程和适用设备锁。恢复收据和 cleanup 收据分开写入，原始阶段收据、JUnit、hierarchy、截图和缺失 verifier 原样保留。
10. 对 run 运行两个新进程的 `activity_recovery_adapter.py inspect/recover`。任何原始缺口、未知结果或恢复历史都必须保留，`replay_allowed` 必须为 `false`。

## 通过条件

- create arrival count 恰好 1，HTTP 201，返回的 Activity ID 与保存 binding 一致。
- delete arrival count 恰好 1，HTTP 200，路径中的 Activity ID 与保存 binding 一致。
- worker 的退出码为 `-9`，故障注入点确实是 `after_confirm_before_verify`。
- recovery 只读查询确认同一 Activity ID 已软删除，恢复新增业务写入为 0。
- 原始 verifier 尚未完成这一事实被保留，整体为 `evidence_incomplete`，不能升级为 `passed`。
- 独立 cleanup 通过，且不覆盖原始收据。

## 停止条件

目标 Activity 不唯一、owner 或设备不匹配、fixture identity 不匹配、历史 intent 已存在、服务端到达数异常、响应状态未知、Simulator 断连、页面控件聚合、worker 未停在屏障或退出码不是 `-9` 时，停止写操作。只做有界只读恢复和清理，保留首个失败。

## 覆盖边界

固定 Maestro CLI 负责 UI 操作和 JUnit。API probe 与数据库 verifier 负责业务真值。supervisor 负责进程中断和资源回收。脚本化 Agent CLI 与 Agent MCP 不得代替固定 Maestro，也不得取得业务写入权限。Node、Python、Bash 和 Maestro syntax 检查只代表静态或替身层证据。

## 交付

验收文档必须报告新 run_id、Activity ID、owner、设备、产品和 AutoTest SHA、bundle 摘要、create/delete 到达数、HTTP、UI、API、DB、recovery、cleanup、worker 退出码、首个失败、未执行项、证据路径和清理结果。设备收据的实际源码版本必须与最终提交逐字段比对，版本不同则单独标记，不能把旧收据写成最终提交的设备通过。
