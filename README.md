# Pixel_5G_IMS_Enhanced

基于 Sun_Dream 的 PixelVo5G Enabler for Global v1.1 优化，维护者 [iCassius](https://github.com/iCassius)。

适配 Google Pixel 10 全系列，实验性支持 Pixel 9 系列；要求原厂品牌及受支持型号，Android API 31 或以上。

当前公开正式版为 [v2.6.6](https://github.com/iCassius/Pixel_5G_IMS_Enhanced/releases/tag/v2.6.6)。候选 **v2.6.7-dev2 / versionCode 41** 仍未发布，已获授权安装并完成一次重启。

2026-10-31 对照测试：dev2 手动重选后仍为 LTE；获准回退 dev1 并重启一次后，用户未切换网络，手机自动进入 NR_SA，IMS 通过 WWAN 注册。四项挂载、17 个运行文件和六项框架参数已核验。dev1 同样出现 N1 查询错误，因此该错误不足以单独解释 dev2 的 LTE 状态。当前暂留 dev1，继续缩小旧载荷中接入 5G 所需的配置；未发布新版本。

本次 radio 快照显示 LTE，未观察到 `NR_SA`，因此 5G SA 未通过本次验收。一次获准的 USER 同值重提交未恢复 5G；随后用户手动 LTE→5G 切换，电话日志确认 USER 偏好先去掉 NR 再恢复 NR，最终仍为 LTE，IMS 通过 WWAN 注册。同一窗口的允许网络类型请求返回成功，但 N1 模式查询返回 `INTERNAL_ERR`，原因仍待核查。现有证据尚不能把 LTE 状态归因于完整载荷变化。候选暂缓发布，继续定位厂商配置选择与基带注册过程。

新开机记录显示框架模式健康、1 张卡的六项 CarrierConfig 读回通过；本次开机跳过四文件挂载，PID 1 的 mountinfo 没有四个目标路径的精确 bind 挂载，四个目标文件摘要均不同于 dev1 载荷。Settings 首页在解锁后通过可见性检查。

四个配置文件的主机结构对照已完成，摘要见增量说明；当前 IMS 已连接，但运行时 APN 数据库是否采用这些条目尚未确认。主动通话、夜间功耗和 7200 秒 SIP 根因仍待验证。实机记录见 [dev2 实机验收记录](docs/VALIDATION_DEV267_DEV2_20261031.md)。

## 功能范围

- 对国内移动、联通、电信、广电的已就绪活动订阅，按存在性和类型检查后维护 IMS、VoNR、SA／NSA 六项 CarrierConfig 参数；已符合目标值时只读复核。
- 写入前复核订阅身份和通话状态，采用非持久覆盖，读回确认，并限制重复写入。
- 开机维护先等待 SIM 就绪，最多每 10 秒检查一次、共 12 次；之后按 120 秒间隔复查。只检查活动订阅，不探测空槽、不新增广播接收器或 LSPosed 依赖。
- 健康卡片只显示框架六项配置结果，不显示四文件挂载通过。框架状态不能证明消费者已经解析配置，也不能代替 IMS 注册或 VoNR／VoWiFi 通话验证。
- 模块不启用或禁用系统卫星资格组件，不修改 APN、MTU、P-CSCF。

新候选的变更范围、10 月 28 日与 10 月 31 日取证窗口及证据边界见[增量修复说明](docs/INCREMENTAL_FIX_20261031.md)和[适用范围与运行说明](docs/COMPATIBILITY.md)。
