# DSH Web 配置启动器 / DSH Web Launcher

> 中文 | [English](#english)
>
> **作者 / Author：BiCang** · **v4.7.0** · [下载便携版（内置 Python）/ Download portable build (Python included)](https://github.com/etkane/Dsh-Launcher-Multi-configuration/releases/latest)

## 界面预览 / Screenshots

**主界面（启动预设 / Main window — Launch presets）**

![主界面 / Main interface](docs/main-interface.png)

**三通道更新选择（latest / next / alpha + 发布时间 / Channel selection with publish time）**

![更新对话框 / Channel update dialog](docs/channel-update-dialog.png)

**常用 DSH 命令页 / Common DSH commands tab**

![常用命令 / Commands tab](docs/commands-tab.png)

**编辑预设文件页（全部配置文件二级选项卡）/ Config files editor tab**

![编辑预设文件 / Config files tab](docs/config-files-tab.png)

**运行输出页（实时指令与结果 + DSH 后台回显）/ Live run-output tab**

![运行输出 / Run output tab](docs/run-output-tab.png)

一个给普通用户用的图形界面小工具：用 GUI 选择**预设配置**、勾选要开启/关闭的**插件与功能**，然后**一键启动独立的 dsh web 会话**。无需记命令行，不修改 profile 原始配置文件。界面支持**中英双语切换**。

A small GUI tool for everyday users: pick a **preset**, toggle **plugins & features**, then **launch an independent dsh web session** with one click. No command line to memorize, and your profile's original config is never modified. The UI supports **Chinese/English switching**.

## 功能 / Features

- **预设管理 Presets**：新建 / 复制 / 删除预设，每个预设包含 profile、patch 层、端口与浏览器选项；支持搜索。 Create / copy / delete presets; each holds a profile, patch layers, port and browser options; searchable.
- **插件配置 Plugins**：自动扫描本机 dsh 的插件/功能（bundle + 用户 patch），点击「启用」列切换开关即**自动保存**（独立 profile 写自身配置、命令无需 `--patch`；内置 profile 写 `configs/` 并挂当前预设），无需再点保存；有中文名的插件在「名称」列显示中文；支持搜索、按来源/状态过滤、多列排序；查看描述并一键打开发布页。 Auto-scan plugins/features; clicking the enable column **auto-saves** (isolated profile writes its own config, no `--patch` needed; built-in profile writes `configs/` and attaches to the preset); Chinese names shown in the Name column when available; search, filter, multi-column sort, view descriptions and open homepages.
- **长期配置 Persistent config**：内置 profile 的勾选结果自动保存为 dsh 原生格式的 patch，存放到 `configs/`，通过 `--patch` 叠加，随时可回退，不污染原配置；独立 profile 直接写入自身 `cordis.patch.yml`。 Built-in profiles auto-save toggles as native dsh patches in `configs/` applied via `--patch` (reversible, original untouched); isolated profiles write directly to their own `cordis.patch.yml`.
- **多实例并行 Multi-instance**：每个预设可设独立端口（固定 / `auto` 自动分配 / 留空默认 3080），支持"不自动打开浏览器"；启动前做端口占用预检。 Per-preset port (fixed / `auto` / empty=3080), "do not open browser" option, and pre-launch port-conflict check.
- **中英切换 Bilingual UI**：右上角下拉框一键切换中文 / English，选择自动保存到 `settings.json`。 Switch between 中文 / English from the top-right dropdown; the choice is saved to `settings.json`.
- **独立 Profile Isolated profiles**：新建预设时可直接创建一个全新的独立 `--profile`（通过 `dsh --profile <name> --from-default-profile web`），拥有独立的配置目录，与 web/desktop 隔离，并克隆 web 的 bundle 列表与依赖声明。启动前自动把 web 的 `node_modules` **物理复制**一份给独立 profile（旧版 junction 会自动迁移为实体副本），因此**无需重装即可看到 web 已安装的插件**，且在新实例里安装/卸载/更新插件**不会污染 web 默认实例**；插件开关写在各自 profile 的 `cordis.patch.yml`，两层互不影响。内置 profile 绝不被触碰。 When creating a preset, you can create a brand-new isolated `--profile` via `dsh --profile <name> --from-default-profile web`, with its own config directory, cloning web's bundle list and dependency declarations. Before launch, web's `node_modules` is **physically copied** into the isolated profile (legacy junctions auto-migrated to real copies), so **already-installed plugins appear without reinstalling**, and installing/uninstalling/updating plugins in the new instance **never pollutes the default web instance**; plugin toggles are written to each profile's own `cordis.patch.yml`. Built-in profiles are never touched.
- **四层配置起点 Four-layer starting point**：新建/复制预设时可选从 Bundle / Profile / Home / Patch 哪一层开始（对话框内含每层含义与影响的详细说明）；选定层会抓取累积快照存到 `configs/` 作为 `--patch` 叠加，不影响 web 默认配置。详见 [configs/四层配置说明.md](configs/四层配置说明.md)。 When creating/copying a preset, choose which layer (Bundle / Profile / Home / Patch) to start from (with per-layer explanations in the dialog); the chosen layer is captured as a snapshot into `configs/` and applied via `--patch`, leaving the web default config untouched. See [configs/四层配置说明.md](configs/四层配置说明.md).
- **进程与后台 Process & background**：扫描运行中的 dsh 进程并强制停止；开机启动默认以**纯托盘模式**静默拉起 DSH（无控制台、无任务栏窗口，仅通知区域图标，无需管理员）；注册 Windows 服务（需管理员 + pywin32）。 Scan running dsh processes and force-stop them; start-on-login launches DSH in **tray-only mode** (no console, no taskbar window, only a notification-area icon; no admin needed); install a Windows service (admin + pywin32 required).
- **系统托盘 System tray**：关闭窗口默认隐藏到托盘（右下角图标，左键恢复 / 右键菜单），可在启动选项里改为直接退出。 Closing the window hides to the tray by default (click to restore / right-click menu); change to quit directly in the launch options.
- **插件版本与更新 Plugin versions & updates**：插件页显示已安装版本号与「可更新」提示（对比 dsh-market 发现缓存），选中可更新插件可一键更新。 The Plugins tab shows installed versions and "updatable" hints (vs. the dsh-market discovery cache); select an updatable plugin to update it in one click.
- **配置整理 Organizer**：独立 Tab 按四层维度（Bundle/Profile/Home/Patch）管理所有配置文件，支持新建/重命名/删除/打开，并可列出与清理冗余的独立 profile（内置 profile  protected）。 A dedicated tab manages all config files by the four layers (Bundle/Profile/Home/Patch) — create/rename/delete/open — and lists/cleans redundant isolated profiles (built-in profiles are protected).
- **零依赖 Zero dependency**：Python 3 + tkinter（Windows 官方 Python 自带），无需第三方库；托盘采用纯 `ctypes` 实现，开机托盘自启用 VBS 隐藏拉起 `pythonw.exe`；仅可选的 Windows 服务依赖 pywin32。 Python 3 + tkinter (bundled with official Windows Python), no third-party libs required; the tray is implemented with pure `ctypes` and tray-only autostart uses a VBS hidden `pythonw.exe` launcher; pywin32 is needed only for the optional Windows service.

## v4.7 新特性 / What's new in v4.7

- **顶栏一键操作 / Header quick actions**：顶部右侧按「本机版本 → 检查更新 → 主题 → 语言 → 重启 DSH → 启动 DSH」排列，窄屏自动收起冗余文字；启动与重启无需再切换面板。 / Header order is Version → Check updates → Theme → Language → Restart DSH → Launch DSH, with compact labels on narrow screens.
- **11 个全宽选项卡 / 11 full-width tabs**：预设配置、启动、插件与功能配置、进程与后台、开机启动与服务、配置整理、编辑预设文件、日志核对、常用命令、运行输出、关于；按窗口宽度自动切换三档密度，800px 下全部可见，无需横向滚动。 / All features are reachable from 11 tabs that adapt density to 800 / 960 / 1280px widths.
- **编辑预设文件 / Config files editor**：集中列出 `presets.json`、`settings.json`、主题、开机配置、`configs/`、`patches/` 与 DSH profile 的 `settings.json`（二级选项卡），可直接编辑、保存、重载、打开文件与所在目录、复制路径。 / Lists and edits all launcher and DSH profile config files in secondary tabs, with save, reload, open file/folder and copy-path actions.
- **运行输出独立页 + 后台 DSH 回显 / Run-output tab + DSH echo**：所有按钮执行的命令与结果集中显示，启动 DSH 后自动切到该页；可开关后台 DSH 日志实时回显。 / Commands and results are shown in a dedicated tab (auto-selected after launch), with toggleable live echo of background DSH output.
- **开机纯托盘自启 / Tray-only autostart**：开机启动改为 VBS 静默拉起 `pythonw.exe --tray-autostart`，桌面与任务栏均无窗口，仅系统托盘图标；左键恢复、右键菜单；托盘由纯 `ctypes` 实现，便携 Python 无需 pywin32。 / Start-on-login now uses a VBS hidden `pythonw.exe --tray-autostart`: no desktop/taskbar window, tray icon only (left-click restore, right-click menu), implemented with pure `ctypes` so portable Python needs no pywin32.
- **稳定性修复 / Stability fixes**：修复启动时 `port_hint` 未定义弹错、运行日志被 DSH 独占锁死（`FileShare.ReadWrite`）、VBS 托盘自启端口冲突自动换空闲端口，以及命令提示时机与弹窗刷新。 / Fixed the `port_hint` startup error, exclusive lock on `launcher-run.log` (`FileShare.ReadWrite`), automatic free-port fallback in tray autostart, and prompt timing.

## v4.6 新特性 / What's new in v4.6

- **三通道更新 / Three update channels**：latest / next / alpha 分别显示版本号与发布时间，点击「检查更新」可在弹窗中选择通道并直接更新；更新前自动询问是否结束运行中的 dsh 进程。 / Shows version and publish time for each channel; pick a channel in the dialog to update directly, with a prompt before closing running dsh processes.
- **内置 Python 便携版 / Portable build with bundled Python**：下载 `Dsh-Launcher-Multi-configuration-v4.6.0-portable.zip`，解压双击 bat 即可运行，目标电脑无需安装 Python；以后改功能直接编辑同目录主程序。 / Download the portable zip, unzip and double-click the `.bat` — no Python installation needed on the target PC; edit the main script in place for future changes.
- **15 套高对比主题 / 15 high-contrast themes**：含经典白/Office 蓝/护眼绿/VS Code 深色/高对比黑及 10 套潘通色卡，按钮、输入框、模块边界与滚动条清晰可辨，切换主题不改变任何控件尺寸。 / Classic White, Office Blue, Eye-care Green, VS Code Dark, High Contrast Black and 10 Pantone palettes; clearer buttons, fields, borders and scrollbars, with fixed control sizes.
- **常显运行输出 + 常用命令页 / Live run-output panel + Commands tab**：所有按钮执行的命令与结果实时显示在底部深色窗口；「常用命令」页列出 21 条 dsh 相关命令，可搜索、复制并在运行输出中执行。 / Every command and result appears live in the bottom panel; the Commands tab lists 21 dsh commands with search, copy and run-in-output actions.
- **滚轮分区与默认完整展示 / Scoped wheel & full-content default**：滚轮只滚动鼠标所在的区域，启动页与常用命令页默认完整展示，内容足够时自动隐藏滚动条。 / Mouse wheel scrolls only the hovered region; the Launch and Commands tabs show their content by default and hide scrollbars when everything fits.
- **插件更新与进程重启修复 / Plugin update & process restart fixes**：插件在启动器内直接调用 `dsh plugin ... up` 更新；重启进程输出强制 UTF-8 解码，消除乱码并处理 Windows breakaway 权限降级。 / Plugins update in-app via `dsh plugin ... up`; process restart uses UTF-8 decoding (no garbled errors) and handles Windows breakaway permission fallback.

## 快速开始 / Quick start

**便携版 / Portable (recommended)**：下载 Release 中的 `Dsh-Launcher-Multi-configuration-v4.7.0-portable.zip`，解压后双击 `启动DSH配置启动器-版本检查版.bat`，无需安装 Python。仍需在 PATH 中安装 `dsh` 命令行（用于启动 dsh、更新 DSH 本体与插件）。

**源码版 / Source**：双击 `启动DSH配置启动器-版本检查版.bat`（需先安装 Python 3 且 `dsh` 在 PATH 中）。


双击 `启动DSH配置启动器.bat` 即可（需先安装 Python 3 且 `dsh` 在 PATH 中）。

Double-click `启动DSH配置启动器.bat` (requires Python 3 installed and `dsh` on PATH).

```sh
py -3 -c "import tkinter"   # 验证 tkinter / verify tkinter
dsh --version               # 验证 dsh / verify dsh
```

## 工作原理 / How it works

所有开关都通过 patch 条目覆盖实现，由 `--patch` 传给 dsh，绝不修改 profile 原始配置：

All toggles are applied as patch overrides passed to dsh via `--patch`; the profile's original config is never touched:

```yaml
- id: caveman
  name: dsh-caveman
  disabled: true    # false=启用 enabled, true=禁用 disabled
```

配置叠加顺序（低 → 高）：bundle patch → profile 的 `cordis.patch.yml` → `$DSH_HOME/cordis.patch.yml` → 命令行 `--patch`。

Override order (low → high): bundle patch → profile `cordis.patch.yml` → `$DSH_HOME/cordis.patch.yml` → command-line `--patch`.

多实例通过 web app 的 `--port` 参数实现（放在所有 `--patch` 之后透传）：

Multi-instance uses the web app's `--port` argument (passed through after all `--patch` flags):

```sh
dsh --profile web --patch configs/xxx.yml --port 8081 --no-open
```

**会话目录 / Session directory**：dsh 按启动时的 cwd 分目录保存对话（`~/.dsh/sessions/<cwd编码>`）。启动器统一用软件目录的上级目录作为 dsh 的工作目录，因此在启动器里启动的 web 与桌面版 web 共享同一份对话记录。
dsh stores conversations per launch cwd (`~/.dsh/sessions/<cwd-encoded>`). The launcher uses the parent folder of the app directory as dsh's cwd, so web launched here shares the same conversation history as the desktop web.

## 文件说明 / Files

| 文件 File | 作用 Purpose |
|---|---|
| `启动DSH配置启动器-版本检查版.bat` | 推荐双击入口：优先内置 `python\pythonw.exe`，否则用系统 Python / Recommended entry: prefers bundled `python\pythonw.exe`, falls back to system Python |
| `python\` | 便携版内置 Python 3.12 + tkinter（仅便携包）/ Bundled Python 3.12 + tkinter (portable zip only) |
| `launcher_theme.json` | 当前配色主题（顶部下拉切换 15 套）/ Current theme (15 palettes in the top dropdown) |
| `便携版说明.txt` | 便携版运行与二次开发说明 / Portable usage and customization notes |
| `dsh_web_launcher.py` | GUI 主程序 / Main GUI program |
| `dsh_service.py` | Windows 服务包装器（可选）/ Windows service wrapper (optional) |
| `presets.json` | 预设配置 / Presets (name/desc/profile/patch/port/browser options) |
| `settings.json` | 界面语言等设置 / UI language and other settings |
| `configs/` | 用户自定义配置长期存储目录（四层快照、插件配置）/ Persistent user config directory (four-layer snapshots, plugin configs) |
| `configs/四层配置说明.md` | 四层配置原理与隔离说明 / Four-layer config guide and isolation notes |
| `plugin-meta.json` | 用户手动补充的插件说明/发布页（可选，自动生成）/ User-added plugin notes/homepages (optional, auto-generated) |
| `patches/` | 示例 patch / Example patches |
| `使用说明.md` | 详细使用说明（中文）/ Detailed usage guide (Chinese) |
| `发布操作指南.md` | 更新验证、打包与手动发布到 GitHub 的操作指南 / Guide to verify, package and manually publish updates |
| `太阳logo.png` / `太阳logo.ico` | 窗口左上角与系统托盘图标 / Window corner and system-tray icon |

详细用法见 [使用说明.md](使用说明.md)。 / See [使用说明.md](使用说明.md) for detailed usage.

## 许可 / License

作者 / Author：**BiCang**。仅供个人学习与本地使用。 / For personal study and local use only.

---

<a id="english"></a>

## English (quick reference)

See the bilingual sections above — every feature, the override order, the multi-instance command and the file table are mirrored in English. The GUI itself switches between Chinese and English via the top-right language dropdown; your choice persists in `settings.json`.

- **Launch**: double-click `启动DSH配置启动器-版本检查版.bat` (or use the portable zip with bundled Python).
- **Configure**: pick a preset → tune plugins on the *Plugins & Features* tab → optionally set a port → *Launch DSH Web*.
- **Background**: the *Processes & Background* tab lets you scan/force-stop dsh processes; the *Startup & Service* tab enables tray-only start-on-login (no console/taskbar window, tray icon only) and manages a Windows service (run the launcher as administrator for the service).
- **Revert**: all plugin changes live in `configs/*.yml` patches — delete a patch or untoggle to revert, with no changes to your profile's own files.
- **Four layers**: when creating a preset, pick a starting layer; the launcher snapshots that layer into `configs/` and stacks it via `--patch`. Changes in a launched instance never write back to the web default profile. See [configs/四层配置说明.md](configs/四层配置说明.md).
- **Tray**: closing the window minimizes to a system-tray icon by default (left-click to restore, right-click for menu). Uncheck "Hide to system tray on close" in the launch options to quit directly instead.
- **Background launch**: the `.bat` entry, start-on-login and the Windows service all launch the real `dsh` CLI headlessly (verified end-to-end); the service needs administrator rights and pywin32. No extra packaging is required — just keep the folder together.
