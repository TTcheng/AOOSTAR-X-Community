#!/bin/sh
# AOOSTAR-X-Community 副屏服务 —— 安装 systemd 服务（需要 root）
#
#   sudo ./create_service.sh
#
# 说明：
#   * 服务名 aoostar-x-community.service（与官方版 aoostar-x.service 区分）
#   * 配置目录 /etc/aoostar-x-community（Monitor3.json 会自动生成）
#   * 卸载用 ./remove_service.sh
set -e

HERE=$(cd "$(dirname "$0")" && pwd)
SERVICE_NAME="aoostar-x-community"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
CONFIG_DIR="/etc/aoostar-x-community"

if [ "$(id -u)" != "0" ]; then
    echo "请用 root 运行: sudo ./create_service.sh" >&2
    exit 1
fi

if [ ! -x "$HERE/AOOSTAR-X-Community" ]; then
    chmod +x "$HERE/AOOSTAR-X-Community"
fi

mkdir -p "$CONFIG_DIR"

cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=AOOSTAR-X-Community secondary display controller
After=network.target

[Service]
Type=simple
WorkingDirectory=$HERE
Environment=CONFIG_PATH=$CONFIG_DIR
ExecStart=$HERE/AOOSTAR-X-Community
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}.service"
systemctl restart "${SERVICE_NAME}.service"

echo "已安装并启动 ${SERVICE_NAME}.service"
echo "查看状态: systemctl status ${SERVICE_NAME}"
echo "查看日志: journalctl -u ${SERVICE_NAME} -f"
