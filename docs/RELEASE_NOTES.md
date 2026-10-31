# Pixel_5G_IMS_Enhanced v2.6.7-dev2 / versionCode 41

- 候选包调整为 framework-only，只维护六项 IMS、VoNR、SA／NSA CarrierConfig 增量。
- 停止携带和挂载 vendor/product 四项完整配置文件；健康卡片只显示框架六项配置结果。
- 开机维护等待 SIM 就绪，最多每 10 秒检查一次、共 12 次；之后转为 120 秒间隔复查。
- 保留写入前订阅与通话状态复核、非持久覆写、限频及读回确认。

适配 Pixel 10 全系列，实验性支持 Pixel 9 系列。本候选不启用或禁用卫星资格组件，不修改 APN、MTU 或 P-CSCF；实际通信表现仍须在对应设备与网络验证。安装或更新后重启一次。
