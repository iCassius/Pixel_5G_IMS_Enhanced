# 卫星任务与待机功耗审查（2026-10-28）

## 当前结论

手机本次仍运行 v2.6.5，四项挂载通过自检。v2.6.7-dev1 是本地构建的排查候选，尚未安装，也未发布。现有记录证实卫星资格任务曾密集执行，但尚未建立“本模块写入 → 卫星任务 → 射频发热 → 再次写入”的完整因果链。

用户事先禁用的 `com.android.settings/.network.telephony.satellite.quicksettings.SatelliteEligibilityJobService` 保持禁用。本次没有改变组件状态、切换网络、清空日志、调整 APN 或重启手机。

## 已读取的手机记录

- 首次快照为 10 月 28 日 15:08 CST，电池 49%、电池传感器 29.3°C。电池历史保留窗口约为 10 月 26 日 18:05 至 28 日 15:08，环形缓冲区已满，更早的事件可能已被丢弃。
- 按该组件名称逐条配对，保留窗口中有 **3394 次开始和 3394 次结束**。两种事件合计不能作为执行次数。“超过 8000 次”需要明确原始窗口和计数方法后再比较。
- 同一窗口全设备 `cellular_high_tx_power` 有 10113 次开启、10112 次关闭；2925 次卫星任务开始前，该标记已经开启。任务最后一次结束后仍出现 524 次开启。该标记没有提供每次射频活动所属的任务，尚不能将它们全部归给 Job 108。
- 任务最后一次起止为 28 日 12:37:22.825–12:37:22.859。15:08 与 15:28 的包状态均显示目标组件被禁用；任务调度快照中未发现该组件注册的任务。
- 26 日约 22:00 至 27 日 05:37，接入 AC 前电量从 61% 降到 27%；该夜同时存在多次亮屏。27–28 日窗口则包含多次充电和时间重置记录。两晚都需要划分连续未充电、息屏区间，才能与“26%／1700mAh”比较；当前不能将整窗首尾差作为纯待机耗电。
- 15:28 只读复查时，`rfpa_therm` 报告约 33.2–33.6°C、状态 1；系统记录的第一档热阈值为 31.7°C。这是传感器及热状态快照，不能据此分摊模块、网络和充电各自的功耗。

原始电池、电话、热管理、包状态和系统日志仅保存在工作区外的本地 evidence 目录；仓库不包含设备标识、原始日志或系统 APK。

## Settings 安装包的静态检查

检查本机 SettingsGoogle 17／versionCode 37 的 manifest 与 DEX：Job ID 资源值为 108，监听 URI 为 `content://service-state/{defaultDataSubId}/data_reg_state`，使用 descendants 标记。正常结束、陆地网络已注册和超时等分支会重新登记，登记 helper 同时检查功能、组件、订阅及提示次数等条件。`SatelliteTileStateReceiver` 也可从 CarrierConfig 等广播进入登记路径。

检查的 Job、Receiver 及直接提示 helper 中，提示记录写入 SharedPreferences，未发现向所监听的 service-state provider 执行 insert／update／delete。目标路径读取资格和状态、注册回调、显示通知；未见发送卫星 datagram 或启动卫星传输的调用。因此目前更应核对外部数据注册状态更新及广播的来源，而不能直接断言 Job 通过写 provider 自己触发自己，或每次资格查询都会启动射频发射。Binder 之后的厂商实现尚未展开。

REA 的 JADX provider 因未配置而未能运行；以上补充检查采用本机 aapt 与内存中的 APK／DEX 读取，没有安装额外工具。此处记录的是静态代码路径，实际每次触发 URI 仍需运行跟踪。

## 两小时重连与 IMS

初次电话记录中的六次 `LOST_CONNECTION` 均属于 `ctlte` 上网 APN，约 3.5–3.6 秒后恢复。后续间隔接近 2 小时 2 分，而非严格的 7200 秒；只有一次掉线前约 53.5 秒有卫星任务，其余五次前后十分钟未见该任务。15:28 复查又保留了一次 15:09 的 `ctlte` 重连。

15:18 的连接快照中，IMS 专用网络自 10 月 26 日建立后仍在使用，接口为 `rmnet2`、MTU 1500；上网接口为 `rmnet1`、MTU 1450。两个数值来自不同承载，不能直接以差值判断配置错误。专用网络仍在使用，也不能据此确认期间每次 SIP 注册均成功。

保留的短窗口 logcat 中没有 REGISTER、Expires、Session-Expires 或 UPDATE/re-INVITE 报文。REGISTER 注册有效期与会话刷新是不同机制，当前无法确认运营商下发的计时器，更无法由 `LOST_CONNECTION` 单独定位为 SIP 超时。本次保留既有 APN、MTU 和 P-CSCF 设置。

## 代码审查与修复

框架 helper 原本即向 `overrideConfig(subId, patch, false)` 传入六项受管参数，没有清空整张 CarrierConfig，也没有主动发送 `ACTION_CARRIER_CONFIG_CHANGED`。AOSP 的加载器在接受实际覆写后可继续更新订阅状态并发送通知，因此减少真实写入次数仍有必要。原先读回失败后会再次尝试，这是本次能够修复的明确风险。

v2.6.7-dev1 增加以下保护：

1. 构建包检查和实际 Binder 写入前均校验六项参数及其类型，拒绝所有其他键。卫星、NTN 和图标键均不进入补丁。
2. 写入前重新确认目标订阅、通话空闲和当前生效值；参数已经收敛时仅返回读回结果。
3. 实际写入前先落盘尝试记录。同一订阅至少间隔 300 秒，滚动 30 分钟内最多 3 次；全部订阅合计最多 6 次。失败、超时和 helper 重启均不能免除本次计数。新开机重新计时。
4. 保护文件损坏、锁冲突或时间异常时停止写入并显示原因；保留最近 64 条审计事件。普通成功复查间隔改为 120 秒。
5. 对包含 `satellite`／`ntn` 的当前配置计算指纹，比较一次写入前后的变化并显示异常。指纹用于观察并发配置变化，不会把这些键传给写接口，也无法自动归因变化由谁造成。

没有新增双卡广播接收器或常驻 Hook；仍由单个 supervisor 检查已激活且 SIM 已加载的国内白名单订阅，已移除的副卡不参与写入。

## 四项完整载荷的边界

框架的六项增量补丁与 vendor／product 的四项完整文件挂载是两条路径。既有完整载荷包含运营商及 APN 等广泛配置，不能将“框架只写六项”扩展成“整套模块只改变六项”。本候选四项载荷与 v2.6.6 逐字节相同，没有新增 APN、MTU 或 P-CSCF 修改。Pixel 10 全系列及 Pixel 9 实验性安装范围保持原定设定。

结构化扫描两份 PB 的键名，未找到 satellite／NTN 键；`cfg.db` 可读文本中的三处 satellite 属于运营商名称，但专有编码内容尚未逐项解码。PB 中存在 `ims.ipv4_sip_mtu_size_cellular_int`、`ims.ipv6_sip_mtu_size_cellular_int`、`qns.wfc_recovery_pcscf_retry_maximum_time_int` 等既有键。构建仅定点修复 `46011 / carrier_vt_available_bool`，没有修改这些键。当前仍缺少该手机对应系统的四份原厂文件，因而无法证明整文件挂载前后所有非受管配置完全一致。

若系统升级后原厂载荷发生变化，继续使用旧完整文件仍可能引入兼容问题。后续需要比较该系统原厂文件与当前生效内容，并进行完整挂载和仅框架补丁的受控对照；在取得原厂文件和对照结果前，不推断是哪一项厂商参数造成此次现象。

## 验证及后续步骤

主机回归的 261 项检查通过，覆盖类型白名单、限频、状态损坏、启动控制和安装包语义；其中包含取证解析测试组，组内 10 项用例覆盖真实包状态及电话通知格式。Windows 本次以 UTF-8 模式运行测试。手机隔离目录中，system UID 执行 50 项限频断言、8 项 Android Bundle 自检及 6 项补丁／审计边界断言，均通过。候选只读状态检查成功；没有调用真实 Binder 写入。临时测试目录已清理。

完整包及仅框架包均通过安装包语义检查，完整包的四项载荷与 v2.6.6 相同。当前 v2.6.5 模块目录已只读导出到本地备份，并确认归档可读取、含原版本属性与 manifest；尚未执行回滚演练。

只读取证命令：`python -B tools/collect_power_audit.py --battery-history`。工具记录每条采集命令返回码，不清空日志、不改变包状态、不触发维护写入。

下一步先审阅候选，再在通话空闲时安装并验证一次开机；继续保持用户当前的组件禁用状态，观察完整未充电息屏区间。实际写入次数、掉线所属 APN、卫星任务次数和电池下降应分别记录。若需要重新启用系统组件或比较模块开关，应单独明确操作范围并保存前后状态。完成对照前不发布“已修复卫星循环或夜间发热”的结论。

## 参考

- [AOSP CarrierConfigLoader](https://android.googlesource.com/platform/packages/services/Telephony/+/master/src/com/android/phone/CarrierConfigLoader.java)：增量合并及配置变化通知路径；上游实现用于解释机制，手机厂商实现需另行核验。
- [RFC 3261](https://www.rfc-editor.org/rfc/rfc3261.html)：SIP 注册与 Expires。
- [RFC 4028](https://www.rfc-editor.org/rfc/rfc4028.html)：Session-Expires 与会话刷新。
- [AOSP BatteryStats](https://android.googlesource.com/platform/prebuilts/fullsdk/sources/android-29/+/refs/heads/main/android/os/BatteryStats.java)：历史普通状态行的三位电量列。
