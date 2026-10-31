# 2026-10-31 增量修复说明

目标候选：**v2.6.7-dev2 / versionCode 41**。这份记录区分新候选源码范围与当前设备状态。新候选尚未安装或重启；设备当前仍是 v2.6.7-dev1 完整包。

## 当前设备与卫星组件证据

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

当前设备仍运行 dev1 完整包；在 dev2 安装并重启前，模块原有四项挂载状态不会因源码和文档改变而消失。新候选若通过打包并经设备验证，也只证明框架增量检查达到其定义范围，原厂配置内容和网络业务仍须分别取证。

## 候选验收结果

主会话已完成真实 Android SDK 构建，开发包与正式候选包均通过语义检查。完整离线回归的 298 项检查通过；其中取证解析测试组有 13 项用例，Java 规则分别通过 80 项兼容性、48 项健康状态、13 项完整性和 50 项写入保护断言。这些是主机与模拟环境的证据，不包含 dev2 在手机上的实际开机或通信验证。

已逐项确认新 ZIP 没有 `vendor_override/` 或 `product_override/` 内容，`full-files.tsv` 为空，`policy.json` 的 `full_files` 为 `{}`，SHA-256 与 sidecar 相同。正式候选包摘要为 `498b3e5bdfca7c202d594e6519126b9424a7d0df5bb49a43d58837ef565b0d33`。构建时使用 `--official-release` 只选择本地输出目录，没有发布 GitHub Release。

当前 dev1 运行目录已只读备份，归档可读，17 项现存静态文件的内容与清单一致；运行目录没有保留安装器脚本 `customize.sh`，该项也由运行时完整性检查明确排除。原 dev1 完整安装包仍可作为回退材料，尚未演练回滚。新候选安装前应确认通话空闲；从完整挂载包切换到框架模式需要重启，不能在运行中强制卸载厂商文件。依赖原完整载荷开放的 SA／VoNR 等能力可能变化，须在新开机后分别检查。

## 主源参考与适用限制

- [AOSP Settings Android 17 分支的 AndroidManifest.xml](https://android.googlesource.com/platform/packages/apps/Settings/%2B/refs/heads/android17-security-release/AndroidManifest.xml) 声明卫星资格 JobService 和 SatelliteTileStateReceiver，并将其置于功能标志下；这是公开上游代码，不替代设备上 SettingsGoogle 的实际 APK 检查。
- [AOSP JobSchedulerService](https://android.googlesource.com/platform/frameworks/base/%2B/7b7d575884cb9f94a8ee9cc3826016db006bc7e3/apex/jobscheduler/service/java/com/android/server/job/JobSchedulerService.java) 在服务组件查询失败时抛出与设备日志相同的“non-existent component”异常文本。它支持解释异常所指向的失败阶段，不能单独说明设备组件为何不可解析。
- [AOSP CarrierConfigLoader](https://android.googlesource.com/platform/packages/services/Telephony/%2B/master/src/com/android/phone/CarrierConfigLoader.java) 展示了上游 `overrideConfig(..., false)` 的运行时合并和订阅数据库更新流程。Pixel 厂商实现仍需以设备实测为准。

本说明只整理已有日志、包状态和源码边界；没有执行设备安装、重启、网络切换、组件操作或主动通话。
