# v2.6.7-dev2 实机安装与单次重启验收记录

日期：2026-10-31。候选源码提交：`bb6032d`。候选版本：`v2.6.7-dev2 / versionCode 41`，framework-only，未发布。候选包 SHA-256：`498b3e5bdfca7c202d594e6519126b9424a7d0df5bb49a43d58837ef565b0d33`。

## 验收范围

本记录覆盖获授权安装、一次重启和该次新开机后的模块文件、挂载、框架状态及卫星组件只读状态检查。候选安装前，设备运行 `v2.6.7-dev1 / versionCode 40`。

298 项完整离线回归及包语义检查在主机和模拟环境中完成，见[增量修复说明](INCREMENTAL_FIX_20261031.md)。这些结果与下列手机开机证据分开记录。

## 安装与启动

- 安装回执确认安装包版本为 `v2.6.7-dev2 / versionCode 41`，摘要与本记录开头一致；回执记录本次只执行一次授权重启。
- 重启后确认进入新 boot。活动模块目录的 13 项静态文件校验通过，dev1 的四项完整载荷路径均不存在。安装回执记录暂存时也有 13 项静态文件校验通过，四项旧载荷均无残留。
- `post-fs-data` 开机记录为 `skipped / no_eligible_group`。dev2 包采用 framework-only，未提供四项完整载荷，因此本次未尝试四文件挂载符合包模式预期。

## 四个目标文件与挂载状态

PID 1 的 `/proc/1/mountinfo` 中没有以下目标路径对应的精确文件 bind 项；冲突检查报告的精确目标挂载项数量为 0。

| 目标路径 | 本次启动读取的 SHA-256 | 与 dev1 对应载荷字节相同 |
| --- | --- | --- |
| `/vendor/firmware/carrierconfig/cfg.db` | `081dd5de6b755f4819f5ac4a127bd9ae6da3bf4b72dc0890324a92d7ecad8d8b` | 否 |
| `/vendor/etc/open_carrier_info.dat` | `3704b6d7e0f9fe8c792d68dbb75c4001d26137cf4edf6f1f7d51c26175867a8f` | 否 |
| `/product/etc/CarrierSettings/others.pb` | `a294daaec7bf2c507cb2065828581e05221fdaa66a77f9d2195d47148876249f` | 否 |
| `/product/etc/CarrierSettings/default.pb` | `4f3b1bdff5c48397a419f1f7618512726dbce7b57c5cb76dd6ba5347ee5749f4` | 否 |

这次比较确认四个目标文件都不再等于 dev1 模块提供的相应载荷字节。检查没有逐项审阅设备上厂商配置的全部内容，不能据此确认四个目标文件已完全等同原厂镜像。

## 框架配置读回

开机约 165 秒的健康快照为 `healthy`、`framework-only`，且状态数据新鲜。`mountCheckState=not_required`；挂载文件数、已验证文件数和消费者视图均为 `null`，因此该健康快照没有报告四文件挂载成功。

新鲜的 status schema 4 快照记录一个目标订阅，六项受管键均与策略相符：

- `vonr_on_by_default_bool=true`
- `vonr_setting_visibility_bool=true`
- `carrier_wfc_ims_available_bool=true`
- `carrier_volte_available_bool=true`
- `carrier_nr_availabilities_int_array=[1, 2]`
- `vonr_enabled_bool=true`

开机约 288 秒的这次状态快照为 `wrote=false`，表示该次检查没有发起写入。本次开机 39 秒时已经完成一次写入，审计记录见下节。

## 卫星组件状态

安装前后和重启后的 Settings 包状态均将 `SatelliteEligibilityJobService` 记录为显式启用，组件查询成功解析。本次安装和重启过程中没有修改该组件状态。Settings 页面启动与可见性结果见下节。

## radio/IMS 状态、Settings 页面与待补充验证

只读 radio 快照（`dev2-radio-summary.json`，本地时间 2026-10-31 13:21）记录 slot 0 的 canonical IMS 状态为 `REGISTERED(2)`，注册传输为 WWAN。该时点 RAT 为 LTE，未观察到 `NR_SA`；蜂窝数据承载与 IMS 承载均为 `CONNECTED`，两者 MTU 均为 1500。IMS 注册与承载连接不能作为 5G SA 或 VoNR 验收结果，因此 5G SA 未通过本次验收。

模块写入审计记录开机 39 秒时一次 `persistent=false` attempt 和一次 `readback_passed`，失败数为 0；开机 288 秒的最新状态快照为 `wrote=false`，没有重复写入。本次安装后没有再安装、重启、切换网络或主动通话。NR 首选配置已确认包含 NR，但最新 radio 快照仍显示 LTE。用户补充，dev1 开机后也曾出现相同的 LTE 附着现象，需经飞行模式及 LTE→5G 手动重选才会激活；本次 dev2 未做受控重选网测试，待验证该激活触发因素。现有证据尚不能把 LTE 状态归因于完整载荷变化。四个系统原文件已采集至 `../evidence/dev267_dev2_install_20261031/current-system-files/`，并完成主机结构对照，摘要见 [`dev2-stock-delta-summary.md`](../../evidence/dev2-stock-delta-summary.md)。当前 IMS 已连接，但配置文件不能说明运行时 APN 数据库实际采用了哪些条目。最终验收结论暂缓，待受控重选网测试后更新。

### USER 同值重提交观察（2026-10-31）

用户明确批准一次同值重提交。槽位与订阅校验、通话空闲检查均通过；操作前写入一次性意图记录。本次只调用一次 `USER` allowed-network-types setter，提交值仍为 `588799`，返回码为 `0`。前后 `user=588799`、`power=654335`、`carrier=578439`、`enable_2g=545668` 四项 reason 值逐字一致。

操作前与操作后的 radio 快照均记录 slot 0 data RAT 为 LTE、canonical IMS 状态为 `REGISTERED(2)` 且注册传输为 WWAN。此后 0 到 60 秒共 13 次采样均为 `LTE,IWLAN`。采集到的 radio allowed/preferred 网络类型前后原有 6 项保持相同，未见新的 RIL 请求或响应。没有出现飞行模式、重启或模块维护操作。

操作前后 crash buffer 文件均为空；已采集的 radio logcat、telephony debug 和 telephony registry 中未发现新的相关异常。此次没有采集 main 或 system buffer，因此本条只描述这些已采集的来源。缺少新的 RIL 请求或响应日志不能单独证明系统没有处理同值设置，也不能证明发生了网络激活。当前 LTE/IWLAN 观察不能证明配置缺失或 5G SA 已恢复。

助手自动执行“NR 位关闭 5 秒后恢复”的实验仅完成准备，没有执行；用户选择自行切换，由助手只读采集。本次同值提交没有改动其他 reason 值。本记录的操作证据位于仓库外 `../evidence/nr_same_value_20261031`，包括 `one-shot-intent.json`、`setter-result.json`、`summary.json` 及 before/after 状态采集。

### 用户手动 LTE→5G 切换（2026-10-31）

用户报告手动切换后仍无法进入 5G。电话服务 LocalLog 确认目标订阅 USER 偏好发生两组去掉 NR、恢复 NR 的变化；这些事件已出现在 initial-phone 快照中，因此发生在轮询首样之前。轮询 19 次均为 `LTE,IWLAN`，四项 reason 值未再改变。不能据轮询值不变否定此前的手动操作。

合并日志中 `SET_ALLOWED_NETWORK_TYPES_BITMAP` 的请求与成功响应使用相同序号 `[0822]`，请求前的有效网络类型包含 NR；该事件发生在同一窗口的无线电重新初始化期间，尚未逐项对应到每次 UI 操作。随后仍驻留 LTE，最终 slot 0 的 IMS 状态为 `REGISTERED(2)`，注册传输 WWAN。成功响应确认允许网络类型请求被接收，尚未观察到 NR SA 注册。

同一窗口 `IS_N1_MODE_ENABLED [0820]` 返回 error 38／`INTERNAL_ERR`，厂商响应记录 `Invalid response`，框架记录 `Failed to Retrieve N1 Mode`。当前只确认查询失败，没有查明该失败是否阻止 SA 接入，也没有据此写入 N1 模式或未知厂商配置。

采集已结束，助手没有调用网络类型 setter、重启或清空日志。连续日志最终写入约 2.4 MB，时间戳范围按 UTC+8 换算为 13:45:18.949–13:47:28.872；补充只读日志 dump 约 4.2 MB，整体首尾为 13:16:03.185–13:47:29.586。多 buffer 的整体首尾不能证明每个 buffer 在整个区间均完整保留。连续日志早期查看为零字节，结束后文件已有内容；最终结论采用已落盘文件。电话 LocalLog 的时间文字与 epoch 换算存在偏移，此处保留事件顺序，未直接把两者文字时间等同。

证据位于仓库外 `../evidence/manual_nr_20261031_134520`。`manual-switch-summary.json` 在采集期间曾为中间快照，复核后已更新为 complete；最终状态同时依据 `capture-state.json`、`timeline.json`、final 快照与两份日志。5G SA 验收仍未通过，候选不发布。

### 重连后的只读复查（2026-10-31 20:19 起）

用户重新连接并解锁后，当前数据 RAT 仍为 LTE，slot 0 canonical IMS 状态仍为 `REGISTERED(2)`。当前六项配置符合策略，四项 allowed-network-types reason 与此前相同且均包含 NR。开机约 7 小时的模块审计仍只有开机 39 秒的一次 attempt 和一次 readback_passed，未增加配置写入。

运行时首选上网 APN 的显示名为 `ctlte`，protocol 为 IPV4V6，roaming protocol 为 IP，MTU/MTU v4/MTU v6 为 0，network_type_bitmask 为 0；该结果没有修改 APN，也没有把 MTU=0 当作实际链路 MTU。厂商无线电进程的文件描述符指向 `/vendor/firmware/carrierconfig/cfg.db`，确认进程打开了该文件，尚不能据此确认它选用了哪个 carrier 配置行。

属性 `persist.vendor.radio.config.carrier_config_dir` 指向的 `/mnt/vendor/modem_img/images/default/confpack` 不存在，RIL 进程根目录下也未找到该路径；当前实际 `/vendor/firmware/carrierconfig` 下有 cfg.db、confseqs、manifests 及映射文件。未确认属性路径在当前版本中的用途，因此没有创建目录或改写该属性。最新日志缓冲区中没有找到 N1 查询结果，不能用当前缓冲区替代较早的失败记录。

已把当前 dev2 安装目录以只读流导出至电脑，备份 tar 可解析，module.prop 为 versionCode 41；旧 dev1 回退 ZIP 的摘要再次核验通过。没有执行回退。本轮证据位于 `../evidence/nr_current_20261031_201953`，未更改网络、模块或卫星组件状态，也没有重启。

手机实际 `/system/framework/telephony-common.jar` 已只读拉取至电脑，SHA-256 为 `4b9e090be120621496bcf1818b25c44f8a3e311d825e38a3991b1ab3093304ac`。REA Android 工具拒绝 JAR 输入后，改用已有 Android SDK 37 的 dexdump 读取原始 classes.dex，此部分属于普通工具反汇编结果。GsmCdmaPhone 的实际 N1 查询响应分支在 exception 非空或结果无效时记录 `Failed to Retrieve N1 Mode` 并结束，不调用 `maybeUpdateModemN1Mode`；成功取得布尔状态后才缓存状态、判断是否需要设置 N1。所核对的 N1 方法没有功能开关分支。该控制流程能解释日志中查询失败后这条路径没有继续设置，但无法确认当时基带 N1 的真实状态，也无法独立证明 LTE 驻留的原因。

### dev1 对照安装与单次重启（2026-10-31）

用户明确批准在通话空闲后回退 dev1 并重启一次。安装前确认 dev2/code41、无其他模块待更新、卫星组件显式启用且可解析；新导出 dev2 安装目录并核对其清单与已知 dev2 包一致，13 个运行静态文件摘要全部相符，备份已落盘并复读核验。

dev1 ZIP 的已知摘要、sidecar 和全部 18 个包输出摘要核验通过，KernelSU 安装成功。首次 staged 清单比较因 ADB shell 将 LF 转为 CRLF 而暂停，JSON 内容完全一致；后续使用手机端 sha256sum 确认清单与原包字节摘要一致，并验证 17 个 staged 运行文件。KernelSU 安装期间已更新 active module.prop 的版本文字，故没有以该文字变化判断手机已重启。

完成 staged 检查、再次确认通话空闲、卫星组件保持启用及 boot ID 未变后，先将一次性重启记录 fsync 至电脑，再发送一次 adb reboot，返回码为 0。安装只执行一次，重启只执行一次；校验暂停期间没有重复安装或重启。当前等待 USB 调试重新连接，重启后四项挂载、框架配置、RAT 和 IMS 尚未读取，不据安装完成宣告 5G 恢复。证据目录为 `../evidence/dev1_ab_restore_20261031`。

### dev1 重启后对照结果

USB 调试恢复后自动保存第一份快照，用户确认解锁、重新连接且未切换网络。电话服务 slot 0 的 voice/data RAT 均为 `20(NR_SA)`，canonical IMS 状态为 `REGISTERED(2)`，注册日志明确为 WWAN。同期模块 status 的观察时点为开机 21 秒，targetCount=0、subscriptions 为空，写入审计文件尚不存在。该时间顺序说明这次 NR_SA 接入发生在本模块本次开机的框架覆写之前；不能用晚于该时点的框架写入解释最初接入。

开机 149 秒的自动健康记录为 healthy：四个目标在 init 命名空间各有一个精确挂载；六个预期消费者的四文件视图均已验证；17 个运行文件及清单与 dev1 包一致；一个目标订阅的六项框架配置读回一致，protectedConfigChanged=false。框架此时已完成一次写入。后续电话快照仍为 NR_SA 和 IMS REGISTERED(2)。卫星服务仍显式启用且可解析，采集到的 crash buffer 为空。没有进行主动语音通话或夜间功耗测试，因此 VoNR 实际通话、长期稳定性和发热问题仍待验证。

dev1 的同一开机日志也包含 `IS_N1_MODE_ENABLED` error 38／INTERNAL_ERR，而当前 NR_SA 已接入。因此此前观察到的 N1 查询错误不足以单独解释 dev2 未接入 5G，不能据此强制写入 N1。错误行中的 `ret=false` 属于失败请求的返回占位，不能作为有效 N1 状态布尔值；验收脚本已修正此解析，保留原始日志及 `summary-corrected.json`。

本次对照支持继续定位旧载荷与原系统配置的差异。四项载荷一同恢复且经历了重启，尚不能把效果归到某一个文件，也未排除网络环境或重启带来的影响。当前保留 dev1，不发布 dev2，不再自动切网或重启。首份快照位于 `../evidence/nr_current_20261031_203502`；完整检查位于 `../evidence/dev1_ab_restore_20261031/afterboot/run_20261031_203644_434245/summary-corrected.json`，其中全部 14 项检查通过。回退前状态另已归档到同目录树的 beforeboot 文件夹。

Settings 首页启动与可见性检查通过：启动命令返回 `Status: ok`，12 秒后 Settings Activity 为 Resumed、窗口处于焦点，设备已解锁；没有新 Settings 崩溃记录或组件解析异常。用户确认解锁后首页正常。检查记录 `networkChanged=false`、`componentStateChanged=false`、`settingsConfigurationChanged=false`。

主动通话仍未验证。该候选仍未发布；本轮没有夜间功耗观察，也没有验证 7200 秒 SIP 到期是否造成掉线或已得到修复。

298 项主机离线回归只记录候选在主机与模拟环境中的检查结果；本记录只记录一次手机开机窗口中的观察。两类证据保持分开。

结构化实机证据位于仓库外的 `../evidence/dev267_dev2_install_20261031`：`install-receipt.json`、`postboot-summary.json`、`postboot-boot-mount.json`、`postboot-health-inspection.json`、`postboot-automatic-status.json`、`postboot-proc1-mountinfo.txt`、`postboot-target-hashes.json`、`postboot-old-payload-check.json`、`postboot-settings-component.json`、`settings-launch-summary.json`、`dev2-radio-summary.json` 和 `current-system-files/`。本记录不含设备序列号或 boot ID。
