AOOSTAR-X-Community 副屏控制程序 —— Linux 通用包
===============================================

本包是 AOOSTAR-X-Community —— AOOSTAR-X 副屏控制程序的「社区工程化重建版」，
由官方 1.3.6 安装包逆向还原后重新组织、重新打包而来，协议与画面格式与官方版一致。

与官方版的区别（便于与官方插件并存）：
  * 后台端口默认 5124（官方版是 5123）；想用 5123 请设 AOOSTAR_WEB_PORT=5123
  * 配置目录 ~/.config/AOOSTAR-X-Community/（官方版是 ~/.config/AOOSTAR-X/）
  * systemd 服务名 aoostar-x-community.service（官方版是 aoostar-x.service）
  * 配置文件目录 /etc/aoostar-x-community（官方版是 /etc/aoostar-x）


一、运行依赖
------------
* Python 3.9 或更高（发行版自带的 python3 即可）
* Pillow（渲染画面必需）
* psutil（可选：没有时自动改用 /proc 读取 CPU/内存/网卡数据）
* pyserial（可选：没有时自动改用内置 termios 串口实现）
* Flask（可选：没有时自动改用内置的零依赖 Web 运行时）

即：**没有 Flask 也能跑**，后台界面由内置的 miniweb 运行时提供；
装上 Flask 后会自动优先使用 Flask（与官方版行为一致）。

有外网时可以一键装齐依赖：

    chmod +x install_deps.sh && ./install_deps.sh
    AOOSTAR_PYTHON=$PWD/.venv/bin/python ./AOOSTAR-X-Community


二、直接运行
------------
    chmod +x ./AOOSTAR-X-Community
    ./AOOSTAR-X-Community

后台管理地址：http://<本机IP>:5124
默认账号密码：admin / 123456（登录后请立即修改）

也可以指定配置目录：

    CONFIG_PATH=/etc/aoostar-x-community ./AOOSTAR-X-Community


三、装成系统服务（systemd，需要 root）
--------------------------------------
    chmod +x ./create_service.sh
    sudo ./create_service.sh          # 安装并启动
    systemctl status aoostar-x-community   # 查看状态
    journalctl -u aoostar-x-community -f   # 看日志

卸载：

    sudo ./remove_service.sh          # 保留配置
    sudo ./remove_service.sh --purge  # 连配置一起删


四、副屏设备
------------
副屏是 USB CDC-ACM 串口设备（VID 0x0416 / PID 0x90A1），需要 root 权限才能
访问 /dev/ttyACM* 设备节点。程序会按 VID/PID 自动查找并连接。


五、配置
--------
配置文件是 Monitor3.json：

* CONFIG_PATH 环境变量指向的目录（默认 ~/.config/AOOSTAR-X-Community/）
* 首次启动自动用 resources/Monitor3_linux.json 初始化
* 运行日志写在 <配置目录>/aoostar-x-community-logs/app.log
* setup.diskUpdate 决定硬盘温度轮询间隔（默认 300 秒），避免频繁唤醒硬盘
* setup.switchTime 决定面板轮换间隔（默认 30 秒）
* setup.ha_url / setup.ha_token 可接入 Home Assistant


六、目录说明
------------
    AOOSTAR-X-Community  启动脚本
    app/                 程序源码（main.py + aoostar/ 包）
    resources/           网页模板 / 主题底图 / 字体 / 默认配置
    vendor/              可选的离线第三方依赖
    create_service.sh    安装 systemd 服务
    remove_service.sh    卸载 systemd 服务
    requirements.txt     依赖清单
