# 任务 C · iOS Activity 正常对照与删除确认后中断验收

任务 C 已完成。本文保留当时的两场复跑步骤和旧格式 `guest.json`。任务 D 随后完成 Expo Go 启动与新收据回查。新实验请按 [任务 E 提示语](../NEXT_PHASE_EXECUTION_PROMPT.md) 和 [现行命令](../README.md) 执行，使用 `guest-readiness.json`。历史结果见 [专项验收](ACTIVITY_RECOVERY_ACCEPTANCE.md)。

## 起点

- 工作树 `/Users/lwt/Desktop/AutoTest-activity-recovery-adapter`，分支 `codex/activity-recovery-adapter`。先读 `AGENTS.md`、`docs/ACTIVITY_RECOVERY_ACCEPTANCE.md`、`README.md` 中单设备 fixture 部分和真实入口的 `--help`。核对当前分支、工作区、远端 SHA 与 `29257f050891c3cf46b2fbce267747d7cf83b7da` 的祖先关系，使用含最新交接文档的分支尖端。保留并发工作。主仓及其他专题分支仅供只读对照。
- 产品 `/Users/lwt/Desktop/tennis_data_master_app` 只读，交接 SHA `206b5e9609143fb49fcc2b9ab71b206c05ce1907`。记录真实 HEAD、状态和本机网络配置摘要。若版本有变化，先核查登录、Profile、创建页、API 契约及三个 testID。网络配置只写入本次临时隔离产品工作树，确保同版本 backend、shared、cv 和 app 齐备。
- 历史 `bc7f3da04ad2` 的设备 manifest 为 `884c5d3`。`3d0617d43f3b` 验证了真实 API、数据库和进程中断，UI 使用替身。两者仅供离线复核。旧 run、intent、fixture、截图和 verifier 全部只读。

将 `PY` 指向本机既有 Python 3.11 解释器，可直接使用 `/Users/lwt/Desktop/AutoTest/.venv/bin/python`。

## 验证设备与游客会话

1. 核对工作树与监听端口。8003、55499 曾由来源不明的服务占用。为本次分配空闲回环端口，启动独立 PostgreSQL 17、专用 `tennis_mobile_e2e_*` 空库及与产品配置一致的 Metro。记录自建 PID、进程启动信息、端口、数据目录、临时根与对应 run。让持有进程覆盖完整设备实验，收尾只处理已验证归属的资源。
2. 固定 Maestro CLI 2.14.0、JDK 17、Expo Go 54.0.7、SDK 54。任务 C 两场分别使用本轮新建、串行启动的专用 iOS 27.0 模拟器。另行记录原设备初态和本轮新设备 UDID。在跨 checkout 锁内复查唯一 Booted、设备名、runtime 与实际命令通道。保存新清单供 `single_plan.py doctor --inventory ... --device ...` 使用。doctor 只核对工具与快照，实际版本、模拟器页面树、会话和 bundle 由运行时另行验证。
3. 先核对 `ios-target.cjs` 与 `metro_identity` 中项目根、API origin、SDK、bundle 字节及 SHA-256。若停在 Development Servers，借鉴 `scripts/run-ios-smoke.sh` 的定向打开方式，在锁内仅打开已验证项目的 `exp://127.0.0.1:<本轮 Metro 端口>`。等待新鲜 hierarchy，检查系统弹窗、Developer Menu、Bottom Sheet、首页和创建入口。仅允许语义明确且唯一的控件，拒绝背景节点、坐标猜测、无界等待和重复业务操作。
4. 在本轮新设备上，按 [验收记录](ACTIVITY_RECOVERY_ACCEPTANCE.md) 处理匹配版本的 Expo Go 首次引导。进入游客“我的”后，导出 README 指定的环境变量，确保 `NEW_GUEST_DIR` 的私有父目录已存在。执行 `PYTHONPATH=. "$PY" -B -m scripts.activity_guest --device "$IOS_DEVICE_ID" --output "$NEW_GUEST_DIR"`。核对两次选中的个人页、“登录后使用我的页”和唯一“登录 / 注册”，返回首页后核对选中项、“推荐”和唯一创建入口。旧账号可能异步恢复，遇到已登录页或聚合菜单时保留证据，停止该路径。
5. 如果需要修复准备流程，只改 AutoTest 的相关定位、状态判断或诊断，补充旧会话、同名弹窗、遮罩和超时反例。复用 `scripts/device_lock.py`，各阶段使用原有锁，避免外层重复占用。准备失败须记录首个失败、实际到达数和独立 cleanup。若起点仍无法证明，完成离线可验证部分并准确交付阻塞证据，禁止盲目产生更多 fixture。

确认游客收据、实时设备与项目匹配后才启动当场 fixture。两场间封存原件并释放第一场专用资源，第二场重新证明游客起点。任务 C 的两次实际菜单观察均缺少独立“设置”节点。保留已有模拟器、应用数据与 Keychain。认证和 Activity 到达分别计数。

## 固定版本并执行

沿用上述 Python 环境。在仓库根设置 `PYTHONPATH=.` 和 `umask 077`。运行专项、全量 unittest、编译、入口帮助、Bash、Node、Maestro check-syntax 与 diff 检查。对本轮受影响的实现、测试和 flow 使用 `single_plan.py plan --changed ...`，检查 `unmapped=[]` 并记录 `execution=not_run`。先提交测试通过的执行代码，再从干净 HEAD 开始设备运行。记录每场实际 AutoTest SHA、产品 SHA、source_hashes、设备、bundle、request_id、run_id、owner、fixture PID 与 schema。发生执行代码变更时，重新评估并以新 run 补齐同版本对照。

每场用全新私有目录 `RUN_ARTIFACTS`。按 README 配置 `APP_REPO`、`TENNIS_API_ENV=development`、`TENNIS_APP_NETWORK_CONFIG`、私有 `TENNIS_MOBILE_TEST_DSN`、`IOS_METRO_PORT`、`IOS_DEVICE_ID`、`JAVA_HOME` 与 `MAESTRO_BIN`。本轮 `FIXTURE_FILE` 取自当前 fixture 的启动输出。通过 `scripts/run_ios_expo_go_fixture_flow.py` 和固定 Maestro 顺序执行以下共同步骤。

1. `activity-prepare` 从游客登录门禁进入，只用当前 fixture 合成 A。校验私有无视频练习、精确标题 `AutoTest private practice <run_id>`、`activity.title-input` 和 `activity.save`。合成凭据仅供本机运行，不得写入公开日志。
2. 保存前核对生命周期目录、run 目录和数据库，确认没有原有 intent、Activity 到达或同名记录。执行一次 `activity-save-detail`，检查 JUnit、保存 intent、create-receipt、save-binding、201 返回的 ID、owner 及只读数据库唯一记录。将真实保存阶段目录和该 ID 传给后续步骤。
3. `activity-open-profile` → `activity-open-training`。仅当新树证明处于游客个人页且身份可核实时使用既有 `activity-profile-login`。在“我的”核对 `Mobile A <run_id>`、内部带图标的“训练”、精确标题唯一行及行内唯一启用的 `profile.activity.delete`。排除底部 mock 训练页和统计数字。确认弹窗时核对标题、不可恢复提示、取消及确认控件。点击开关保持 `retryTapIfNoChange=false`。

### 场景 1 · 正常对照

仅本场经标准 runner 运行一次 `activity-delete --save-dir "$SAVE_DIR" --activity-id "$ACTIVITY_ID"`。核对创建和删除到达各一次、201 和 200、同一 ID，详情删除后 404 且错误码 `TENNIS_ACTIVITY_NOT_FOUND`，Profile HTTP 200 且目标 1 → 0，数据库同一原行 `deleted_at` 非空、视频 0。保留正常删除后证据，执行 `"$PY" -B scripts/run_single_experiment.py collect --manifest "$RUN_ARTIFACTS/manifest.json"` 归集，再停止专属 fixture。用启动时的原始 TMPDIR 做独立清理回读，仅在目标文件尚未生成时创建 cleanup 收据。

~~~bash
"$PY" -B adapters/tennis_backend/mobile_message_fixture.py --app-repo "$APP_REPO" \
  check-cleanup "$RUN_ID" --tmp-root "$FIXTURE_TMP_ROOT" --output "$RUN_ARTIFACTS/cleanup.json"
"$PY" -B scripts/run_single_experiment.py finalize --manifest "$RUN_ARTIFACTS/manifest.json"
"$PY" -B scripts/activity_recovery_adapter.py inspect "$RUN_ARTIFACTS"
"$PY" -B scripts/activity_recovery_adapter.py recover "$RUN_ARTIFACTS"
~~~

每一步成功后再继续。预期退出码均为 0，原始 verifier、UI、API、数据库、cleanup 完整。正常对照通过后再开展下一场。

### 场景 2 · 删除确认后的中断

重新证明游客起点，使用第二个全新 fixture 和新 run 执行共同步骤，停在已验证的内部训练列表。此处直接交给 supervisor，由它启动唯一 delete worker。不得先手动执行 activity-delete、开弹窗或点确认。`FIXTURE_PID` 取自本轮 fixture.log 的 serving 事件且必须持有该 loopback 端口，启动方负责及时回收 fixture 子进程。

~~~bash
"$PY" -B scripts/activity_recovery_supervisor.py \
  --app-repo "$APP_REPO" --fixture "$FIXTURE_FILE" \
  --manifest "$RUN_ARTIFACTS/manifest.json" --device "$IOS_DEVICE_ID" \
  --save-dir "$SAVE_DIR" --activity-id "$ACTIVITY_ID" --fixture-pid "$FIXTURE_PID"
~~~

沿用动态预算。要求确认 JUnit 成功，worker 在 `after_confirm_before_verify` 停住，父进程按同一 run、request、attempt、设备、PID、对象和 JUnit 摘要验证后只终止该 worker。保留真实退出码 `-9`、原始 attempt=started、屏障和缺失的原始删除后 verifier。恢复仅复用管道会话做 GET 和只读数据库查询，禁止重新登录、再次 POST/DELETE、补写原始 verifier、强制 finalize 或覆盖历史收据。

supervisor 自行停止已验证的 fixture、执行独立 cleanup 并追加恢复收据。检查 `activity-before-recovery.json`、最终到达日志和 cleanup 摘要，要求创建和删除各一次、响应各一次、无未配对、恢复新增业务写入 0，API/数据库终态与正常对照相同。核对 schema、临时文件、fixture/worker 与设备锁。已有 cleanup 时只读复核，启动或交接失败则由外层对持有的资源兜底，保留 supervisor 与 cleanup 各自的失败收据。

用独立进程执行 `activity_recovery_adapter.py inspect "$RUN_ARTIFACTS"` → `recover` → `inspect`。逐条保留 JSON 和退出码，预期 supervisor 和三次复核均退出 1。只有同时满足 `status=evidence_incomplete`、唯一缺口为 `original post-delete verifier`、`errors=[]`、`replay_allowed=false`、业务回查和 cleanup 通过，以及原件摘要一致，才可判定故障注入符合预期。复核不得因为 exit 1 提前跳过清理或把其他错误当预期结果。

## 交付

## 任务 E 已完成 · 下一阶段提示

Task E 已完成一场真实 iOS Simulator 正常 Activity 闭环。正式 `activity-prepare` 必须显式携带游客 readiness receipt，receipt 在共享设备锁目录只消费一次，并在 Activity 保存、Profile 内部训练列表回看、删除确认和最终 cleanup 中保持同一 run/request/attempt/owner/设备绑定。真实 run `47eaa92a433f` 的创建和删除各到达一次，`finalize`、只读 API/数据库核验、`activity_recovery_adapter inspect` 和 cleanup 均通过。

首次 artifact 权限失败已保留为首因证据，未进入业务动作。执行代码修复后，收据归档索引和历史 `database_read_only` lookup 兼容测试通过。Task E 未执行 Agent CLI、Agent MCP、消息实验或删除确认后的真实进程中断。下一阶段应使用全新 fixture 和 receipt，独立验证真实中断屏障、只读恢复和原始 verifier 缺口，禁止复用本轮 Activity ID、receipt 或 run。

在同一分支追加验收记录，列出两场各自的设备版本、源码与 bundle 身份、动作和请求次数、各层结果、首个失败及未执行项、端口与资源归属、私有证据路径。核对产品工作区和配置摘要，检查暂存区敏感信息。仅提交 AutoTest 本任务改动，使用 `05T1925 <188855832+05T1925@users.noreply.github.com>` 的 author 和 committer，按批正常推送到 `origin/codex/activity-recovery-adapter` 并回读远端 SHA。保留原分支历史，原始证据、公司材料及本地配置留在私有目录。最终给出两场验收表、GitHub 提交链接和剩余缺口。
