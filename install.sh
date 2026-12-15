#!/usr/bin/env bash
# 安装 / 卸载 桌面监控挂件的开机自启与应用菜单入口
#   ./install.sh            安装
#   ./install.sh --remove   卸载
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
AUTOSTART="$HOME/.config/autostart/desktop-monitor-widget.desktop"
APPENTRY="$HOME/.local/share/applications/desktop-monitor-widget.desktop"

if [[ "${1:-}" == "--remove" || "${1:-}" == "uninstall" ]]; then
    rm -f "$AUTOSTART" "$APPENTRY"
    echo "已移除开机自启与应用菜单入口。"
    exit 0
fi

chmod +x "$DIR/run.sh" "$DIR/monitor_widget.py"
mkdir -p "$(dirname "$AUTOSTART")" "$(dirname "$APPENTRY")"

write_entry() {
    local path="$1" extra="$2"
    cat > "$path" <<EOF
[Desktop Entry]
Type=Application
Name=桌面监控挂件
Comment=在桌面实时显示 CPU、内存、网络、磁盘与显卡状态
Exec=$DIR/run.sh
Icon=utilities-system-monitor
Terminal=false
Categories=Utility;System;
StartupWMClass=monitor_widget.py
$extra
EOF
}

write_entry "$AUTOSTART" "X-GNOME-Autostart-enabled=true
NoDisplay=true"
write_entry "$APPENTRY" ""

echo "已安装："
echo "  开机自启   $AUTOSTART"
echo "  应用菜单   $APPENTRY"

# 依赖提示（不阻塞安装）
if ! /usr/bin/python3 -c "import gi; gi.require_foreign('cairo')" >/dev/null 2>&1 \
   && ! ls "$DIR"/vendor/_gi_cairo*.so >/dev/null 2>&1; then
    echo
    echo "提示：当前系统缺少 PyGObject cairo 绑定，请先安装依赖："
    echo "  sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 fonts-noto-cjk"
fi

echo
echo "现在可以用 ./run.sh 启动挂件。"
