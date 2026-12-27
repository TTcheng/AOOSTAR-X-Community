#!/bin/sh
# AOOSTAR-X-Community 副屏服务 —— 卸载 systemd 服务（需要 root）
#
#   sudo ./remove_service.sh
#
# 默认保留 /etc/aoostar-x-community 里的配置；加 --purge 可一并删除。
set -e

SERVICE_NAME="aoostar-x-community"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
CONFIG_DIR="/etc/aoostar-x-community"

if [ "$(id -u)" != "0" ]; then
    echo "请用 root 运行: sudo ./remove_service.sh" >&2
    exit 1
fi

systemctl stop "${SERVICE_NAME}.service" 2>/dev/null || true
systemctl disable "${SERVICE_NAME}.service" 2>/dev/null || true
rm -f "$SERVICE_FILE"
systemctl daemon-reload
systemctl reset-failed 2>/dev/null || true

if [ "$1" = "--purge" ]; then
    rm -rf "$CONFIG_DIR"
    echo "已删除配置目录 $CONFIG_DIR"
else
    echo "已保留配置目录 $CONFIG_DIR（如需删除请加 --purge）"
fi

echo "已卸载 ${SERVICE_NAME}.service"
