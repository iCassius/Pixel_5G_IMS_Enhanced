# 适用范围与运行条件

v2.6.7（versionCode 43）发布完整模块包。GitHub Actions 构建的框架开发包只用于验证。

## 设备范围

要求制造商 Google、品牌 google、型号为 Pixel 9、9 Pro、9 Pro XL、9 Pro Fold、9a，或 Pixel 10、10 Pro、10 Pro XL、10 Pro Fold、10a；Android API 最低 31。Pixel 10 全系列属于适配范围，Pixel 9 系列属于实验性支持。型号准入不等于逐型号实机验证。

## 挂载条件

完整包仅在 mustang 的早期启动窗口内检查两项 vendor 文件。运行时基带必须精确匹配登记值。基带为空时，必须通过活动 modem 分区核验。任一目标摘要不在登记范围内时，两项均跳过。

两项目标为 `/vendor/firmware/carrierconfig/cfg.db` 和 `/vendor/etc/open_carrier_info.dat`。当前版本不挂载 product 分区的 PB 文件。框架开发包不含 vendor 载荷或早期基带探测脚本。

## CarrierConfig 参数

框架层只允许下列六项既有、类型正确的参数。

- `carrier_volte_available_bool`
- `carrier_wfc_ims_available_bool`
- `vonr_enabled_bool`
- `vonr_on_by_default_bool`
- `vonr_setting_visibility_bool`
- `carrier_nr_availabilities_int_array`

只处理国内白名单 MCC/MNC：移动 46000／46002／46004／46007／46008，联通 46001／46006／46009，电信 46003／46005／46011，广电 46015。仅从系统返回的活动订阅读取配置；槽位 SIM 必须为 `LOADED`，CarrierConfig 必须已识别。写入前复核订阅号、槽位、真实 CarrierId、MCC/MNC、SIM 状态及通话空闲，再读回配置。国际卡、未知 PLMN、空槽和未就绪 SIM 不进入写入。

Boolean 键只有在系统当前值存在且类型为 Boolean 时才参与增量。NR 数组只有在当前值存在、类型为 `int[]` 且所有枚举均为 1 或 2 时才参与增量；未知枚举保留。目标值已收敛时不调用覆写接口。真实写入采用 `persistent=false`，并执行限频及读回。

维护由 supervisor 轮询活动订阅，不新增双卡广播监听器、空槽 RIL 探测、LSPosed Hook 或手动 CarrierConfig 广播。模块启动 SIM 等待为每 10 秒检查一次、最多 12 次；未就绪时转为每 120 秒复查。就绪且连续成功时，复查间隔依次为 120、300、900、1800 秒。调用框架覆写后，上游 Android CarrierConfigLoader 会合并覆写并更新订阅数据库，后续系统通知由系统路径处理；模块不自行发送该广播。

## Satellite 组件边界

模块不对 `SatelliteEligibilityJobService` 执行 `pm enable` 或 `pm disable`。2026-10-31 取证在 Settings 包状态中看到 User 0 的 `enabledComponents` 含该服务，显式组件查询可解析，JobScheduler 快照也列出 Job 108；捕获的崩溃缓冲仍保留此前 12 条“non-existent component”异常。此次检查没有启动 Settings，也没有修改组件状态，因此不能仅凭当前状态断定 Settings 页面或后续作业已通过验证。

只有设备证据同时确认该服务被禁用、Settings 因其无法解析而发生对应异常，并且先保存原组件状态后，才考虑单组件恢复。恢复操作不属于模块自动策略。

## APN、MTU、P-CSCF 与注册计时器

模块不修改 APN、MTU 或 P-CSCF。10 月 31 日网络快照中，通用数据承载 `rmnet1` 的 MTU 为 1450，IMS 承载 `rmnet2` 的 MTU 为 1500；它们属于不同承载，数值不同本身不能证明错误。取证日志记录到 P-CSCF，但具体值已脱敏；没有 REGISTER 的 Expires 响应值可供核验。SIP REGISTER 的注册有效期由 REGISTER/Registrar 交换决定，`Session-Expires` 属于独立的会话刷新机制。CarrierConfig、不同承载 MTU 或 `LOST_CONNECTION` 标签本身都不足以推导应改的值。详见[增量修复说明](INCREMENTAL_FIX_20261031.md)。

## 状态与验证边界

框架模式健康卡片只报告框架六项参数的读回结果。健康状态需关联当前开机的 boot-mount 记录及模块清单；缺少、过期或中断的记录不能产生健康状态。文件挂载检查为 `not_required`，文件计数与消费者视图留空，不显示“文件 4/4”。`consumerLoad` 仍表示未证明消费者解析或应用配置，`businessValidation` 仍表示未测试实际业务。
