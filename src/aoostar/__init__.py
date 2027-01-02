"""AOOSTAR-X-Community 副屏控制程序 —— 逆向还原后的可维护实现。

模块划分
    protocol  副屏串口协议（字节级精确）
    config    Monitor3.json 配置读写、资源路径解析
    sensors   系统指标采集
    render    960×376 面板合成
    web       后台管理 Web 服务（默认端口 5124）
    app       主循环（连接 → 采集 → 渲染 → 推帧）
    i18n      三语文案表
    miniweb   内置 Web 运行时（标准库实现）
    serialio  内置串口实现（termios2 BOTHER）

依赖策略
    仅 Pillow（画面渲染）为必需依赖；Web / 采集 / 串口均由标准库实现。
"""

__version__ = "0.3.4"
__protocol_version__ = "1.3.6-compatible"
