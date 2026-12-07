# 深圳大学宿舍校园网自动认证工具

第一次在自己电脑上输入校园网账号和密码，之后在登录 Windows 后自动检查校园门户，必要时自动认证。提供无需安装 Python 的 Windows EXE，也保留 Python 源码安装方式。

这里的“自动联网”指代替手动打开 Dr.COM 网页并提交自己的有效凭据。仍需学校账号和认证，不提供免账号上网，也不保证每个校区、宿舍或网络运营商都适用。

## 适用环境

- Windows 10/11。发行版 EXE 适用于 x64 系统；使用源码时需要 Python 3.10+（含 `pythonw.exe`）。
- 宿舍墙口通过网线连接电脑的物理以太网卡。
- 门户使用本项目中的深大 Dr.COM 接口，校园 IPv4 位于 `172.16.0.0/12`。
- 当前用户具有自己的有效校园网账号，且手动网页登录正常。

不要求特定笔记本型号或 Realtek 网卡。配置时只列出物理以太网卡；有多块时选择插着宿舍网线的那块。Meta、VMware 等虚拟网卡不会作为候选。无线连接、其他学校、不同门户未验证。

## 推荐：下载 EXE，无需安装 Python

1. 打开 [Releases 下载页](https://github.com/ZQ-UMR/szu-campus-auto-login/releases/latest)，在 **Assets** 中下载 `SZUCampusAutoLogin-版本号-windows-x64.exe`。不要把页面自动生成的 Source code ZIP 当作 EXE 安装包。
2. 连好宿舍网线，双击 EXE 打开中文设置窗口，输入自己的校园网账号密码，选择接着宿舍网线的物理有线网卡，点击 **保存并启用**。
3. 等待约 20 秒，点击 **查看状态**，确认后台进程存在、门户已认证。关闭设置窗口后，后台继续运行。

账号密码不会预填，也不需要发送到聊天。程序复制到 `%LOCALAPPDATA%\SZUCampusAutoLogin\SZUCampusAutoLogin.exe`，建立当前用户登录后的自启动；无需管理员权限。再次双击下载的 EXE 可查询状态、重新配置或卸载。

Release 同时提供附教程的 ZIP 和 `SHA256SUMS.txt`。可在 PowerShell 中运行 `Get-FileHash .\下载的文件.exe -Algorithm SHA256`，与校验文件比较。此社区发行版未进行商业代码签名，Windows 可能提示发布者未知；请核对来源与哈希，自行决定是否运行，不要关闭防火墙、杀毒软件等系统保护。

从安装目录打开设置窗口时，卸载会移除凭据、自启动和日志；正在运行的 EXE 可能被 Windows 锁定而保留，关闭窗口后可手动删除。

## 备选：源码三步安装

1. 安装 [Windows 版 Python](https://www.python.org/downloads/windows/)，启用 Python Launcher 或勾选 **Add Python to PATH**。已有 Python 3.10+ 可跳过。安装完成后重新打开命令窗口。
2. 从本仓库的 **Code → Download ZIP** 下载并完整解压，例如解压到桌面；不要在 ZIP 内直接运行。连好校园网线，双击 `setup.cmd`，在本机输入自己的账号和密码。密码输入时不显示字符，输入后按回车。有多块物理有线网卡时，按提示选择编号。
3. 双击 `status.cmd`。`Background worker running: True` 表示后台进程存在，`Campus portal authenticated: True` 表示门户确认当前有线连接已认证。

不需要管理员权限。首次配置会复制程序到 `%LOCALAPPDATA%\SZUCampusAutoLogin`，保存加密凭据，建立当前用户自启动快捷方式，并启动后台程序。完成后可移动下载的项目目录，但不要移动安装目录或卸载正在使用的 Python。

需要让 AI 助手协助部署时，可复制 [部署提示词模板](DEPLOYMENT_PROMPT.md)。账号密码仍在本机输入，不发到聊天。

**需要先登录 Windows 才会自启动。** 锁屏不等于注销。恢复休眠后，保留会话中的进程会继续检查；本项目不提供 Windows 登录前运行的服务。

## 日常使用

| 操作 | 方法 |
| --- | --- |
| 查看认证状态和脱敏日志 | 双击 `status.cmd` |
| 修改密码、换网卡、解除三次拒绝后的暂停 | 双击 `setup.cmd` 重新配置 |
| 升级 | 下载新版本，双击 `setup.cmd` 重新配置，会替换本工具的旧安装 |
| 卸载 | 双击 `uninstall.cmd`，按 Y 确认 |

使用 EXE 时，上述操作直接在设置窗口完成；升级时关闭旧设置窗口，再运行新 EXE 并重新配置。后台程序会自动停止并替换，已有 Python 版与 EXE 版共用本工具的安装目录和互斥锁，不并行提交认证。

卸载会停止本工具进程并删除本工具的自启动、凭据和日志，不注销当前校园网会话。同一 Windows 用户仅运行一个实例。不支持同一用户同时用两个账号维护两条校园网连接。

## 工作原理

1. 根据配置保存的物理网卡 GUID 查询当前校园 IPv4，不保存固定 IP，也不使用默认网卡或默认路由推断地址。旧版本未保存网卡选择时，兼容原 Realtek 网卡匹配方式。
2. 正常循环约每 15 秒查询 `http://172.30.255.42/drcom/chkstatus`，使用 JSONP 回调 `dr1003`；支持 gzip、UTF-8、GBK/GB18030，并核对门户返回的 IPv4（如有）。网卡地址最长约每 60 秒刷新。
3. 门户确认未认证后，才请求 `http://172.30.255.42:801/eportal/portal/login`，等待约 8 秒，再查询门户验证。
4. 已认证时不重复提交密码；状态查询失败时不会盲目登录。请求超时和失败退避上限为 15 分钟，持续三次明确拒绝后写入暂停标记并退出。重新配置解除暂停。

状态页的百度/Bing HTTPS 检查仅辅助诊断；访问公网成功与否不会决定是否认证，也不保证任意应用可连接。

## 凭据和代理

- 密码通过隐藏输入读取，不接受命令行密码参数。凭据整体以当前 Windows 用户的 DPAPI 加密保存；文件名虽然是 `credentials.json`，内容是密文十六进制。
- 安装目录权限限制为当前用户和 SYSTEM。DPAPI 不能防御同一用户权限下的恶意程序，也不适合直接迁移到另一台电脑或用户。
- 日志只记录固定事件、异常类型和重试次数，不记录账号、密码、认证 URL 或门户响应原文。轮换为每份 256 KiB，最多三份。
- 认证请求禁用环境和系统网页代理并禁止 HTTP 重定向。**这不保证绕过 Clash TUN、VPN 或系统路由**；本工具不会修改它们。门户访问失败时需排查它们对校园地址的路由。
- **学校接口使用 HTTP，凭据在传输时没有 TLS 保护。** 本机加密不能改变这一限制。
- 本工具不会关闭 Windows 密码、PIN、防火墙或杀毒软件，不修改电源、休眠或网卡参数。

不要把 `credentials.json`、安装目录、日志、实际账号、密码或抓包上传到 GitHub，包括加密凭据也不要上传。

## 排障

| 提示或现象 | 处理 |
| --- | --- |
| Python 3.10+ was not found | 安装 Python 并启用 Launcher/PATH；终端运行 `py -3 --version` 检查 |
| No physical Ethernet adapter / 配置失败 | 检查网线和驱动，确认设备是物理以太网卡；运行 `Get-NetAdapter -Physical` 查看 |
| No wired campus IPv4 / 等待校园 IPv4 | 确认网卡已连接且已获得校园 IPv4；不要把虚拟网卡地址填入程序 |
| Campus portal status unavailable | 可能是门户、接口变更或 TUN 路由问题；先检查网页登录和校园地址路由 |
| Authentication paused: True | 在本机确认自己的账号、密码和学校账号状态，再运行 `setup.cmd` |
| Cannot decrypt credentials | 在目标 Windows 用户下重新配置，不要复制别人的密文 |
| Worker running: False | 查看最近日志；检查暂停标记、凭据、Python 是否仍安装，以及用户是否已登录 |
| 门户认证 True，但某应用无法联网 | 认证状态与应用服务器、DNS、代理连通性是不同问题 |

报告问题时只附 Windows/Python 版本、网卡型号和经过人工检查的脱敏现象；不要直接附安装目录或网络响应。

## 验证范围

2026-12-07 检查过此前部署的 Realtek/Windows 11 版本：后台进程、自启动、DPAPI 凭据及门户已认证状态正常，历史日志包含“未认证 → 恢复并经门户验证成功”。

开源版保留上述逻辑，并增加物理有线网卡选择、通用 Python 启动和异常退避等待。EXE 版增加中文设置界面、独立后台进程和 EXE 自启动。自动测试使用虚拟凭据和模拟响应；安装测试使用临时目录和模拟系统命令。EXE 检查覆盖窗口初始化、密码掩码、DPAPI、临时目录内的真实安装与快捷方式创建，以及子进程在父进程退出后继续运行。检查过程不读取真实凭据、不访问门户、不改变真实自启动。**尚未在第二台电脑上执行完整安装与真实断线重连测试**。接口可能随学校系统调整，不能保证每次重启或恢复都重新认证。

开发者执行：

```powershell
py -3 -m unittest discover -s tests -v
```

测试不会发送真实认证请求，不会修改本机安装和自启动。首次验收先检查 `status.cmd`；如需主动注销、断网或重启测试，应由使用者在电脑旁自行安排并保留手动网页登录途径。

## 从源码构建 EXE

Windows 开发环境中执行（只需开发者安装 Python）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe tools/build_exe.py
.\.venv\Scripts\python.exe tools/smoke_exe.py dist/SZUCampusAutoLogin.exe
```

程序内的隐藏 `run` 参数用于自启动；不带参数双击时进入设置窗口。窗口不会读取或显示保存的账号密码。PyInstaller 独立子进程通过 `PYINSTALLER_RESET_ENVIRONMENT=1` 保留自身资源，避免关闭设置窗口后后台依赖被清理，见 [PyInstaller 官方说明](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html#using-sys-executable-to-spawn-subprocesses-that-outlive-the-application-process-implementing-application-restart)。

仓库更新 `VERSION` 或发行工作流后，GitHub Actions 在 Windows x64 上运行测试、构建及 EXE 检查，然后创建对应版本的公开 Release 并上传附件。后续版本须同步更新 `RELEASE_NOTES.md`，已发布版本号不可重复使用，也不会自动覆盖。构建失败时不会发布该版本。二进制不纳入 Git 源码历史。

EXE 内置 Python、Tcl/Tk 和 PyInstaller 引导程序的许可声明，可在设置窗口点击“开源许可”查看。Release 同时附带 `THIRD_PARTY_LICENSES.txt`。运行时组件适用各自许可证，本仓库自身实现的 MIT 许可不替代这些声明。

## 来源与开源

认证接口参考 [MattDong123/tools4szu 的 keep_dom.py](https://github.com/MattDong123/tools4szu/blob/main/keepdrcom/keep_dom.py)。本项目沿用此前以 Python 标准库重新实现的本机版本，补充凭据保护、物理网卡识别、门户状态判断与后台管理，不打包上游源文件。上游来源和本项目的实现范围见 [NOTICE.md](NOTICE.md)。

本仓库自身代码采用 [MIT License](LICENSE)。请仅使用自己的有效账号，并遵守学校网络使用规则。本项目为社区工具，与深圳大学官方无隶属关系。
