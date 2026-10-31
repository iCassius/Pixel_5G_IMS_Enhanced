# 2026-10-31 增量修复说明

目标候选：**v2.6.7-dev2 / versionCode 41**。本说明前文记录了候选安装前的源码范围和设备状态；其后已获授权安装并完成一次重启，更新后的实机结果见文末“2026-10-31 实机安装与单次重启验收”。

## 安装前设备与卫星组件证据

取证目录为仓库外的 `../evidence/satellite_crash_20261031_125531`（相对 PixelIMS 根目录）。快照记录 Pixel 10 Pro XL、Android 17／API 37、构建 `CP3A.260905.009`。模块状态为 v2.6.7-dev1、versionCode 40；健康记录显示四项文件挂载通过、框架六项读回通过，消费者解析和业务验证仍未确认。本次开机 uptime 约 10 小时 42 分；当前 boot 的写入审计有一次 `attempt` 和一次 `readback_passed`，末次状态为 `wrote=false`。这与 10 月 28 日的开机验证是不同启动，不能合并写入次数或健康记录。

Crash buffer 中有 12 条相同异常，调用栈进入 `SatelliteEligibilityJobService.schedule`、`SatelliteTileStateReceiver.scheduleEligibilityJob` 和 `handleSubscriptionOrConfigChanged`。异常时间如下；原始日志没有时区，本文不进行时区转换：

`10-30 22:15:39.778`、`22:15:40.027`、`22:15:41.486`、`22:16:01.384`、`22:21:36.331`、`22:21:40.336`、`10-31 07:13:11.858`、`07:13:14.000`、`08:13:43.769`、`08:13:46.936`、`08:33:27.807`、`08:33:31.244`。

同一采集摘要显示 User 0 的 Settings 包状态将该服务列在 `enabledComponents`，显式组件查询可解析，JobScheduler 快照列有 Job 108。系统日志另有一条 `10-31 08:36:50.450` 的警告，表示 Job 108 当时不在 JobStore。崩溃 buffer 记录的是历史异常；当前 enabled 状态和 Job 108 快照不能证明 Settings 页面已成功打开或作业之后正常完成，也没有证据说明组件状态何时、由谁改变。本次取证没有修改组件设置、启动 Settings、清空日志或重启。

10 月 28 日的历史窗口记录的是组件禁用、当时没有找到该服务登记的作业，以及 3394 条开始和 3394 条结束记录；开始与结束需配对，不能相加当执行次数。该窗口另有六次 `ctlte` 通用数据连接 `LOST_CONNECTION`，约 3.5–3.6 秒后恢复。10 月 31 日是另一启动和另一日志窗口，当前包状态及 Job 108 状态均不同，不能用来改写 10 月 28 日的计数或反推组件状态变更原因。

## 通信与功耗快照

10 月 31 日电话记录有三次 `ctlte` 通用数据承载 `LOST_CONNECTION`，按源时间恢复约需 4 分 43 秒、2 分 35 秒和 2 分 12 秒。记录的源时区未知，不能据此与 Settings 崩溃或 SIP 到期时刻对齐。它们是数据承载状态事件，不说明 REGISTER 超时或卫星作业导致了掉线。

同一网络快照中，电话日志记录 IMS 注册为 TRUE，IMS NR 承载 `rmnet2` 保持连接，通用数据承载 `rmnet1` MTU 为 1450；IMS 承载 MTU 为 1500。两者是不同网络，不能仅凭数值差异判错。日志含 P-CSCF 项，具体值已脱敏。没有捕获到 SIP REGISTER 的 Expires 响应或会话刷新报文；电话记录中的 IMS 注册状态和连接快照也不能替代 VoNR 通话测试。

此次电池快照为 92% 且正在充电，电池温度 31.1°C。它不是连续未充电息屏窗口，不能用于判断夜间功耗或归因发热。10 月 28 日的电量、热状态和射频标记属于另一采集窗口；本说明不合并不同日期的计数，也不把其他转述的循环次数、整夜耗电比例或数据承载重连间隔解释成已核实的 SIP 到期时间。

RFC 3261 规定 REGISTER 中客户端可请求注册时长，Registrar 的响应会给出其接受的时长；该 RFC 中的 7200 秒是示例，不是所有运营商或终端共用的设定。RFC 4028 的 `Session-Expires` 是独立的 SIP 会话计时器，涉及 INVITE／UPDATE 与 re-INVITE／UPDATE 刷新，不能和 REGISTER Expires 混为一个计时器。[RFC 3261](https://www.rfc-editor.org/rfc/rfc3261.html) [RFC 4028](https://www.rfc-editor.org/rfc/rfc4028.html)

## v2.6.7-dev2 候选范围

- 候选包采用 framework-only；不包含、不挂载 `cfg.db`、`open_carrier_info.dat`、`others.pb`、`default.pb` 四项完整文件。候选构建必须拒绝 `--with-private-payload`。
- CarrierConfig 只维护五项存在且为 Boolean 的 IMS／VoNR 参数，以及一项存在且类型正确、枚举已知的 NR 数组。写入前复核目标活动订阅、SIM 已就绪、运营商配置已识别和通话空闲；写入使用 `persistent=false`，并保留限频、审计和读回。
- SIM 等待最多进行 12 次、每次间隔 10 秒；仍未就绪时改为 120 秒周期复查。只读活动订阅，不对空槽发起 RIL 查询，不新增广播监听器、常驻 Hook 或 LSPosed 依赖。
- 不发送 `ACTION_CARRIER_CONFIG_CHANGED`，不执行 `pm enable`／`pm disable`，不修改 APN、MTU 或 P-CSCF。AOSP 上游 `CarrierConfigLoader` 会把真实覆写合并到运行时配置并更新订阅数据库，系统随后可沿自身路径发出配置通知；因此减少真实写入仍然重要。[AOSP CarrierConfigLoader](https://android.googlesource.com/platform/packages/services/Telephony/%2B/master/src/com/android/phone/CarrierConfigLoader.java)
- 框架模式健康卡片只报告框架六项配置。挂载检查标为 `not_required`，四项文件数量和消费者视图留空，不显示“4/4”。这些状态不表示设备上的原厂文件已经恢复，也不证明消费者已解析配置或通信业务成功。

本节撰写时设备运行 dev1 完整包；安装前，模块原有四项挂载状态不会因源码和文档改变而消失。dev2 安装后的开机、目标文件和框架状态见文末实机验收段。

## 候选验收结果

主会话已完成真实 Android SDK 构建，开发包与正式候选包均通过语义检查。完整离线回归的 298 项检查通过；其中取证解析测试组有 13 项用例，Java 规则分别通过 80 项兼容性、48 项健康状态、13 项完整性和 50 项写入保护断言。这些是主机与模拟环境的证据；手机实机证据单独列于文末。

已逐项确认新 ZIP 没有 `vendor_override/` 或 `product_override/` 内容，`full-files.tsv` 为空，`policy.json` 的 `full_files` 为 `{}`，SHA-256 与 sidecar 相同。正式候选包摘要为 `498b3e5bdfca7c202d594e6519126b9424a7d0df5bb49a43d58837ef565b0d33`。构建时使用 `--official-release` 只选择本地输出目录，没有发布 GitHub Release。

当前 dev1 运行目录已只读备份，归档可读，17 项现存静态文件的内容与清单一致；运行目录没有保留安装器脚本 `customize.sh`，该项也由运行时完整性检查明确排除。原 dev1 完整安装包仍可作为回退材料，尚未演练回滚。新候选安装前应确认通话空闲；从完整挂载包切换到框架模式需要重启，不能在运行中强制卸载厂商文件。依赖原完整载荷开放的 SA／VoNR 等能力可能变化，须在新开机后分别检查。

## 主源参考与适用限制

- [AOSP Settings Android 17 分支的 AndroidManifest.xml](https://android.googlesource.com/platform/packages/apps/Settings/%2B/refs/heads/android17-security-release/AndroidManifest.xml) 声明卫星资格 JobService 和 SatelliteTileStateReceiver，并将其置于功能标志下；这是公开上游代码，不替代设备上 SettingsGoogle 的实际 APK 检查。
- [AOSP JobSchedulerService](https://android.googlesource.com/platform/frameworks/base/%2B/7b7d575884cb9f94a8ee9cc3826016db006bc7e3/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java) 在服务组件查询失败时抛出与设备日志相同的“non-existent component”异常文本。它支持解释异常所指向的失败阶段，不能单独说明设备组件为何不可解析。
- [AOSP CarrierConfigLoader](https://android.googlesource.com/platform/packages/services/Telephony/%2B/master/src/com/android/phone/CarrierConfigLoader.java) 展示了上游 `overrideConfig(..., false)` 的运行时合并和订阅数据库更新流程。Pixel 厂商实现仍需以设备实测为准。

以上前文整理的是安装前日志、包状态和源码范围。之后完成的授权安装与一次重启，以及该启动的实机检查，记录如下。

## 2026-10-31 实机安装与单次重启验收

### 候选安装与开机记录

- 安装对象为 `v2.6.7-dev2 / versionCode 41` framework-only 候选，包 SHA-256：`498b3e5bdfca7c202d594e6519126b9424a7d0df5bb49a43d58837ef565b0d33`。安装前设备运行 `v2.6.7-dev1 / versionCode 40`；安装回执记录候选安装及一次获授权的重启。
- 重启后确认进入新 boot。活动模块目录的 13 项静态文件校验通过；dev1 的四项完整载荷路径在活动目录中均不存在。安装回执的暂存检查也记录 13 项静态文件通过，且四项旧载荷均无残留。
- `post-fs-data` 开机记录为 `skipped / no_eligible_group`。该候选采用 framework-only，四项载荷不在包内，因此本次跳过四文件挂载属于预期状态。

### 目标文件与挂载检查

PID 1 的 `/proc/1/mountinfo` 对以下四个目标路径均未发现精确文件 bind 项；冲突检查记录的精确目标项数量为 0。

| 目标路径 | 本次启动读取的 SHA-256 | 与 dev1 对应载荷字节相同 |
| --- | --- | --- |
| `/vendor/firmware/carrierconfig/cfg.db` | `081dd5de6b755f4819f5ac4a127bd9ae6da3bf4b72dc0890324a92d7ecad8d8b` | 否 |
| `/vendor/etc/open_carrier_info.dat` | `3704b6d7e0f9fe8c792d68dbb75c4001d26137cf4edf6f1f7d51c26175867a8f` | 否 |
| `/product/etc/CarrierSettings/others.pb` | `a294daaec7bf2c507cb2065828581e05221fdaa66a77f9d2195d47148876249f` | 否 |
| `/product/etc/CarrierSettings/default.pb` | `4f3b1bdff5c48397a419f1f7618512726dbce7b57c5cb76dd6ba5347ee5749f4` | 否 |

这些摘要比较只确认本次读取的四个目标文件与 dev1 模块载荷字节不同。本文没有逐项审阅设备上厂商配置的全部内容，因此不据此判断它们已完全等同原厂镜像。

### 框架配置与卫星组件

- 开机约 165 秒的健康快照为 `healthy`、`framework-only` 且数据新鲜；`mountCheckState=not_required`。挂载文件数、已验证文件数和消费者视图均为空值，未报告四文件挂载通过。
- 新鲜的 status schema 4 快照记录 1 个目标订阅、六项受管键匹配。读回值为 `vonr_on_by_default_bool=true`、`vonr_setting_visibility_bool=true`、`carrier_wfc_ims_available_bool=true`、`carrier_volte_available_bool=true`、`carrier_nr_availabilities_int_array=[1, 2]`、`vonr_enabled_bool=true`。开机约 288 秒的这次状态快照为 `wrote=false`，表示该次检查没有发起写入；本次开机 39 秒时已经完成一次写入，见下节审计记录。
- 安装前后及重启后的 Settings 组件状态均显示卫星资格 `SatelliteEligibilityJobService` 显式启用，包管理器查询可解析。安装过程没有修改该组件状态。Settings 启动与页面可见性结果见下节。

### radio/IMS 状态、Settings 页面与待补充验证

只读 radio 快照（`dev2-radio-summary.json`，本地时间 2026-10-31 13:21）记录 slot 0 canonical IMS 状态为 `REGISTERED(2)`，注册传输为 WWAN。该时点 RAT 为 LTE，未观察到 `NR_SA`；蜂窝数据和 IMS 承载均为 `CONNECTED`，MTU 均为 1500。NR 首选配置已确认包含 NR，但本次 radio 快照仍显示 LTE，因此 5G SA 未通过本次验收。

模块写入审计记录开机 39 秒时一次 `persistent=false` attempt 和一次 `readback_passed`，失败数为 0；开机 288 秒的最新状态快照为 `wrote=false`，没有重复写入。本次安装后没有再安装、重启、切换网络或主动拨打电话。用户补充，dev1 开机后也曾出现相同的 LTE 附着现象，需经飞行模式及 LTE→5G 手动重选才会激活；本次 dev2 未做受控重选网测试，待验证该激活触发因素。现有证据尚不能把 LTE 状态归因于完整载荷变化。四个系统原文件已采集至 `../evidence/dev267_dev2_install_20261031/current-system-files/`，并完成主机结构对照，摘要见 [`dev2-stock-delta-summary.md`](../../evidence/dev2-stock-delta-summary.md)。当前 IMS 已连接，但配置文件不能说明运行时 APN 数据库实际采用了哪些条目。最终验收结论暂缓，待受控重选网测试后更新。

Settings 首页启动与可见性检查通过：启动命令返回 `Status: ok`，12 秒后 Settings Activity 为 Resumed、窗口处于焦点，设备已解锁；没有新 Settings 崩溃记录或组件解析异常。用户确认解锁后首页正常。记录显示 `networkChanged=false`、`componentStateChanged=false`、`settingsConfigurationChanged=false`。主动通话仍未验证。298 项主机离线回归与本段手机证据分别记录。当前候选仍未发布；本轮没有夜间功耗观察，也没有证据确认 7200 秒 SIP 到期是掉线原因或已被修复。

结构化实机证据保存在仓库外的 `../evidence/dev267_dev2_install_20261031`，包括 `install-receipt.json`、`postboot-summary.json`、`postboot-boot-mount.json`、`postboot-health-inspection.json`、`postboot-automatic-status.json`、`postboot-proc1-mountinfo.txt`、`postboot-target-hashes.json`、`postboot-old-payload-check.json`、`postboot-settings-component.json`、`settings-launch-summary.json`、`dev2-radio-summary.json` 和 `current-system-files/`。本记录不包含设备序列号或 boot ID。

## 补充：NR 首选项与四文件主机对照（2026-10-31）

只读读取记录 `user588799`、`carrier578439`、`power654335`、`enable2g545668` 四项配置档案均包含 NR。当前 radio 快照仍显示 LTE；受控激活尚未执行。用户报告 dev1 开机后也曾出现相同 LTE 附着，需要飞行模式及 LTE→5G 手动重选才会激活。当前现象仍待受控重选网测试，不能据此把 RAT 状态变化归因于移除完整载荷。

四个系统原文件已采集至 `../evidence/dev267_dev2_install_20261031/current-system-files/`，主机结构对照摘要见 [`dev2-stock-delta-summary.md`](../../evidence/dev2-stock-delta-summary.md)。Google/AOSP 官方 [`carrier_settings.proto`](https://android.googlesource.com/platform/tools/carrier_settings/+/refs/heads/main/proto/carrier_settings.proto) 定义 `CarrierSettings.apns` 为 field 3，指向 APN 列表；列表中的 `CarrierApns.apn` 是 repeated field 2。依据该 schema 解码，旧 CT 配置有 3 条 APN，当前系统文件有 2 条。

只记录与解释差异相关的非敏感摘要：旧互联网项 MTU 为 1400、旧彩信项为 1380；当前两项均未指定 MTU。旧互联网项与 IMS 项的漫游协议为 `IPV4V6`，当前两条现存项均采用 proto 默认 `IP`；旧彩信项本身也采用默认 `IP`。本文不展开 APN 值、账号或地址。当前 IMS 承载已连接，但文件列表不能说明运行时 APN 数据库是否采用这些条目，也没有核实 IMS 实际使用的 APN。此次没有修改 APN、MTU 或网络，这些文件差异没有证明当前 LTE、5G SA 接入或 7200 秒 SIP 的原因。

四个 NR 配置档案都包含 NR；没有找到可信的六键之外 SA 开关。NR timer 与 NR Advanced 相关字段只有低置信度的命名线索，没有公开语义或运行时消费证据；本次没有添加未知 CarrierConfig 键。飞行模式重选和 NR 位切换等激活实验尚未执行，最终验收结论暂缓。

## 补充：USER 同值重提交实验（2026-10-31）

用户明确批准一次相同 `USER` 值重提交。槽位／订阅校验和通话空闲检查通过；操作前写入单次意图记录。setter 仅调用一次，提交值为原值 `588799`，返回码 `0`。操作前后四项 reason 值 `user=588799`、`power=654335`、`carrier=578439`、`enable_2g=545668` 完全相同。

操作前后 slot 0 data RAT 均为 LTE，canonical IMS 状态均为 `REGISTERED(2)`、注册传输均为 WWAN。其后 0–60 秒共 13 次采样均为 `LTE,IWLAN`。采集到的 radio allowed/preferred 网络类型记录前后原有 6 项一致，未见新增 RIL 请求或响应。没有切换飞行模式、重启或调用模块维护。

操作前后 crash buffer 文件均为空；采集到的 radio logcat、telephony debug、telephony registry 中未见新的相关异常。未采集 main/system buffer，不据此描述全系统异常状态。没有明确日志证明同值 setter 触发了系统网络处理；这些观察不能单独证明系统执行了 no-op、完成了激活，或缺少某项配置。

当前无线仍为 LTE/IWLAN。下一项 NR 位关闭 5 秒再恢复的实验仅处于准备阶段，尚未获准、也未执行。未改动其他网络 reason 值，没有修改 APN 或 MTU，也没有重启或切换网络。此次实验原始证据在仓库外的 `../evidence/nr_same_value_20261031`，包括 `one-shot-intent.json`、`setter-result.json`、`summary.json` 和 before/after 状态采集。

## 手动重选网补充（2026-10-31）

dev2 的一次 USER 同值重提交后，用户自行执行 LTE→5G 切换。电话日志记录了去掉 NR 和恢复 NR 的实际偏好变化；同一窗口的允许网络类型请求返回成功，但最终仍为 LTE，IMS 保持 WWAN 注册。N1 模式查询出现 `INTERNAL_ERR`，厂商记录响应无效；尚未确认它与 SA 注册失败的因果关系。助手没有再次切换网络或重启。

该结果使“补一个自动激活动作即可恢复”的方案缺少依据。下一步先核对 N1 查询、厂商运营商配置选择和旧版日志；如需通过回退做对照，须明确恢复哪些旧载荷并另行安排重启。当前不追加未知键、APN/MTU 或卫星 Hook；dev2 继续作为未通过 5G SA 验收的候选保留。详细证据见 [dev2 实机验收记录](VALIDATION_DEV267_DEV2_20261031.md)。
