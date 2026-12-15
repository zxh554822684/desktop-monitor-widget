#!/usr/bin/env bash
# 启动桌面监控挂件
DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
exec /usr/bin/python3 "$DIR/monitor_widget.py" "$@"
