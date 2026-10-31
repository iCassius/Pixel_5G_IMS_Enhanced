#!/system/bin/sh
SKIPMOUNT=true
. "$MODPATH/compatibility.sh"
pixel_framework_eligible || abort '安装失败：仅适配 Google Pixel 10 全系列，实验性支持 Pixel 9 系列；要求 Android API 31 或以上。'
ui_print '- Maintainer: iCassius; original module: Sun_Dream'
ui_print '- Framework policy changes only six managed IMS/VoNR/NR CarrierConfig keys'
ui_print '- 仅更新六项 IMS/VoNR/NR 框架参数，不附带或恢复原厂运营商文件'
ui_print '- 适配 Pixel 10 全系列；实验性支持 Pixel 9 系列（含 a、Fold）'
ui_print '- 无线能力取决于系统、基带与运营商网络'
set_perm_recursive "$MODPATH" 0 0 0755 0644
for script in post-fs-data.sh service.sh control.sh compatibility.sh health.sh diagnose.sh action.sh; do
    set_perm "$MODPATH/$script" 0 0 0755
done
