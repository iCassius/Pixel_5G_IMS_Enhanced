# 维护约定

- 当前项目独立维护；旧 EnablePixel5G_v2.0_mustang 和 PixelVcrbt 不随本项目修改。
- 后续维护、提交、变更记录署名 iCassius；保留原作者 Sun_Dream 和来源说明。
- 未核验的基带禁止 vendor 或 PB 挂载；框架兜底仅国内白名单订阅、已识别配置、正确类型的 AOSP 键。
- 不修改国际卡、紧急呼叫、CDMA、APN 或未知厂商键。未经实机验证，不声称跨型号兼容通过。
- private/ 为本地受限载荷，不提交厂商二进制、设备身份、凭据和原始调试日志。

## Release 说明

- 行文参考 [3.1.1](https://github.com/Xposed-Modules-Repo/io.github.icassius.pixelvcrbt/releases/tag/21-3.1.1)，使用简短条目，客观描述本版变更与适用范围；必要时补充一句升级操作。
- 使用自然、直接的中文，避免“不把……”这类否定式自我解释、口号和开发过程叙述。
- 只写与本版相关的信息，省略重复背景和无关实现细节。
- Release 正文只保留 changelog 和范围，不列测试项目、测试数量、CI、签名或摘要核验过程；相关证据放在独立验证文档。
