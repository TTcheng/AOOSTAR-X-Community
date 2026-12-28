# 安全策略

## 支持范围

本工程是非官方的社区重建版，按「当前最新发布版本」维护安全修复。
旧版本请先升级再报问题。

| 版本 | 是否接受安全报告 |
|---|---|
| 最新 release | ✅ |
| 更早版本 | ❌（请先升级） |

## 上报漏洞

请**不要**用公开 issue 报安全问题。任选其一：

1. 用 GitHub 的 [Private vulnerability reporting](https://docs.github.com/zh/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
   （仓库 Security 标签页 → Report a vulnerability）；
2. 给维护者发邮件：<TTChengWang@Gmail.com>。

请尽量附上：版本号（`cat VERSION`）、部署方式（Linux 包 / systemd / 飞牛插件）、
复现步骤、影响范围，以及你判断的严重程度。我们会在 7 天内确认收到。

## 已知的安全边界（不是漏洞，请先看这里）

这些是**已知且已文档化**的设计限制，`:5124` 直连场景尤其要注意：

1. **后台口令明文存储与比对**（沿袭官方行为），`Monitor3.json` 中的口令字段未做哈希。
2. **后台自身没有 TLS 与 CSRF 防护**。飞牛插件走统一网关、由 NAS 登录态鉴权；
   **Linux 包默认监听 `0.0.0.0:5124`，没有任何鉴权之外的网络保护**——
   请勿直接暴露到公网，需要远程访问请套反向代理并加 TLS。
3. **进程以 root 运行**（读 `/dev/ttyACM0` 与 `smartctl` 需要）。
   这会放大上面两条的影响范围。
4. 首帧与整屏变化时逐块下发 15 360 次 write，未做批量合并；这属于性能问题，不是安全问题。

如果你认为以上任一条**可以被进一步利用**（例如越权、命令注入、路径穿越），
那它就不再是「已知限制」而是漏洞，请按上面的渠道报给我们。
