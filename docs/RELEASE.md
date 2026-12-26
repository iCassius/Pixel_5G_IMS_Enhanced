# 正式发布与在线更新

维护者 iCassius，原作者 Sun_Dream。版本号和 versionCode 以 `module/module.prop` 为准。

## 公开 CI

推送 main、推送 v 开头的标签、提交 PR 或手动运行 Actions 时，工作流验证更新规则和设备准入条件，构建框架开发包并运行回归测试。只有维护者在本地处理厂商载荷。源码、工作流产物和日志均不包含受限文件。

在仓库根目录使用 JDK 21、Android SDK 36.1、Build Tools 35.0.0 和 Bash 复现检查。Windows 下使用 Python UTF-8 模式。

```sh
python -X utf8 tests/test_publish_update.py
python -X utf8 tests/compatibility_test.py
python -X utf8 build.py
python -X utf8 tests/run.py
```

## 正式包

1. 同步版本号、发布说明和适用范围。检查 main 及发布标签对应的 Actions 结果。
2. 标准框架发布包使用 `python build.py --official-release` 构建。执行 `python tools/verify_package.py dist/release/<版本>/Pixel_5G_IMS_Enhanced-<版本>.zip --official` 核验。
3. `python build.py --with-vendor-payload` 使用本地登记的两项载荷，输出到 `dist/candidates/vendor-only-mustang/<版本>/`。该命令仅生成候选包。保留 ZIP 及同名 .sha256 文件。候选包需要独立核验与实机验收。
4. 发布经过审核的 ZIP 和中文 Release 正文。下载附件，复核内部清单、版本、载荷范围和 SHA256。

## 同步 KernelSU 更新源

v2.6.7（43）已公开的附件为 `Pixel_5G_IMS_Enhanced-v2.6.7-mustang-vendor.zip`。该附件沿用候选包内部标记，脚本仅对已登记的这一版及精确摘要允许同步。保留原始本地候选包及摘要，重新构建产生的不同字节会被拒绝。

```sh
python tools/publish_update.py --repo iCassius/Pixel_5G_IMS_Enhanced --tag v2.6.7 --dry-run
python tools/publish_update.py --repo iCassius/Pixel_5G_IMS_Enhanced --tag v2.6.7
```

同步工具从已发布的 Release 读取正文和附件摘要，核对本地包后更新 `updates` 分支的 `release-notes.md` 和 `update-framework.json`。再次执行预检应显示 `no content changes`。核对公开 JSON 的版本、下载链接与 Release 一致。后续标准版本使用对应标签执行相同步骤。
