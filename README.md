# Pixel_5G_IMS_Enhanced

基于 Sun_Dream 的 PixelVo5G Enabler for Global v1.1 优化，维护者 [iCassius](https://github.com/iCassius)。

适配 Google Pixel 10 全系列，实验性支持 Pixel 9 系列；要求原厂品牌及受支持型号，Android API 31 或以上。

当前公开正式版为 [v2.6.6](https://github.com/iCassius/Pixel_5G_IMS_Enhanced/releases/tag/v2.6.6)。新候选为 **v2.6.7-dev2 / versionCode 41**，尚待验收和发布。该候选仅使用 CarrierConfig 六项增量，不再挂载四项 vendor/product 完整配置文件。当前设备证据仍显示 v2.6.7-dev1 完整包已安装；本轮没有安装新候选或重启，不能据此声称设备文件已经恢复为 ROM 原始内容，也没有新的通信业务验证。

## 功能范围

- 对国内移动、联通、电信、广电的已就绪活动订阅，按存在性和类型检查后维护 IMS、VoNR、SA／NSA 六项 CarrierConfig 参数；已符合目标值时只读复核。
- 写入前复核订阅身份和通话状态，采用非持久覆盖，读回确认，并限制重复写入。
- 开机维护先等待 SIM 就绪，最多每 10 秒检查一次、共 12 次；之后按 120 秒间隔复查。只检查活动订阅，不探测空槽、不新增广播接收器或 LSPosed 依赖。
- 健康卡片只显示框架六项配置结果，不显示四文件挂载通过。框架状态不能证明消费者已经解析配置，也不能代替 IMS 注册或 VoNR／VoWiFi 通话验证。
- 模块不启用或禁用系统卫星资格组件，不修改 APN、MTU、P-CSCF。

新候选的变更范围、10 月 28 日与 10 月 31 日取证窗口及证据边界见[增量修复说明](docs/INCREMENTAL_FIX_20261031.md)和[适用范围与运行说明](docs/COMPATIBILITY.md)。
