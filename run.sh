#!/usr/bin/env bash
# 启动桌面监控挂件
DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
# GTK3 在原生 Wayland 下无法自主定位/置顶窗口，强制走 X11（Wayland 会话即 XWayland）
export GDK_BACKEND=x11
exec /usr/bin/python3 "$DIR/monitor_widget.py" "$@"
