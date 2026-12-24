# Pixel_5G_IMS_Enhanced

面向 Google Pixel 的 5G / VoNR / IMS 配置增强模块，基于 Sun_Dream 的 `PixelVo5G Enabler for Global v1.1` 优化，维护者 [iCassius](https://github.com/iCassius)。

当前正式版：[v2.6.7](https://github.com/iCassius/Pixel_5G_IMS_Enhanced/releases/tag/v2.6.7)。

## 下载包（v2.6.7）

[v2.6.7 Release](https://github.com/iCassius/Pixel_5G_IMS_Enhanced/releases/tag/v2.6.7) 提供两个下载包：

- **通用框架包**：`Pixel_5G_IMS_Enhanced-v2.6.7.zip`（仅含 6 项 AOSP CarrierConfig 参数）
- **`mustang` 完整包**：`Pixel_5G_IMS_Enhanced-v2.6.7-mustang-vendor.zip`（额外包含经 `early-modem.sh` 校验的 `cfg.db` 与 `open_carrier_info.dat` 早期挂载，非对应基带会自动跳过挂载仅保留框架层）

## 适用范围

- **机型**：Google Pixel 10 系列（实验性支持 Pixel 9 系列）
- **系统**：Android 12+（API 31+）
- **运营商**：中国大陆四大运营商（中国移动 / 中国联通 / 中国电信 / 中国广电）

## 作用原理

### 框架层（两个包均包含）

开机后等待活动 SIM 就绪，仅对白名单国内运营商按存在性与类型校验后，维护以下 6 项 AOSP CarrierConfig 参数：

| 参数 | 作用 |
| :--- | :--- |
| `carrier_volte_available_bool` | 启用 VoLTE 能力 |
| `vonr_enabled_bool` | 启用 VoNR 开关 |
| `vonr_on_by_default_bool` | 默认开启 VoNR |
| `vonr_setting_visibility_bool` | 在系统设置中显示 VoNR 选项 |
| `carrier_wfc_ims_available_bool` | 启用 VoWiFi / IMS 可用性 |
| `carrier_nr_availabilities_int_array` | 设为 `[1, 2]`（NSA / SA） |

写入采用非持久覆盖并读回确认，稳态后按 `120s → 300s → 900s → 1800s` 阶梯退避进行低功耗复核。

### 早期挂载层（仅 `mustang` 完整包）

在 `post-fs-data` 阶段先经 `early-modem.sh` 核验当前槽位基带与镜像摘要，再通过 `/dev` 镜像与 SELinux 上下文挂载已核验的 `vendor` 配置文件（`cfg.db`、`open_carrier_info.dat`）。非对应基带会自动跳过挂载，仅保留框架层。

## 安装与使用

通过 KernelSU 或 Magisk 刷入对应 zip 包（均附带 `.sha256` 校验文件），重启一次即可生效。

## 与 PixelVcrbt 的分工

本模块负责 5G / VoNR / IMS 基础参数，视频彩铃渲染由独立 LSPosed 模块 `PixelVcrbt` 负责。
