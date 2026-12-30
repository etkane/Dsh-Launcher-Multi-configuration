#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DSH Web 配置启动器（增强版）
============================
面向普通用户：
  * 用图形界面选择“预设配置”，一键启动独立的 dsh web 会话；
  * 在 GUI 里勾选启用/关闭插件与功能，所改即所得地保存为长期配置；
  * 查看插件描述并一键打开发布页；
  * 自定义新配置长期存储，并注册为可复用的预设。

原理：所有开关都通过 `- id: <插件id>\n  disabled: true/false` 的 patch 条目
覆盖实现，由 `--patch` 传给 dsh，绝不修改 profile 原始配置。

依赖：Python 3 + tkinter（Windows 官方 Python 自带），零第三方库。
"""

from __future__ import annotations

import ctypes
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import threading
import queue
import tkinter as tk
from dataclasses import dataclass, field
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Dict, List, Optional, Tuple

# 系统托盘：纯 ctypes 调用 user32/shell32，便携版 Python 无需 pywin32 也能常驻托盘。
try:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        win32gui = win32api = win32con = None  # 保留兼容占位
    else:
        ctypes = None  # type: ignore[assignment]
        wintypes = None  # type: ignore[assignment]
        win32gui = win32api = win32con = None  # type: ignore[assignment]
except Exception:  # noqa: BLE001
    ctypes = None  # type: ignore[assignment]
    wintypes = None  # type: ignore[assignment]
    win32gui = win32api = win32con = None  # type: ignore[assignment]

# 查询类子进程统一用隐藏窗口标志：刷新进程列表/扫描插件等后台命令不再闪 cmd/ps 窗口。
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0

# --------------------- 常显「运行输出」指令追踪钩子 ---------------------
# 主线程启动时把 LauncherApp.emit_cmd 挂到这里；任何后台线程执行指令时
# 只需调用 trace_cmd(...)，即可把命令行、结果和耗时实时显示在常显窗口里。
CMD_TRACE = None  # type: ignore[assignment]


def trace_cmd(cmd: str, detail: str = "", level: str = "info") -> None:
    """把一条指令的执行情况送到常显运行输出窗口（无 GUI 时静默忽略）。"""
    if CMD_TRACE is None:
        return
    try:
        CMD_TRACE(cmd, detail, level)
    except Exception:  # noqa: BLE001
        pass


def _clean_text(text: str, max_len: int = 1500) -> str:
    """清理子进程输出里的控制字符与替换字符，避免出现乱码/刷屏。"""
    if not text:
        return ""
    s = str(text).replace("\ufffd", "?").replace("\x00", "")
    s = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", "", s)
    lines = [ln.rstrip() for ln in s.splitlines() if ln.strip()]
    out = "\n".join(lines)
    return out[:max_len] + ("…" if len(out) > max_len else "")

# ----------------------------- 多语言 (i18n) -----------------------------
LANG = "zh"  # "zh" 中文 / "en" English; loaded from settings.json below

# ----------------------------- 潘通 (Pantone TCX) 配色方案 -----------------------------
# 每套以 Pantone 年度色 / 经典色为基调，只改颜色，不改尺寸/字号/间距


def _blend(c1: str, c2: str, ratio: float) -> str:
    """把 c1 向 c2 混合 ratio，用于提升对比度而不引入新色系。"""
    def rgb(c: str) -> Tuple[int, int, int]:
        c = c.lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    a, b = rgb(c1), rgb(c2)
    return "#%02x%02x%02x" % tuple(round(a[i] * (1 - ratio) + b[i] * ratio) for i in range(3))


def _make_theme(bg: str, card: str, elev: str, border: str, text: str, muted: str,
                accent: str, tab_sel_bg: str, tab_sel_fg: str, sel_bg: str,
                sel_fg: str, ok: str, warn: str, err: str, run_bg: str,
                run_fg: str, tip_bg: str, dark_ui: bool = False) -> Dict[str, str]:
    """由主色派生完整配色键：提升文字/边框/滚动条对比度，并让按钮清晰可辨。"""
    btn_fg = "#141820" if dark_ui else "#ffffff"
    muted = _blend(muted, text, 0.28)
    border = _blend(border, text, 0.18)
    border_dark = _blend(border, text, 0.35)
    btn_bg = _blend(elev, text, 0.06 if dark_ui else 0.03)
    entry_bg = _blend(card, text, 0.05 if dark_ui else 0.01)
    accent_dark = _blend(accent, text if dark_ui else "#000000", 0.20)
    return dict(
        BG=bg, CARD=card, ELEV=elev, BORDER=border, BORDER_DARK=border_dark,
        TEXT=text, MUTED=muted, ACCENT=accent, TAB_SEL_BG=tab_sel_bg,
        TAB_SEL_FG=tab_sel_fg,
        BTN_BG=btn_bg, BTN_HOVER=_blend(btn_bg, accent, 0.18),
        BTN_PRESS=_blend(btn_bg, accent, 0.30), ENTRY_BG=entry_bg,
        BTN_ACC_BG=accent, BTN_ACC_FG=btn_fg, BTN_ACC_BORDER=accent_dark,
        BTN_ACC_ACTIVE=accent_dark, BTN_ACC_PRESS=_blend(accent_dark, "#000000", 0.15),
        BTN_ACC_DISABLED=border, SEL_BG=sel_bg, BTN_ACTIVE_BORDER=accent,
        DISABLED_FG=muted, OK=ok, WARN=warn, ERR=err,
        RUN_BG=run_bg, RUN_FG=run_fg, RUN_OK=ok, RUN_ERR=err,
        RUN_WARN=warn, RUN_INFO=run_fg, RUN_TIME=accent,
        LINK=accent, LIST_BG=card, LIST_FG=text, LIST_SEL_BG=sel_bg,
        LIST_SEL_FG=sel_fg, PREVIEW_BG=run_bg, PREVIEW_FG=run_fg,
        TIP_BG=tip_bg, TIP_FG=text,
        SCROLL_BG=_blend(border, text, 0.28), SCROLL_TROUGH=_blend(elev, bg, 0.5),
        SCROLL_ARROW=text,
    )


THEMES: Dict[str, Dict[str, str]] = {
    # 19-4052 Classic Blue × 11-0602 Snow White（年度色，沉稳清爽，默认）
    "经典蓝 19-4052": _make_theme(
        "#f4f6f9", "#ffffff", "#eaf0f7", "#d4dfec", "#1b2a41", "#6b7b8e",
        "#0f4c81", "#dce8f6", "#0f4c81", "#d4e5f7", "#12375d",
        "#2e7d5b", "#b7791f", "#b83232", "#f8fafc", "#1b2a41", "#eaf0f7"),
    # 13-1023 Peach Fuzz（2024 年度色）
    "柔和桃 13-1023": _make_theme(
        "#fcf6f1", "#fffdfb", "#f6e9df", "#e7d3c5", "#3d2b24", "#8a7165",
        "#c87150", "#f9e5d8", "#a85132", "#f7dfd1", "#8f4327",
        "#2e7d5b", "#b7791f", "#b83232", "#fdfaf7", "#3d2b24", "#f6e9df"),
    # 16-5810 Sage / 15-0343 Greenery（自然绿）
    "鼠尾草 16-5810": _make_theme(
        "#f3f6f2", "#ffffff", "#e7efe6", "#cedccb", "#243329", "#6c7e70",
        "#3e7c59", "#dcebdd", "#2c6344", "#d7ead8", "#22503a",
        "#2e7d5b", "#b7791f", "#b83232", "#f8fbf8", "#243329", "#e7efe6"),
    # 13-1407 Rose Quartz（柔和玫瑰）
    "玫瑰石英 13-1407": _make_theme(
        "#fbf6f7", "#ffffff", "#f4e7ea", "#e7d2d8", "#3b2a30", "#816c74",
        "#a64b6a", "#f7e2e9", "#923c5b", "#f5dce5", "#7d3350",
        "#2e7d5b", "#b7791f", "#b83232", "#fdfafb", "#3b2a30", "#f4e7ea"),
    # 13-0755 Lemonade / 11-0605 Vanilla Cream（暖黄）
    "奶油黄 13-0755": _make_theme(
        "#faf8f2", "#ffffff", "#f3eedf", "#e4dcc5", "#3a3324", "#80765f",
        "#9c7418", "#f5ebd2", "#825e10", "#f3e6c8", "#6f500d",
        "#2e7d5b", "#b7791f", "#b83232", "#fcfaf5", "#3a3324", "#f3eedf"),
    # 17-5104 Ultimate Gray（年度色，中性灰）
    "终极灰 17-5104": _make_theme(
        "#1e2022", "#27292c", "#33363a", "#45494f", "#edf0f3", "#a2a9b1",
        "#9ab4d6", "#354356", "#e5eefb", "#36475b", "#edf3fb",
        "#7fc39c", "#dbbc7a", "#e38c8c", "#17191b", "#edf0f3", "#33363a", True),
    # 19-3923 Navy Blazer（深海海军蓝）
    "海军蓝 19-3923": _make_theme(
        "#132032", "#1b2c42", "#243852", "#35506e", "#e8f0f8", "#9fb4c9",
        "#7cb2e8", "#264463", "#dceeff", "#274a6c", "#e8f3ff",
        "#7fc39c", "#dbbc7a", "#e38c8c", "#0e1928", "#e8f0f8", "#243852", True),
    # 18-3838 Very Peri（2022 年度色，长春花蓝）
    "长春花蓝 18-3838": _make_theme(
        "#1c182c", "#27213c", "#322b4b", "#483f68", "#eeeaf8", "#b0a6c8",
        "#a695f0", "#3a3159", "#e8e2ff", "#3d3360", "#f0ecff",
        "#7fc39c", "#dbbc7a", "#e38c8c", "#161224", "#eeeaf8", "#322b4b", True),
    # 19-5511 Ivy Green / 18-0430 Lichen（常春藤绿）
    "常春藤绿 19-5511": _make_theme(
        "#14211c", "#1c2d26", "#253b31", "#365246", "#e6f1eb", "#9bb5a8",
        "#7cc49c", "#264235", "#ddf5e7", "#27503d", "#e6f7ed",
        "#7fc39c", "#dbbc7a", "#e38c8c", "#101a16", "#e6f1eb", "#253b31", True),
    # 17-1230 Mocha Mousse（2025 年度色，摩卡棕）
    "摩卡棕 17-1230": _make_theme(
        "#231c19", "#302622", "#3d302a", "#55453c", "#f2eae4", "#b8a599",
        "#d9a77c", "#48362c", "#f7e4d2", "#4e3a2e", "#f9eadb",
        "#7fc39c", "#dbbc7a", "#e38c8c", "#1d1714", "#f2eae4", "#3d302a", True),
    # ---- 常见经典配色（高对比、易阅读）----
    "经典白 Windows": _make_theme(
        "#f0f0f0", "#ffffff", "#e6e8ec", "#b8bec8", "#111418", "#505866",
        "#0067c0", "#dcebfb", "#004e92", "#cfe3fa", "#103a6b",
        "#1a7540", "#9a5b00", "#b42318", "#fafafa", "#111418", "#e6e8ec"),
    "经典蓝 Office": _make_theme(
        "#e8eef7", "#ffffff", "#dce6f3", "#a8bdd6", "#102a43", "#465e78",
        "#005a9e", "#d4e6f8", "#004578", "#cde2f7", "#0b3358",
        "#1a7540", "#9a5b00", "#b42318", "#f8fbff", "#102a43", "#dce6f3"),
    "护眼豆沙绿": _make_theme(
        "#e3f0e6", "#f5fbf7", "#d4e8da", "#95bda2", "#123020", "#3d604b",
        "#166b3a", "#cfe9d7", "#0f522c", "#c5e5cf", "#0b3e21",
        "#1a7540", "#9a5b00", "#b42318", "#f2faf4", "#123020", "#d4e8da"),
    "VS Code 深色": _make_theme(
        "#1e1e1e", "#252526", "#2d2d30", "#55585e", "#f2f2f2", "#c8c8c8",
        "#4fc1ff", "#2f3f4d", "#e2f5ff", "#2a4a5e", "#f2faff",
        "#6a9955", "#d7ba7d", "#f14c4c", "#181818", "#f2f2f2", "#2d2d30", True),
    "经典黑高对比": _make_theme(
        "#000000", "#121212", "#1e1e1e", "#808080", "#ffffff", "#dcdcdc",
        "#66c2ff", "#1f3b52", "#e6f6ff", "#1a4a6e", "#ffffff",
        "#66dd88", "#ffd166", "#ff7b7b", "#080808", "#ffffff", "#1e1e1e", True),
}
THEME_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launcher_theme.json")
THEME_EN = {
    "经典白 Windows": "Classic White (Windows)",
    "经典蓝 Office": "Classic Blue (Office)",
    "护眼豆沙绿": "Eye-care Green",
    "VS Code 深色": "VS Code Dark",
    "经典黑高对比": "High Contrast Black",
    "经典蓝 19-4052": "Classic Blue 19-4052",
    "柔和桃 13-1023": "Peach Fuzz 13-1023",
    "鼠尾草 16-5810": "Sage Green 16-5810",
    "玫瑰石英 13-1407": "Rose Quartz 13-1407",
    "奶油黄 13-0755": "Lemonade 13-0755",
    "终极灰 17-5104": "Ultimate Gray 17-5104",
    "海军蓝 19-3923": "Navy Blazer 19-3923",
    "长春花蓝 18-3838": "Very Peri 18-3838",
    "常春藤绿 19-5511": "Ivy Green 19-5511",
    "摩卡棕 17-1230": "Mocha Mousse 17-1230",
}
DEFAULT_THEME = "经典白 Windows"


def load_theme_name() -> str:
    """读取已保存的配色方案；非法值回退到潘通经典蓝。"""
    try:
        if os.path.isfile(THEME_FILE):
            with open(THEME_FILE, "r", encoding="utf-8") as f:
                name = str(json.load(f).get("theme", ""))
            if name in THEMES:
                return name
    except Exception:  # noqa: BLE001
        pass
    return DEFAULT_THEME


def save_theme_name(name: str) -> None:
    try:
        with open(THEME_FILE, "w", encoding="utf-8") as f:
            json.dump({"theme": name}, f, ensure_ascii=False, indent=2)
    except Exception:  # noqa: BLE001
        pass


EN_DICT = {
    "启动": "Start",
    "停止": "Stop",
    "DSH Web 配置启动器": "DSH Web Launcher",
    "仅 Windows 支持此功能": "Windows only",
    "查询超时": "Query timed out",
    "无效 PID": "Invalid PID",
    "保存设置失败：": "Failed to save settings: ",
    "仅 Windows 支持开机启动": "Start-on-login is Windows-only",
    "仅 Windows 支持": "Windows only",
    "未安装": "Not installed",
    "未知": "Unknown",
    "缺少 dsh_service.py 服务包装脚本": "Missing dsh_service.py service wrapper script",
    "缺少 pywin32，请先运行：py -3 -m pip install pywin32": "Missing pywin32, please run: py -3 -m pip install pywin32",
    "写服务配置失败：": "Failed to write service config: ",
    "无效操作": "Invalid action",
    "读取 ": "Reading ",
    " 失败: ": " failed: ",
    "预设文件读取失败，使用内置默认：\n": "Failed to read presets file, using built-in defaults:\n",
    "使用 web profile 的原始配置，不叠加任何 patch。": "Use the web profile's original config, no patches applied.",
    "用 rescue profile 启动，适合排错。": "Launch with the rescue profile, useful for troubleshooting.",
    "保存预设失败：\n": "Failed to save preset:\n",
    "  选预设 → 调插件 → 一键启动": "  Pick a preset → tune plugins → launch",
    "预设配置": "Presets",
    "清除": "Clear",
    "＋ 新建预设": "+ New preset",
    "复制": "Duplicate",
    "删除": "Delete",
    " 启动 ": " Launch ",
    " 插件与功能配置 ": " Plugins & Features ",
    " 进程与后台 ": " Processes & Background ",
    "提示：启动的是全新独立会话，不影响当前页面。": "Note: this launches a fresh independent session; the current page is unaffected.",
    "编辑预设文件": "Edit presets file",
    "启动 DSH Web": "Launch DSH Web",
    "预设详情": "Preset details",
    "启动配置": "Launch options",
    "刷新": "Refresh",
    "端口：": "Port: ",
    "保存端口设置": "Save port setting",
    "恢复默认": "Restore default",
    "自动空闲端口": "Auto free port",
    "留空=默认；auto=自动；改完点“保存端口设置”": "Blank=default; auto=automatic; then click \"Save port setting\"",
    "不自动打开浏览器窗口": "Do not auto-open browser window",
    "用可见 PowerShell 窗口启动（显示日志，窗口保持打开，便于手动关闭）": "Launch in a visible PowerShell window (shows logs, stays open for manual close)",
    "叠加的 patch 层（按顺序，后者覆盖前者）：": "Patches to apply (in order, later ones override earlier): ",
    "添加 patch…": "Add patch…",
    "移除选中": "Remove selected",
    "打开选中 patch": "Open selected patch",
    "预览命令（只读）：": "Command preview (read-only): ",
    "进程 / 开机启动 / 服务管理仅支持 Windows。": "Process / start-on-login / service management are Windows-only.",
    "运行中的 DSH 进程": "Running DSH processes",
    "端口": "Port",
    "命令行": "Command line",
    "刷新进程列表": "Refresh process list",
    "强制停止选中": "Force stop selected",
    "开机启动（登录 Windows 后自动启动一个 dsh，无需管理员）": "Start on login (auto-start a dsh after Windows login, no admin needed)",
    "启用（用当前预设）": "Enable (using current preset)",
    "关闭开机启动": "Disable start-on-login",
    "提示：改了预设的端口/浏览器选项后，重新点一次“启用”以刷新。": "Note: after changing the preset's port/browser options, click \"Enable\" again to refresh.",
    "Windows 服务（开机自启、后台常驻，需管理员 + pywin32）": "Windows service (auto-start, background, needs admin + pywin32)",
    "当前会话是否管理员：%s": "Current session is administrator: %s",
    "是": "Yes",
    "否（服务管理需“以管理员身份运行”本启动器）": "No (service management requires running this launcher \"as administrator\")",
    "安装服务（用当前预设）": "Install service (using current preset)",
    "卸载服务": "Uninstall service",
    "启动服务": "Start service",
    "停止服务": "Stop service",
    "开机启动：已启用": "Start-on-login: enabled",
    "开机启动：未启用": "Start-on-login: disabled",
    "服务状态：%s": "Service status: %s",
    "未发现运行中的 dsh 进程。": "No running dsh processes found.",
    "请先在列表里选中一个 dsh 进程。": "Please select a dsh process in the list first.",
    "强制停止以下 dsh 进程（含其子进程）？\nPID: ": "Force stop the following dsh processes (including children)?\nPID: ",
    "部分进程停止失败：\n": "Some processes failed to stop:\n",
    "已强制停止选中的 dsh 进程。": "Force-stopped the selected dsh processes.",
    "启用开机启动失败：\n": "Failed to enable start-on-login:\n",
    "已启用开机启动：登录 Windows 后自动启动预设“": "Start-on-login enabled: after Windows login, auto-launch preset \"",
    "如需取消，点“关闭开机启动”。": "To cancel, click \"Disable start-on-login\".",
    "已关闭开机启动。": "Start-on-login disabled.",
    "服务管理需要管理员权限。\n请关闭本启动器，右键“以管理员身份运行”后重试。": "Service management requires administrator rights.\nClose this launcher, right-click and \"Run as administrator\", then retry.",
    "服务已安装并设为开机自动启动。\n可用“启动/停止服务”按钮控制。\n\n": "Service installed and set to auto-start.\nUse the Start/Stop service buttons to control it.\n\n",
    "安装服务失败：\n": "Failed to install service:\n",
    "服务已卸载。": "Service uninstalled.",
    "卸载服务失败：\n": "Failed to uninstall service:\n",
    "服务已": "Service ",
    "服务": "service",
    "失败：\n": " failed:\n",
    "搜索：": "Search: ",
    "来源：": "Source: ",
    "状态：": "Status: ",
    "排序：": "Sort: ",
    "重新扫描": "Rescan",
    "点“启用”列切换，保存后生成到该预设的自定义 patch；双击某行查看说明/发布页": "Click the \"Enabled\" column to toggle; saving writes a custom patch for the preset; double-click a row to view info/release page",
    "批量（仅当前显示项）：": "Bulk (visible items only): ",
    "全部启用": "Enable all",
    "全部禁用": "Disable all",
    "仅看已禁用": "Only disabled",
    "仅看已启用": "Only enabled",
    "全部插件": "All plugins",
    "启用": "Enable",
    "插件 ID": "Plugin ID",
    "插件说明": "Plugin description",
    "未选择插件": "No plugin selected",
    "（点击链接打开发布页 / README）": "(click the link to open the release page / README)",
    "编辑说明/链接…": "Edit info/link…",
    "恢复自动获取": "Restore auto-fetch",
    "配置名：": "Config name: ",
    "保存为长期配置并用于当前预设": "Save as persistent config for current preset",
    "（无说明）": "(no description)",
    "  （文件不存在）": "  (file missing)",
    " - 插件配置": " - plugin config",
    "已刷新，发现 ": "Refreshed, found ",
    " 个 profile。": " profiles.",
    "请先选择一个预设。": "Please select a preset first.",
    "端口必须是 1-65535 的数字，或留空（默认），或 auto。": "Port must be a number 1-65535, blank (default), or auto.",
    "默认端口（3080）": "Default port (3080)",
    "固定端口 ": "Fixed port ",
    "是否自动换一个空闲端口启动？\n": "Switch to an auto free port to start?\n",
    "· 是(Y)：换端口启动（推荐）\n": "· Yes(Y): switch port and start (recommended)\n",
    "· 否(N)：取消本次启动": "· No(N): cancel this launch",
    "已保存：": "Saved: ",
    "\n预设“": "\nPreset \"",
    "”的端口设置已持久化。": "\" port setting saved.",
    "选择 patch 文件": "Select patch file",
    "所有文件": "All files",
    "该 patch 文件不存在。": "This patch file does not exist.",
    "保存说明失败：\n": "Failed to save info:\n",
    "当前筛选条件下没有显示的插件，无可操作项。": "No plugins visible under current filters; nothing to act on.",
    "禁用": "Disable",
    "已将当前显示的 ": "Set all ",
    " 个插件全部设为": " visible plugins to ",
    "隐藏的插件未改动；改动已自动保存。": "Hidden plugins were not changed; changes were saved automatically.",
    "显示 ": "Show ",
    " 个插件/功能": " plugins/features",
    " 启用 / ✗ ": " enabled / ✗ ",
    " 禁用）": " disabled)",
    "来源包：": "Source package: ",
    "当前：": "Current: ",
    "（暂无描述，可点下方按钮自行补充）": "(no description yet, use the button below to add)",
    "（暂无发布页链接，可点下方按钮补充）": "(no release link yet, use the button below to add)",
    "该插件没有可用发布页链接。": "This plugin has no release link.",
    "请先选择一个插件。": "Please select a plugin first.",
    "编辑说明 - ": "Edit info - ",
    "描述：": "Description: ",
    "发布页 / README 链接：": "Release page / README link: ",
    "（留空并保存可恢复自动获取的值）": "(leave blank and save to restore the auto-fetched value)",
    "说明已保存。": "Info saved.",
    "保存": "Save",
    "# 由 DSH Web 配置启动器生成 —— 插件启用/禁用配置\n": "# Generated by DSH Web Launcher -- plugin enable/disable config\n",
    "# 配置名：": "# Config name: ",
    "    生成时间：": "    Generated: ",
    "# 勾选状态见下方 disabled：false=启用，true=禁用\n": "# See disabled below: false=enabled, true=disabled\n",
    "保存配置失败：\n": "Failed to save config:\n",
    "配置“": "Config \"",
    "”已保存并长期存储：\n": "\" saved and stored persistently:\n",
    "\n\n已挂到预设“": "\n\nAttached to preset \"",
    "”，下次启动自动叠加。": "\", auto-applied on next launch.",
    "新建预设": "New preset",
    "新预设": "New preset",
    "复制预设": "Duplicate preset",
    " - 副本": " - copy",
    "至少保留一个预设。": "Keep at least one preset.",
    "确定删除预设“": "Delete preset \"",
    "”？（不会删除 patch 文件）": "\"? (patch files will not be deleted)",
    "名称：": "Name: ",
    "名称": "Name",
    "说明：": "Description: ",
    "请填写名称。": "Please enter a name.",
    "无法打开文件：\n": "Cannot open file:\n",
    "无法打开链接：\n": "Cannot open link:\n",
    "未在 PATH 中找到 dsh 命令。\n请确认 DSH CLI 已安装并加入 PATH，或从能运行 dsh 的终端启动本工具。": "dsh not found on PATH.\nMake sure the DSH CLI is installed and on PATH, or start this tool from a terminal where dsh works.",
    "当前 PATH 中的 dsh 是桌面版包装器，不支持自定义端口 / 不打开浏览器选项。\n": "The dsh on PATH is the desktop wrapper and does not support custom ports / no-open-browser options.\n",
    "这些设置可能被忽略。建议安装真实的 DSH CLI 并放在 PATH 靠前位置。": "These settings may be ignored. Install the real DSH CLI and put it earlier on PATH.",
    "端口 ": "Port ",
    " 已被占用（可能已有 dsh 实例在跑）。\n\n": " is already in use (a dsh instance may be running).\n\n",
    "· 是(Y)：换一个自动空闲端口启动\n": "· Yes(Y): use an auto free port instead\n",
    "· 否(N)：仍用该端口启动（可能失败）\n": "· No(N): still use this port (may fail)\n",
    "· 取消：不启动": "· Cancel: do not launch",
    "以下 patch 未找到，仍要继续吗？\n\n": "The following patches were not found. Continue anyway?\n\n",
    "\n\n原样传给 dsh 可能导致启动失败。": "\n\nPassing them as-is to dsh may cause launch failure.",
    "PowerShell窗口": "PowerShell window",
    "独立控制台": "Separate console",
    "，端口 ": ", port ",
    "（默认 3080）": "(default 3080)",
    "已在新 PowerShell 窗口启动 DSH Web": "DSH Web launched in a new PowerShell window",
    "窗口会保持打开，可查看日志；关闭该窗口即停止这个 dsh 实例。": "The window stays open for logs; closing it stops this dsh instance.",
    "\n输出也会同步写入「日志核对」页的启动器运行日志。": "\nOutput is also written to the launcher run log on the Log tab.",
    "后台运行": "Background",
    "已启动 DSH Web 会话": "DSH Web session launched",
    "已在后台启动 DSH Web": "DSH Web launched in the background",
    "。\n请查看新打开的控制台/浏览器窗口。\n\n": ".\nCheck the newly opened console/browser window.\n\n",
    "。\n无控制台窗口弹出；dsh 输出已写入「日志核对」页的启动器运行日志。\n\n": ".\nNo console window pops up; dsh output is written to the launcher run log on the Log tab.\n\n",
    "如需一个可见、可手动关闭的窗口，请勾选“用可见 PowerShell 窗口启动”后重试。": "For a visible, manually closable window, check \"Launch in a visible PowerShell window\" and retry.",
    "若没看到浏览器或怀疑启动失败，请在上方勾选“用可见 PowerShell 窗口启动”后重试，以查看具体错误。": "If no browser appeared or launch seems to have failed, check \"Launch in a visible PowerShell window\" above and retry to see the error.",
    "启动失败：\n": "Launch failed:\n",
    "    来源 Profile：": "    Source Profile: ",
    "# 生成命令：": "# Generated by: ",
    "# 生成时间：": "# Generated at: ",
    "# 由 DSH Web 配置启动器生成的四层配置快照\n": "# Four-layer config snapshot generated by DSH Web Launcher\n",
    "# 说明：本文件作为 --patch 覆盖层叠加；在 dsh Web UI 的改动只影响本实例，不写回 web 默认配置。\n": "# Note: this file is stacked as a --patch overlay; changes in the dsh Web UI affect only this instance and are not written back to the web default config.\n",
    "# 起始层：": "# Starting layer: ",
    "　Bundle/Profile/Home 会抓取当前快照存到 configs/ 作为 --patch 叠加；\n　选 Patch 则不预置，只以 Profile 当前配置为基础。": "  All four layers capture config into configs/ and add it as a --patch overlay;\n  Patch uses the Profile's current config as the starting point.",
    "无法读取配置快照。": "Could not read the config snapshot.",
    "生成配置快照失败：\n": "Failed to generate config snapshot:\n",
    "起始配置层：": "Starting config layer: ",
    "未在 PATH 中找到 dsh 命令。": "dsh command not found in PATH.",
    "关闭窗口时隐藏到系统托盘（取消则直接退出程序）": "Hide to system tray on close (uncheck to quit directly)",
    "恢复窗口 (&R)": "Restore window (&R)",
    "退出 (&Q)": "Quit (&Q)",
    "”及其生成的配置文件？（不影响系统内置 web/desktop 等 profile）":
        "” and its generated config files? (built-in web/desktop profiles are not affected)",
    "将删除：": "Will delete:",
    "删除配置文件失败：\n": "Failed to delete config file:\n",
    "确定": "OK",
    "取消": "Cancel",
    "使用现有 Profile": "Use existing Profile",
    "新建独立 Profile（与 web/desktop 完全隔离）": "Create isolated Profile (separate from web/desktop)",
    "新 Profile 名称：": "New Profile name:",
    "模板来源：": "Template:",
    "起始配置层（详见下方说明）：": "Starting config layer (see details below):",
    "说明：新建的 Profile 拥有独立的 node_modules 与配置目录，与 web/desktop 互不干扰。":
        "Note: a new Profile has its own node_modules and config directory, isolated from web/desktop.",
    "请填写新 Profile 名称。": "Enter a name for the new Profile.",
    "该名称与内置 profile 冲突，请换一个。": "That name conflicts with a built-in profile; pick another.",
    "Profile 名只能包含字母、数字、下划线和连字符。":
        "Profile names may only contain letters, digits, underscores and hyphens.",
    "该 Profile 已存在，为避免覆盖已有配置，请换一个名称。":
        "That Profile already exists; pick another name to avoid overwriting existing config.",
    "创建独立 Profile 失败：\n": "Failed to create isolated Profile:\n",
    "创建独立 Profile 失败。": "Failed to create isolated Profile.",
    "Profile 创建后未找到 package.json。": "package.json not found after Profile creation.",
    "已创建独立 Profile：": "Created isolated Profile: ",
    "版本": "Version",
    "可更新": "Update",
    "更新选中插件": "Update selected plugin",
    "重启选中进程": "Restart selected process",
    "重启会先强制停止选中的 dsh 进程（含其子进程），再按原命令行重新启动。继续？":
        "Restart will force-stop the selected dsh process (and its children), then relaunch it with the original command line. Continue?",
    "部分进程重启失败：\n": "Some processes failed to restart:\n",
    "已重启选中的 dsh 进程。": "Restarted the selected dsh process.",
    "命令行为空，无法重启": "Empty command line, cannot restart",
    "已按原命令行重新启动": "Relaunched with the original command line",
    "来源包：": "Package: ",
    "当前：": "Current: ",
    "该插件没有可更新的 npm 包名（来源为 bundle/自定义）。":
        "This plugin has no updatable npm package (source is bundle/custom).",
    "找不到真实 dsh CLI，无法更新插件。": "Real dsh CLI not found; cannot update plugin.",
    "更新命令将在新窗口执行：\n": "The update command will run in a new window:\n",
    "继续？": "Continue?",
    "将执行插件更新命令：\n": "Run the plugin update command:\n",
    "开始更新插件…": "Updating plugin…",
    "插件更新完成": "Plugin update completed",
    "插件更新失败：\n": "Plugin update failed:\n",
    "插件更新失败": "Plugin update failed",
    "切换配色：%s": "Color theme: %s",
    "已生效并保存": "Applied and saved",
    "版本：": "Version: ",
    "可更新：": "Update available: ",
}

EN_DICT.update({
    "起始层无效。": "Invalid starting layer.",
    "配置文件已创建。": "Config file created.",
    "配置文件已存在。": "Config file already exists.",
    "重命名配置文件失败：\n": "Failed to rename config file:\n",
    "刷新": "Refresh",
    "不使用 patch 启动（命令仅 dsh --profile，不生成配置快照）":
        "Launch without any patch (command is only `dsh --profile`, no snapshot generated)",
    "启动命令预览": "Launch command preview",
    "<新Profile>": "<new-profile>",
    "预设名称已存在，请换一个。": "A preset with this name already exists; pick another.",
    "同时删除独立 Profile：": "Also delete isolated Profile: ",
    "删除独立 Profile 失败：\n": "Failed to delete isolated Profile:\n",
    "系统内置 profile 不允许删除。": "Built-in profiles cannot be deleted.",
    "＋ 新建": "+ New",
    "新建配置快照": "New config snapshot",
    "重命名": "Rename",
    "打开文件": "Open file",
    "打开文件失败：": "Failed to open file: ",
    " 配置整理 ": " Config Organizer ",
    "按四层维度整理 configs/ 下的配置文件。可新建、重命名、删除、打开。":
        "Organize config files in configs/ by the four layers. Create, rename, delete and open.",
    "维度 / 文件": "Layer / File",
    "起始层": "Starting layer",
    "配置名": "Config name",
    "文件": "File",
    "被引用的预设": "Referenced by presets",
    "来源 Profile：": "Source Profile: ",
    "已生成：": "Created: ",
    "确定删除配置文件": "Delete config file ",
    "仍被这些预设引用：": "Still referenced by these presets: ",
    "请先选中一个配置文件。": "Please select a config file first.",
    "配置文件不存在。": "Config file does not exist.",
    "新配置名称：": "New config name: ",
    "配置文件已重命名。": "Config file renamed.",
    "配置文件已删除。": "Config file deleted.",
    "（无）": "(none)",
    "该 Profile 仍被这些预设引用：": "This Profile is still referenced by presets: ",
    "确定删除独立 Profile：": "Delete isolated Profile: ",
    "独立 Profile 已删除。": "Isolated Profile deleted.",
    "独立 Profile 不支持在此改名。": "Isolated Profiles cannot be renamed here.",
    "本启动器创建": "Created by launcher",
    "外部创建": "Created externally",
    "独立 Profile": "Isolated Profile",
    " 关于 ": " About ",
    "版本 v3.0  ·  作者：Bi": "Version v3.0  ·  Author: Bi",
    "微信号：": "WeChat ID: ",
    "制作时间：2026-11-29\n\n": "Built: 2026-11-29\n\n",
    "软件说明：本启动器为 DSH Web 提供图形化管理：选择/新建预设配置、按 dsh 四层机制生成配置快照、勾选启用或禁用插件与功能、管理独立 Profile、查看运行中的 dsh 进程并支持重启、开机启动与 Windows 服务注册、系统托盘常驻、中英文界面切换。\n\n": "Description: This launcher provides GUI management for DSH Web: select/create preset configs, generate config snapshots by dsh four-layer mechanism, toggle plugins/features, manage isolated Profiles, view and restart running dsh processes, autostart and Windows service registration, system tray, and zh/en UI switching.\n\n",
    "所有额外配置均保存在软件目录 configs/ 下，通过 --patch 叠加，绝不修改 dsh 默认的 web/desktop 配置。\n\n": "All extra configs are saved under the software folder configs/ and applied via --patch; dsh default web/desktop configs are never modified.\n\n",
    "GitHub 地址：": "GitHub: ",
    "吾爱破解：": "52pojie: ",
    "复制": "Copy",
    "已复制到剪贴板。": "Copied to clipboard.",
})

EN_DICT.update({
    "    本文件层：": "    File layer: ",
    "# 说明：本文件仅含该层条目，与其它层文件以多个 --patch 依次叠加；在 dsh Web UI 的改动只影响本实例。\n": "# Note: this file contains only this layer entries; layers stack via multiple --patch in order; dsh Web UI changes affect only this instance.\n",
})
EN_DICT.update({
    "独立 Profile 的插件开关已写入该 profile 自身配置，启动命令无需 --patch。": "Plugin toggles saved into this profile's own config; no --patch needed.",
    "独立 Profile 未更改任何插件开关。": "No plugin toggles changed for this profile.",
    "写入 profile 配置失败：\n": "Failed to write profile config:\n",
    "仅独立 profile（非 web/desktop 等内置）支持直接写入 profile 配置。": "Only independent profiles (not built-in web/desktop) support direct profile config.",
    "已写入 ": "Saved ",
    " 项。": " item(s).",
    "点“启用”列切换：独立 profile 直接写入自身配置；内置 profile 保存为自定义 patch；双击查看说明/发布页": "Click the Enabled column to toggle: independent profiles write directly to their own config; built-in profiles save as a custom patch; double-click a row for details/homepage",
})
EN_DICT.update({
    "写入目标：": "Write target: ",
    "直接改 Profile": "Edit Profile directly",
    "外挂 patch": "External patch",
    "（直接改 Profile：命令等同 dsh web，无 --patch；外挂 patch：写入 configs/ 并叠加 --patch）": "(Edit Profile directly: command equals `dsh web`, no --patch; External patch: write to configs/ and stack --patch)",
    "点“启用”列切换；点“名称/插件 ID”列复制；双击查看说明/发布页": "Click Enabled column to toggle; click Name/ID column to copy; double-click for details/homepage",
    "已复制：": "Copied: ",
    "补充安装 / 脚本…": "Supplement install / script...",
    "补充安装 / 脚本 - ": "Supplement install / script - ",
    "插件：": "Plugin: ",
    "安装渠道（自动获取，可手动修改）：": "Install channel (auto-detected, editable): ",
    "npm 包名：": "npm package: ",
    "GitHub 地址：": "GitHub URL: ",
    "（无 GitHub 地址，可手动填写）": "(No GitHub URL detected; enter manually)",
    "拉取版本差异": "Fetch version difference",
    "安装 / 更新": "Install / Update",
    "本地版本：": "Local version: ",
    "最新版本：": "Latest version: ",
    "版本差异：": "Version difference: ",
    "未发现更新或已为最新": "No update found or already latest",
    "未获取到版本信息，可手动填写后安装。": "No version info available; fill in manually then install.",
    "请填写 npm 包名或 GitHub 地址。": "Enter an npm package name or GitHub URL.",
    "找不到真实 dsh CLI，无法安装插件。": "Real dsh CLI not found; cannot install plugin.",
    "插件开关已写入该 profile 自身配置，启动命令无需 --patch。": "Plugin toggles saved into this profile's own config; no --patch needed.",
    "作者/来源": "Author/Source",
    "作者：": "Author: ",
    "叠加 patch 层（取消则命令不含 --patch）": "Apply patch layers (uncheck to omit --patch)",
    "核心服务插件不能禁用（禁用会导致 Web 启动失败）：": "Core service plugin cannot be disabled (disabling breaks Web startup): ",
    "出于保护，以下核心服务插件未禁用：": "Protected: the following core service plugins were not disabled: ",
})

# 核心服务插件：禁用会令 dsh Web 的 theme/layout/uiWorkspace 服务缺失而启动失败。
EN_DICT.update({
    "安装时间": "Installed",
    "模板": "Template",
    "保存为模板": "Save as template",
    "套用模板": "Apply template",
    "删除模板": "Delete template",
    "（无模板）": "(no template)",
    "插件开关模板": "Plugin toggle template",
    "模板名称：": "Template name: ",
    "模板已保存：": "Template saved: ",
    "已套用模板：": "Applied template: ",
    "模板已删除：": "Template deleted: ",
    "没有可套用的模板。": "No template to apply.",
    "没有可删除的模板。": "No template to delete.",
    "请先在插件页选择/扫描插件。": "Select/scan plugins first.",
    "模板保存失败：": "Failed to save template: ",
    "DSH 版本检查中…": "Checking DSH version…",
    "DSH 已是最新版本 %s（点击检查更新）": "DSH is up to date: %s (click to check)",
    "发现 DSH 新版本：%s → %s（点击更新）": "DSH update available: %s → %s (click to update)",
    "DSH 版本检查失败（不影响启动，点击重试）": "DSH version check failed (startup unaffected, click to retry)",
    "打开 DSH 更新页面失败：": "Failed to open DSH update page: ",
    "更新 DSH": "Update DSH",
    "正在检查 DSH 版本…": "Checking DSH version…",
    "正在更新 DSH…": "Updating DSH…",
    "已是最新版本": "Already up to date",
    "DSH 已是最新版本 %s，无需更新。": "DSH is already up to date (%s).",
    "发现 DSH 新版本：%s → %s\n\n是否现在自动更新？（将执行 npm install -g @deepseek-ai/dsh@%s，期间请勿关闭本程序）":
        "DSH update available: %s → %s\n\nUpdate now? (runs npm install -g @deepseek-ai/dsh@%s; do not close this app)",
    "注意：该版本为预发布测试版（alpha/beta/rc），更新前建议备份数据目录。\n\n":
        "Note: this is a pre-release (alpha/beta/rc); back up your data directory before updating.\n\n",
    "DSH 更新成功，当前版本：%s": "DSH updated successfully, current version: %s",
    "DSH 更新失败：": "DSH update failed: ",
    "检测到 %s 个 DSH 进程正在运行。文件可能被占用导致更新失败，建议先关闭 DSH 会话。\n\n仍要现在尝试更新吗？":
        "Detected %s running DSH process(es). Files may be locked and cause the update to fail; closing DSH first is recommended.\n\nTry updating anyway?",
    "DSH 正在运行，文件被占用，更新失败。请先关闭所有 DSH 窗口和后台进程，再点「更新 DSH」重试。":
        "DSH is running and its files are locked. Close all DSH windows and background processes, then click Update DSH to retry.",
    "检测到 %s 个 DSH 进程仍在运行（界面可能已关闭，但后台进程还在）：\n%s\n\n更新需要替换程序文件，请先关闭它们。\n\n【选择】\n是 = 强制结束这些进程并立即更新（推荐）\n否 = 不强制结束，仅尝试更新（可能再报文件占用）\n取消 = 暂不更新\n\n":
        "Detected %s DSH process(es) still running (the UI may be closed but background processes remain):\n%s\n\nUpdating requires replacing program files; close them first.\n\n[Choice]\nYes = force-close these processes and update now (recommended)\nNo = try updating without force-closing (may fail with file lock)\nCancel = do not update now\n\n",
    "以下进程强制关闭失败，更新可能仍会因文件占用失败：\n":
        "Failed to force-close these processes; the update may still fail due to file locks:\n",
    "【更新步骤 / 错误排查】\n": "Update steps / troubleshooting:\n",
    "1. 关闭所有 DSH 窗口与浏览器标签；若后台仍有残留进程，请在「进程管理」页结束，或在任务管理器结束命令行含 dsh/lib/bin.js 的 node.exe。\n":
        "1. Close all DSH windows and browser tabs; if background processes remain, end them on the Processes tab or in Task Manager (node.exe with dsh/lib/bin.js in its command line).\n",
    "2. 在 Windows PowerShell 中执行：\n": "2. Run in Windows PowerShell:\n",
    "3. 若提示 EBUSY / EPERM（文件被占用）：先彻底结束 DSH 进程，或重启电脑后再试；若提示网络超时，请检查网络或换镜像源。\n":
        "3. If EBUSY / EPERM (file locked): end all DSH processes or reboot and retry; if network timeout, check your network or switch registry mirror.\n",
    "4. 完成后重新打开本启动器，右上角会显示最新版本号。":
        "4. Reopen this launcher; the top-right corner will show the latest version.",
    "文件被占用（EBUSY/EPERM），更新没有完成。\n\n可能原因：DSH 后台进程未完全退出、杀毒软件占用文件，或上次更新残留。\n\n":
        "Files are locked (EBUSY/EPERM); update did not complete.\n\nPossible causes: a DSH background process is still running, antivirus is holding files, or leftovers from a previous update.\n\n",
    "npm 更新失败（退出码 %s）：\n\n%s\n\n":
        "npm update failed (exit code %s):\n\n%s\n\n",
    "版本 v4.4（更新步骤与强制关闭、隐藏窗口修复）  ·  作者：毕沧":
        "Version v4.4 (update steps, force-close & hidden window fix)  ·  By Bi Cang",
    "未能查询到 DSH 版本，是否打开官方更新页面手动处理？":
        "Could not query DSH version. Open the official update page?",

    "版本 v4.3（修复 DSH 版本检查，新增一键更新）  ·  作者：毕沧": "Version v4.3 (fixed DSH version check, one-click update)  ·  By Bi Cang",
    "版本 v4.4（更新步骤与强制关闭、隐藏窗口修复）  ·  作者：毕沧": "Version v4.4 (update steps, force-close & hidden window fix)  ·  By Bi Cang",
    " 日志核对 ": " Log Review ",
    "日志源": "Log source",
    "行数": "Lines",
    "刷新": "Refresh",
    "打开文件": "Open file",
    "自动刷新": "Auto refresh",
    "清空显示": "Clear",
    "自定义文件…": "Custom file…",
    "启动器运行日志（PowerShell 输出）": "Launcher run log (PowerShell output)",
    "启动历史（启动器）": "Launch history (launcher)",
    "DSH 启动日志（最新）": "DSH startup log (latest)",
    "DSH 插件日志（opencode-palette 最新）": "DSH plugin log (opencode-palette latest)",
    "DSH 守护日志": "DSH guard log",
    "视觉路由日志": "Vision router log",
    "xdpool 启动日志": "xdpool startup log",
    "（日志文件不存在或尚未生成）": "(Log file missing or not created yet)",
    "读取失败：": "Read failed: ",
    "日志源：": "Log source: ",
    "选择日志文件": "Select log file",
    "重启 DSH": "Restart DSH",
    "重启 DSH (&T)": "Restart DSH (&T)",
    "打开日志": "Open logs",
    "打开日志 (&L)": "Open logs (&L)",
    "将重启所有运行中的 dsh 进程（含其子进程）。继续？": "Restart all running dsh processes (including children). Continue?",
    "已重启所有 dsh 进程。": "All dsh processes restarted.",
    "日志核对提示：勾选“用可见 PowerShell 窗口启动”后，该窗口的输出会同步写入启动器运行日志。": "Tip: when launching with a visible PowerShell window, its output is also written to the launcher run log.",
})

EN_DICT.update({
    "检查更新": "Check updates",
    "更新": "Check",
    "启动 DSH": "Start DSH",
    "重启 DSH": "Restart DSH",
    "更新 DSH": "Update DSH",
    "DSH 版本检查中…": "Checking DSH version…",
    "正在检查 DSH 版本…": "Checking DSH versions…",
    "本机版本": "Installed",
    "版本未知": "Version unknown",
    "开机启动（登录 Windows 后仅系统托盘常驻，无需管理员）": "Autostart (tray only at logon, no admin needed)",
    "提示：启用后桌面与任务栏不显示窗口，仅在通知区域留存托盘图标；双击托盘图标可唤出界面。后台 dsh 不弹控制台、不自动打开浏览器。改了预设后请重新点一次“启用”以刷新。": "Tip: No desktop or taskbar window; only a tray icon stays in the notification area. Double-click the tray icon to open the GUI. DSH runs silently in the background without a console or browser. Re-click Enable after editing a preset.",
    "开机托盘自启：已启用": "Tray autostart: Enabled",
    "开机托盘自启：未启用": "Tray autostart: Disabled",
    "开机托盘启动": "Tray startup",
    "仅系统托盘常驻，后台启动 DSH Web": "Tray icon only; starting DSH Web in background",
    "未在 PATH 中找到 dsh 命令": "dsh command not found in PATH",
    " 已占用，自动换空闲端口": " in use, switching to a free port",
    "以下 patch 未找到：": "Missing patches: ",
    "发布时间": "Released",
    "通道": "Channel",
    "版本": "Version",
    "选择要更新的通道": "Choose a channel to install",
    "更新到所选版本": "Update to selected",
    "刷新版本": "Refresh",
    "已安装": "Installed",
    "可更新": "Update available",
    "已是最新": "Up to date",
    "无此通道": "No release",
    "未知时间": "Unknown time",
    "今天": "today",
    "昨天": "yesterday",
    "%d 天前": "%d days ago",
    "运行中": "Running",
    "已停止": "Stopped",
    "启动中": "Starting",
    "停止中": "Stopping",
    "终止进程失败：": "Failed to terminate process: ",
    "已终止进程及子进程（PID %s）": "Terminated process and children (PID %s)",
    "进程不存在或已退出（PID %s）": "Process does not exist or already exited (PID %s)",
    "没有权限终止该进程（PID %s），请检查权限或安全软件": "No permission to terminate process (PID %s); check privileges or security software",
    "退出码": "Exit code",
    "重启失败：": "Restart failed: ",
    "运行输出": "Command Output",
    "清空": "Clear",
    "复制": "Copy",
    "跟随日志": "Follow log",
    "展开/收起": "Expand / Collapse",
    "展开": "Expand",
    "收起": "Collapse",
    "打开运行日志": "Open run log",
    "等待指令…": "Waiting for commands…",
    "重启 DSH": "Restart DSH",
    "选预设 · 管插件 · 查版本 · 一键启动": "Presets · Plugins · Versions · Launch",
    "开机启动与服务": "Start-on-login & Service",
    "编辑预设文件": "Edit Config Files",
    "运行输出 · 实时指令与结果": "Run output · live commands and results",
    "（所有按钮执行结果都会显示在此）": "(All command results appear here)",
    "后台 DSH 进程 echo 记录": "Background DSH echo",
    "记录后台 dsh 进程输出（echo 到本页）": "Echo background dsh output to this tab",
    "所有配置文件（点击二级选项卡切换编辑）": "All config files (click a sub-tab to edit)",
    "保存": "Save",
    "重载": "Reload",
    "打开所在目录": "Open folder",
    "复制路径": "Copy path",
    "配置文件已保存：": "Config file saved: ",
    "保存配置文件失败：\n": "Failed to save config file:\n",
    "读取配置文件失败：": "Failed to read config file: ",
    "没有找到可编辑的配置文件。": "No editable config files found.",
    "重启 DSH 进程": "Restart DSH process",
    "重启会先强制停止当前选中的 dsh 进程（含子进程），再按原命令行重新启动。继续？":
        "Restart force-stops the selected dsh process (and children) and relaunches it. Continue?",
    "未找到运行中的 dsh 进程，请先点“启动 DSH Web”。":
        "No running dsh process found; click \"Launch DSH Web\" first.",
    "已重启 dsh 进程（PID %s）。": "Restarted dsh process (PID %s).",
    "重启 dsh 进程失败：": "Failed to restart dsh process: ",
    "后台 dsh 输出已开始回显。": "Background dsh output echo enabled.",
    "后台 dsh 输出回显已关闭。": "Background dsh output echo disabled.",
    "开始安装…": "Starting install…",
    "已复制到剪贴板。": "Copied to clipboard.",
    "未找到 npm.cmd": "npm.cmd not found",
    "开始更新": "Update started",
    "更新完成": "Update finished",
    "更新失败": "Update failed",
    "更新将执行：": "Command to run: ",
    "更新期间请勿关闭本程序。": "Do not close this launcher while updating.",
    "当前已有 %s 个 DSH 进程在运行，更新前需要结束它们。": "%s DSH process(es) are running and must be stopped before updating.",
    "是 = 强制结束并更新；否 = 仅尝试更新；取消 = 不更新": "Yes = force stop & update; No = try anyway; Cancel = abort",
    "更新完成，当前版本：%s": "Update finished, installed version: %s",
    "DSH 更新失败：": "DSH update failed: ",
    "版本检查失败（不影响启动，点击重试）": "Version check failed (startup unaffected; click to retry)",
    "发现 DSH 新版本：%s → %s（点击更新）": "DSH update available: %s → %s (click to update)",
    "DSH 已是最新版本 %s（点击查看通道）": "DSH is up to date (%s) — click to view channels",
    "运行输出窗口实时显示启动器执行的指令与 DSH 启动日志。": "This panel shows live launcher commands and DSH startup output.",
    "检查 DSH 更新": "Check DSH Updates",
    "选择要更新的通道": "Choose a release channel to install",
    "本机版本：%s": "Installed version: %s",
    "本机版本未知（不影响启动）": "Installed version unknown (startup unaffected)",
    "已是当前版本": "Current",
    "旧版本": "Older",
    "刷新版本": "Refresh versions",
    "该通道暂无可用版本或版本检查失败，请点“刷新版本”重试。": "No version available for this channel or check failed. Click 'Refresh versions' to retry.",
    "注意：所选版本低于本机版本，更新将降级/切换通道。": "Note: selected version is older than the installed one; this will downgrade / switch channel.",
    "当前已有 %s 个 DSH 进程在运行，更新前需要结束它们：\n%s\n\n是 = 强制结束并更新；否 = 仅尝试更新；取消 = 不更新\n\n": "%s DSH process(es) are running and must be stopped before updating:\n%s\n\nYes = force stop & update; No = try anyway; Cancel = abort\n\n",
    "开始更新": "Update started",
    "更新完成": "Update finished",
    "正在检查三通道…": "Checking latest / next / alpha…",
    "DSH 更新成功，当前版本：%s": "DSH updated successfully. Installed version: %s",
    "版本": "Version",
    "发布时间": "Released",
    "共 %d 个运行中进程": "%d running process(es)",
    "开始刷新…": "Refreshing…",
    "重启选中进程…": "Restarting selected process…",
    "强制停止选中…": "Stopping selected process…",
    "已启用": "Enabled",
    "已关闭": "Disabled",
    "安装成功": "Installed",
    "卸载成功": "Removed",
    "操作成功": "Done",
    "开始…": "Starting…",
    "选预设 · 管插件 · 查版本 · 一键启动": "Presets · Plugins · Versions · One-click launch",
    "DSH 版本与更新通道": "DSH Version & Release Channels",
    "发布时间以 npm 为准；点击下方按钮直接安装对应通道，无需多次弹窗。": "Release times come from npm; click a channel's button to install directly.",
    "待查询": "Pending",
    "更新到此版本": "Install this version",
    "发布时间：%s": "Released: %s",
    "暂无版本": "No version",
    "该通道暂无可用版本，请先点击「检查更新」。": "No version for this channel yet. Click 'Check updates' first.",
    "发现新版本：%s（点击下方卡片更新）": "New version found: %s (click a card below to install)",
    "已是最新版本：%s": "Already up to date: %s",
    "常用命令": "Commands",
    "搜索命令：": "Search:",
    "重置搜索": "Reset",
    "含 <包名> 等占位符的命令仅支持复制后自行修改。": "Commands with <placeholders> can only be copied and edited manually.",
    "分类": "Category",
    "命令": "Command",
    "说明": "Description",
    "复制选中命令": "Copy selected",
    "在下方运行输出中执行": "Run in output panel",
    "请先选中一条命令。": "Select a command first.",
    "复制失败": "Copy failed",
    "该命令含占位符，请复制后替换再手动执行。": "This command contains placeholders; copy and edit it first.",
    "执行安装命令会更新 DSH 本体，运行中 DSH 进程需先结束。确定继续？": "This installs a new DSH version and will close running DSH processes. Continue?",
    "运行输出 · 实时指令与结果": "Command Output · Live commands & results",
    "（所有按钮执行结果都会显示在此）": "(results of all actions appear here)",
    "确认安装 DSH 版本 %s（通道：%s）？\n\n运行中 DSH 进程会占用安装文件，更新时会自动结束它们；更新完成后请重新启动 DSH Web 以加载新版本。\n\n更新期间请勿关闭本启动器。":
        "Install DSH version %s (channel: %s)?\n\nRunning DSH processes lock install files and will be closed automatically; restart DSH Web after updating.\n\nKeep this launcher open during the update.",
    "DSH 更新成功，当前版本：%s\n\n运行中的 DSH Web 已结束，请重新启动后使用。":
        "DSH updated successfully: %s\n\nRunning DSH Web processes were closed; please restart DSH Web.",
    "文件仍被占用（EBUSY/EPERM），更新没有完成。\n\n可能原因：DSH 后台进程未完全退出、杀毒软件占用文件，或上次更新残留。\n请在任务管理器结束所有 dsh / node 相关进程后重试，或重启电脑后再更新。\n\n":
        "Files are still locked (EBUSY/EPERM); update did not finish.\nClose all dsh/node processes in Task Manager or restart your PC, then try again.\n\n",
    "已结束 %s 个 DSH 进程，更新后需重新启动 DSH Web": "Closed %s DSH process(es); restart DSH Web after updating",
    "结束 DSH 进程以释放文件占用": "Closing DSH processes to release file locks",
    "文件被占用，正在释放占用后重试…": "Files locked; releasing locks and retrying…",
})

CORE_PLUGIN_IDS = {"ui-theme", "ui-layout", "ui-workspace", "ui-renderer",
                   "ui-cordis", "workspace-controller", "ui-settings-general",
                   "ui-settings", "ui-sidebar", "sidebar"}


def is_core_plugin(pid: str) -> bool:
    return pid in CORE_PLUGIN_IDS


def T(text: str) -> str:
    """Translate a display string. Chinese keys are identity in zh mode."""
    if LANG == "en":
        return EN_DICT.get(text, text)
    return text

def set_language(lang: str) -> None:
    """Switch interface language and persist to settings.json."""
    global LANG, APP_TITLE
    LANG = "en" if lang == "en" else "zh"
    APP_TITLE = T("DSH Web 配置启动器")
    s = load_settings()
    s["language"] = LANG
    save_settings(s)

# 逻辑键（中文，参与比较）与界面显示文本的双向映射。
# 下拉框在英文模式下显示英文，但内部变量仍保存中文键，保证筛选/排序判断不变。
_KEY_EN = {
    "全部": "All", "仅启用": "Enabled only", "仅禁用": "Disabled only",
    "来源包": "Package", "来源": "Source", "状态": "Status", "ID": "ID",
    "自定义": "Custom", "用户 patch": "User patch", "bundle": "bundle",
    "系统自带": "Built-in",
}
_KEY_EN_REV = {v: k for k, v in _KEY_EN.items()}

def disp_key(key: str) -> str:
    """按当前语言把逻辑键转成界面显示文本。"""
    return _KEY_EN.get(key, key) if LANG == "en" else key

def key_from_disp(disp: str) -> str:
    """把界面显示文本还原为逻辑键（中文）。"""
    return _KEY_EN_REV.get(disp, disp) if LANG == "en" else disp

STATUS_KEYS = ["全部", "仅启用", "仅禁用"]
SORT_KEYS = ["ID", "来源包", "来源", "状态"]

def disp_options(keys) -> list:
    return [disp_key(k) for k in keys]


# ----------------------------- 四层配置快照 -----------------------------
# dsh 的配置树从空根按四层叠加（优先级低→高）：
#   ① Bundle 层：profile 的 dsh.profile.bundles 中各 bundle 自带的 patch
#   ② Profile 层：<profile>/cordis.patch.yml（用户对该 profile 的定制）
#   ③ Home 层：  $DSH_HOME/cordis.patch.yml（机器级，覆盖所有 profile）
#   ④ Patch 层： 命令行 --patch 覆盖层（本次启动的临时/长期覆盖，优先级最高）
# 这里把「从哪一层开始设置」实现为：用 `dsh --dump-*` 抓取该层为止的“累积快照”，
# 原样存到 configs/ 作为 --patch 覆盖层。这样新预设以选定层的配置为基础，
# 之后在 dsh Web UI 里的改动只作用于这个独立实例，不写回 web 默认 profile。
LAYER_KEYS = ["bundle", "profile", "home", "patch"]
LAYER_EN = {"bundle": "Bundle", "profile": "Profile", "home": "Home", "patch": "Patch"}
LAYER_ZH = {"bundle": "Bundle（插件自带）", "profile": "Profile（用户配置）",
            "home": "Home（机器级）", "patch": "Patch（覆盖层）"}

def layer_display(key: str) -> str:
    """按当前语言返回层的显示名。"""
    if LANG == "en":
        return LAYER_EN.get(key, key)
    return LAYER_ZH.get(key, key)

def _parse_dump_to_patch(text: str) -> str:
    """把 dsh --dump-config 输出清理成可作为 --patch 叠加的文件内容。

    dump 的输出是分层的 YAML 条目（每层用 `# == <来源>` 注释分隔），条目本身
    形如 `- id: ...` / `  config: ...`，与 patch 格式一致；保留 `!!js` 标签
    （dsh 的 loader 能识别）。这里仅去掉重复的层注释标题，保留全部条目。
    """
    out = []
    for line in text.splitlines():
        if line.startswith("# == "):
            continue
        out.append(line)
    return "\n".join(out).strip() + "\n"


def _run_dsh_capture(cmd: List[str], timeout: int = 90) -> Any:
    """执行 dsh --dump-* 抓取配置，并把命令与耗时写入运行输出窗口。"""
    t0 = time.monotonic()
    label = " ".join(cmd)
    try:
        proc = subprocess.run(cmd, cwd=HERE, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout,
                              creationflags=NO_WINDOW)
        ms = int((time.monotonic() - t0) * 1000)
        if proc.returncode == 0 and (proc.stdout or "").strip():
            trace_cmd(label, f"完成（{ms}ms，{len(proc.stdout.splitlines())} 行）", "ok")
        else:
            trace_cmd(label, f"异常（{ms}ms，退出码 {proc.returncode}）："
                      + _clean_text(proc.stderr or "", 300), "warn")
        return proc
    except Exception as exc:  # noqa: BLE001
        trace_cmd(label, str(exc), "err")
        raise


def dump_layer_snapshot(profile: str, layer: str) -> Tuple[str, str]:
    """抓取从起始层开始的累积配置快照，返回 (patch文本, 使用的命令行)。

    layer:
      bundle  -> --dump-default-config （仅 Bundle 层，无用户/home/--patch）
      profile -> --dump-config         （Bundle + Profile 层）
      home    -> --dump-config         （Bundle + Profile + Home 层）
      patch   -> --dump-config         （以当前 Profile 现状为起点，抓成真实快照挂 --patch）
    """
    dsh_exe, _ = find_dsh()
    if not dsh_exe:
        raise RuntimeError(T("未在 PATH 中找到 dsh 命令。"))
    flag = "--dump-default-config" if layer == "bundle" else "--dump-config"
    cmd = [dsh_exe, "--profile", profile, flag]
    proc = _run_dsh_capture(cmd, timeout=90)
    # dsh 的 patch 警告走 stderr，不影响 dump 内容；仅当 stdout 为空才报错。
    if not proc.stdout or not proc.stdout.strip():
        raise RuntimeError((proc.stderr or "").strip()[-500:] or T("无法读取配置快照。"))
    return _parse_dump_to_patch(proc.stdout), subprocess.list2cmdline(cmd)

def save_layer_snapshot(name: str, profile: str, layer: str) -> str:
    """把选定层的快照存到 configs/，返回相对 HERE 的路径。"""
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name).strip("_") or "config"
    path = os.path.join(PATCH_DIR, safe + ".yml")
    text, cmdline = dump_layer_snapshot(profile, layer)
    comment = (
        T("# 由 DSH Web 配置启动器生成的四层配置快照\n")
        + f"{T('# 起始层：')}{LAYER_ZH.get(layer, layer)}{T('    来源 Profile：')}{profile}\n"
        + f"{T('# 生成命令：')}{cmdline}\n"
        + f"{T('# 生成时间：')}{datetime.now():%Y-%m-%d %H:%M:%S}\n"
        + T("# 说明：本文件作为 --patch 覆盖层叠加；在 dsh Web UI 的改动只影响本实例，不写回 web 默认配置。\n")
    )
    # 去掉快照里已有的注释头，保留条目
    body = "\n".join(ln for ln in text.splitlines() if not ln.startswith("#"))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(comment + "\n" + body.strip() + "\n")
    return os.path.relpath(path, HERE)

def split_dump_layers(text: str, profile: str) -> Dict[str, str]:
    """把 --dump-config 输出按 dsh 四层来源拆成 {bundle,profile,home,patch} 四段。
    层注释 `# == X` 无 patched by → bundle；`patched by <profile>/cordis.patch.yml`
    → profile；`patched by $DSH_HOME/cordis.patch.yml` → home；其余 bundle 互 patch → bundle。
    """
    buckets: Dict[str, List[str]] = {k: [] for k in LAYER_KEYS}
    cur = "bundle"
    prof_yml = os.path.normcase(os.path.join(DSH_HOME, "profiles", profile, "cordis.patch.yml"))
    home_yml = os.path.normcase(os.path.join(DSH_HOME, "cordis.patch.yml"))
    for line in text.splitlines():
        if line.startswith("# == "):
            m = re.search(r"patched by\s+(.+?)\s*$", line)
            if not m:
                cur = "bundle"
            else:
                src = os.path.normcase(m.group(1).strip())
                if src == home_yml:
                    cur = "home"
                elif src == prof_yml or ("cordis.patch.yml" in src and "profiles" in src):
                    cur = "profile"
                else:
                    cur = "bundle"
            continue
        buckets[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in buckets.items()}


def save_layer_snapshots(name: str, profile: str, layer: str) -> List[str]:
    """按起始层生成 dsh 四层独立快照文件，返回相对 HERE 的路径列表。
    起始层决定叠加到哪一层：bundle→[bundle]；profile→[bundle,profile]；
    home→[bundle,profile,home]；patch→四层全挂。空层自动跳过。
    每个文件只含对应层的条目，用多个 --patch 按 argv 顺序叠加（优先级递增）。
    """
    if layer not in LAYER_KEYS:
        layer = "patch"
    dsh_exe, _ = find_dsh()
    if not dsh_exe:
        raise RuntimeError(T("未在 PATH 中找到 dsh 命令。"))
    cmd = [dsh_exe, "--profile", profile, "--dump-config"]
    proc = _run_dsh_capture(cmd, timeout=90)
    text = proc.stdout or ""
    if not text.strip():
        raise RuntimeError((proc.stderr or "").strip()[-500:] or T("无法读取配置快照。"))
    layers = split_dump_layers(text, profile)
    order = LAYER_KEYS[:LAYER_KEYS.index(layer) + 1]
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name).strip("_") or "config"
    out: List[str] = []
    cmdline = subprocess.list2cmdline(cmd)
    for lk in order:
        body = layers.get(lk, "")
        if not body.strip():
            continue
        path = os.path.join(PATCH_DIR, safe + "_" + lk + ".yml")
        comment = (
            T("# 由 DSH Web 配置启动器生成的四层配置快照\n")
            + f"{T('# 起始层：')}{LAYER_ZH.get(layer, layer)}{T('    本文件层：')}{LAYER_ZH.get(lk, lk)}{T('    来源 Profile：')}{profile}\n"
            + f"{T('# 生成命令：')}{cmdline}\n"
            + f"{T('# 生成时间：')}{datetime.now():%Y-%m-%d %H:%M:%S}\n"
            + T("# 说明：本文件仅含该层条目，与其它层文件以多个 --patch 依次叠加；在 dsh Web UI 的改动只影响本实例。\n")
        )
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(comment + "\n" + body + "\n")
        out.append(os.path.relpath(path, HERE))
    return out
SHIPPED_PROFILE_NAMES = {"web", "acp", "headless", "sdk", "sdk-minimal", "desktop"}
PROFILE_TEMPLATE_NAMES = ["web", "acp", "headless", "sdk", "sdk-minimal"]

LAYER_HELP_ZH = (
    "Bundle（插件自带）：各插件包自带的默认配置，最底层，不可直接改。\n"
    "Profile（用户配置）：当前 Profile 的 cordis.patch.yml，你在 dsh 网页里改的长期设置主要存这里。\n"
    "Home（机器级）：$DSH_HOME/cordis.patch.yml，对本机所有 Profile 生效，优先级更高。\n"
    "Patch（覆盖层）：以当前 Profile 现状为起点抓成快照，最灵活，等同于“从我现在这套配置开始改”。\n"
    "影响：四层都会把对应配置抓成快照存到 configs/ 并作为 --patch 叠加到启动命令；快照里的插件即为该预设可见的插件。"
)
LAYER_HELP_EN = (
    "Bundle (shipped): default config shipped inside each plugin package; the lowest layer, read-only.\n"
    "Profile (user): the current Profile's cordis.patch.yml; most long-term settings you change in the dsh web UI live here.\n"
    "Home (machine): $DSH_HOME/cordis.patch.yml; applies to every Profile on this machine and has higher priority.\n"
    "Patch (overlay): captures the current Profile as-is; most flexible, like 'start from my current setup'.\n"
    "Effect: all four layers capture config into configs/ and add it as a --patch overlay; plugins in the snapshot are the ones visible to this preset."
)

def layer_help() -> str:
    return LAYER_HELP_EN if LANG == "en" else LAYER_HELP_ZH

def _clone_profile_bundles(src_profile: str, dst_dir: str) -> bool:
    """把来源 profile 的 bundle 列表复制到新 profile 的 package.json。

    dsh 的 --from-default-profile web 只给 2 个基础 bundle（dsh-base + dsh-web-app），
    并不包含用户在 web 里已安装的插件。若来源 profile 真实存在，则克隆它的完整
    bundle 列表，使新 profile 直接继承用户已装插件（首启自动安装，可选择开关）。
    """
    try:
        src_pkg = os.path.join(DSH_HOME, "profiles", src_profile, "package.json")
        dst_pkg = os.path.join(dst_dir, "package.json")
        if not os.path.isfile(src_pkg) or not os.path.isfile(dst_pkg):
            return False
        with open(src_pkg, "r", encoding="utf-8") as f:
            src = json.load(f)
        with open(dst_pkg, "r", encoding="utf-8") as f:
            dst = json.load(f)
        bundles = src.get("dsh", {}).get("profile", {}).get("bundles")
        if bundles is None:
            bundles = src.get("dsh.profile.bundles")
        if not bundles:
            return False
        if "dsh" in dst and isinstance(dst["dsh"], dict) and "profile" in dst["dsh"]:
            dst["dsh"]["profile"]["bundles"] = bundles
        else:
            dst["dsh.profile.bundles"] = bundles
        with open(dst_pkg, "w", encoding="utf-8") as f:
            json.dump(dst, f, ensure_ascii=False, indent=2)
        return True
    except Exception:  # noqa: BLE001
        return False


def _clone_profile_dependencies(src_profile: str, dst_dir: str) -> bool:
    """把来源 profile 的 dependencies 声明克隆到独立 profile 的 package.json。

    dsh 插件管理器按 package.json 的 dependencies 判断“已安装插件”，而
    --from-default-profile 只克隆 bundle 列表、不写 dependencies，导致独立
    profile 在 dsh Web UI 插件页看不到用户插件，也无法开关。这里把来源的
    dependencies 原样克隆过来；node_modules 已由 junction 共享，不会重复安装。
    """
    try:
        src_pkg = os.path.join(DSH_HOME, "profiles", src_profile, "package.json")
        dst_pkg = os.path.join(dst_dir, "package.json")
        if not os.path.isfile(src_pkg) or not os.path.isfile(dst_pkg):
            return False
        with open(src_pkg, "r", encoding="utf-8") as f:
            src = json.load(f)
        with open(dst_pkg, "r", encoding="utf-8") as f:
            dst = json.load(f)
        deps = src.get("dependencies")
        if not isinstance(deps, dict) or not deps:
            return False
        if dst.get("dependencies") == deps:
            return False
        dst["dependencies"] = deps
        with open(dst_pkg, "w", encoding="utf-8") as f:
            json.dump(dst, f, ensure_ascii=False, indent=2)
        return True
    except Exception:  # noqa: BLE001
        return False


def _is_reparse_point(path: str) -> bool:
    """判断路径是否为 Windows 重新解析点（junction / symlink）。"""
    try:
        if os.name != "nt":
            return os.path.islink(path)
        attrs = ctypes.windll.kernel32.GetFileAttributesW(ctypes.c_wchar_p(path))
        return attrs != -1 and bool(attrs & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    except Exception:  # noqa: BLE001
        return False


def _copy_profile_node_modules(src_profile: str, dst_dir: str) -> bool:
    """物理复制来源 profile 的 node_modules 到独立 profile（不再用 junction）。

    ⚠️ 隔离关键：junction 让独立 profile 与 web 指向同一物理目录，任何在独立
    profile 里的插件安装/卸载/更新都会直接改写 web 的 node_modules，污染默认
    web 实例。为保证 web 稳定，这里改为真实复制——每个独立 profile 拥有自己的
    node_modules 副本，插件改动只落在本 profile 内，与 web 互不影响。
    旧版已经建了 junction 的，先 os.rmdir 摘掉链接（不删目标内容）再复制实体。
    失败（无来源、无权限、空间不足）时静默返回 False，不影响 profile 创建。
    """
    try:
        src_nm = os.path.join(DSH_HOME, "profiles", src_profile, "node_modules")
        dst_nm = os.path.join(dst_dir, "node_modules")
        if not os.path.isdir(src_nm):
            return False
        if _is_reparse_point(dst_nm):
            # 旧 junction：只摘链接，绝不删目标（web）里的文件
            os.rmdir(dst_nm)
        if os.path.exists(dst_nm):
            return False
        shutil.copytree(src_nm, dst_nm, symlinks=False)
        return os.path.isdir(dst_nm) and not _is_reparse_point(dst_nm)
    except Exception:  # noqa: BLE001
        return False


# 兼容旧调用点：名字保留，实现已改为物理复制。
_link_profile_node_modules = _copy_profile_node_modules


def ensure_profile_plugin_access(profile: str) -> bool:
    """启动前确保独立 profile 能加载已装插件。

    对「本启动器创建、克隆了 web bundle 列表」的独立 profile：若它没有
    node_modules，dsh 会把全部 bundle 判为 cannot resolve 并跳过，导致插件不可见。
    此时从 web 物理复制一份 node_modules 给它（独立副本，与 web 隔离，插件改动
    不会污染 web）。若发现旧版留下的 junction，先摘链接再换成实体副本。
    系统内置 profile（web/desktop/rescue/acp/sdk…）一律不碰。
    """
    low = (profile or "").strip().lower()
    if not low or low in SHIPPED_PROFILE_NAMES or low == "rescue":
        return False
    pd = os.path.join(DSH_HOME, "profiles", profile)
    nm = os.path.join(pd, "node_modules")
    if not os.path.isdir(pd):
        return False
    # 只处理含 package.json 且确实克隆了 bundle 的独立 profile
    if not os.path.isfile(os.path.join(pd, "package.json")):
        return False
    # 旧版新建的独立 profile 没有 dependencies 声明 → dsh UI 插件页看不到插件，补克隆。
    _clone_profile_dependencies("web", pd)
    # 旧版留下的 junction：换成实体副本，避免插件改动污染 web。
    if _is_reparse_point(nm):
        return _copy_profile_node_modules("web", pd)
    if os.path.exists(nm):
        return False
    return _copy_profile_node_modules("web", pd)


def create_isolated_profile(name: str, template: str) -> Tuple[bool, str]:
    """用 --from-default-profile 一次性创建独立 Profile；绝不覆盖已存在目录。"""
    name = (name or "").strip()
    if not name:
        return False, T("请填写新 Profile 名称。")
    if name.lower() in SHIPPED_PROFILE_NAMES:
        return False, T("该名称与内置 profile 冲突，请换一个。")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        return False, T("Profile 名只能包含字母、数字、下划线和连字符。")
    profile_dir = os.path.join(DSH_HOME, "profiles", name)
    if os.path.isdir(profile_dir):
        return False, T("该 Profile 已存在，为避免覆盖已有配置，请换一个名称。")
    dsh_exe, _ = find_dsh()
    if not dsh_exe:
        return False, T("未在 PATH 中找到 dsh 命令。")
    cmd = [dsh_exe, "--profile", name, "--from-default-profile", template or "web", "--dump-config"]
    try:
        proc = subprocess.run(cmd, cwd=HERE, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=90,
                              creationflags=NO_WINDOW)
    except Exception as exc:  # noqa: BLE001
        return False, f"{T('创建独立 Profile 失败：\n')}{exc}"
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or T("创建独立 Profile 失败。")).strip()[-500:]
    if not os.path.isfile(os.path.join(profile_dir, "package.json")):
        return False, T("Profile 创建后未找到 package.json。")
    # 打上“本启动器创建”标记，便于日后识别/清理（删除时仅保护内置 profile）。
    try:
        with open(os.path.join(profile_dir, "dsh-launcher-created.json"), "w", encoding="utf-8") as mh:
            json.dump({"createdBy": "DSH Web 配置启动器", "createdAt": datetime.now().isoformat()},
                      mh, ensure_ascii=False, indent=2)
    except Exception:  # noqa: BLE001
        pass
    # 继承来源 profile（如 web）当前已安装的插件：克隆其 bundle 列表与 dependencies 声明。
    _clone_profile_bundles(template or "web", profile_dir)
    _clone_profile_dependencies(template or "web", profile_dir)
    # 物理复制来源 profile 的已装插件：否则克隆的 bundle 会因缺少依赖被 dsh
    # 全部跳过（cannot resolve profile bundle）。用独立副本而非 junction，确保
    # 新实例里的插件安装/卸载不会污染 web 默认实例。
    _copy_profile_node_modules(template or "web", profile_dir)
    return True, ""


def delete_isolated_profile(name: str) -> Tuple[bool, str]:
    """删除独立 Profile 目录；系统内置 profile 一律拒绝，避免误伤。"""
    name = (name or "").strip()
    if not name:
        return True, ""
    low = name.lower()
    if low in SHIPPED_PROFILE_NAMES or low == "rescue":
        return False, T("系统内置 profile 不允许删除。")
    pdir = os.path.join(DSH_HOME, "profiles", name)
    if not os.path.isdir(pdir):
        return True, ""
    try:
        shutil.rmtree(pdir)
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def config_layer_of(path: str) -> str:
    """从配置文件头部注释判断其起始层（bundle/profile/home/patch）。"""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            head = "".join(fh.readline() for _ in range(8))
    except Exception:  # noqa: BLE001
        return "patch"
    for key, zh in LAYER_ZH.items():
        if zh in head:
            return key
    return "patch"



def is_independent_profile(profile_name: str) -> bool:
    """是否为本启动器创建、可安全写入自身 cordis.patch.yml 的独立 profile。"""
    name = (profile_name or "").strip()
    if not name or name.lower() in SHIPPED_PROFILE_NAMES or name.lower() == "rescue":
        return False
    pdir = os.path.join(DSH_HOME, "profiles", name)
    return os.path.isfile(os.path.join(pdir, "dsh-launcher-created.json"))


def save_plugins_to_profile(profile_name: str,
                            changes: Dict[str, Tuple[bool, str]],
                            allow_builtin: bool = False) -> Tuple[int, str]:
    """把插件开关增量合并进独立 profile 自身的 cordis.patch.yml。

    changes: {plugin_id: (enabled, package_name)}。只写状态真正变化的条目，
    并在保留原有 config/注释的前提下修改或追加 disabled 行。
    返回 (写入条数, 错误信息)；非独立 profile 直接返回 (0, 提示)。
    """
    if not allow_builtin and not is_independent_profile(profile_name):
        return 0, T("仅独立 profile（非 web/desktop 等内置）支持直接写入 profile 配置。")
    if not changes:
        return 0, ""
    pdir = os.path.join(DSH_HOME, "profiles", profile_name)
    path = os.path.join(pdir, "cordis.patch.yml")
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8-sig") as fh:
                lines = fh.read().replace("\r\n", "\n").split("\n")
        else:
            lines = [
                "# Your patch layer for this dsh profile, applied after every bundle layer:",
                "# a top-level YAML array of loader patch entries (id-targeted config",
                "# overrides, disables, and insert lists; `!!js` expressions allowed).",
            ]
        # dsh 初始化 profile 时会写入一行 "[]" 空数组占位；如果在其后追加
        # "- id:" 条目，就形成非法 YAML（完整文档 "[]" 后不能再接数组条目），
        # 导致 dsh 启动报 "end of the stream or a document separator is expected"。
        # 这里在建立行索引之前统一移除该占位行，保证写回的是合法顶层数组。
        lines = [ln for ln in lines if ln.strip() != "[]"]
        # 建立顶层条目块索引
        starts = []
        for i, line in enumerate(lines):
            if line.startswith("- id:"):
                pid = line[5:].strip().strip("'\"")
                starts.append((i, pid))
        blocks = {}
        for j, (idx, pid) in enumerate(starts):
            end = starts[j + 1][0] if j + 1 < len(starts) else len(lines)
            blocks[pid] = (idx, end)

        edits = []   # (start, end, replacement lines)
        appends = []
        for pid, (enabled, package) in changes.items():
            disabled_line = "  disabled: " + ("false" if enabled else "true")
            if pid in blocks:
                s, e = blocks[pid]
                found = False
                for k in range(s + 1, e):
                    if re.match(r"^  disabled:\s*", lines[k]):
                        edits.append((k, k + 1, [disabled_line]))
                        found = True
                        break
                if not found:
                    edits.append((s + 1, s + 1, [disabled_line]))
            else:
                appends.append("- id: " + pid)
                if package:
                    appends.append("  name: " + json.dumps(package, ensure_ascii=False))
                appends.append(disabled_line)

        for s, e, repl in sorted(edits, key=lambda x: x[0], reverse=True):
            lines[s:e] = repl
        if appends:
            while lines and not lines[-1].strip():
                lines.pop()
            lines.extend(appends)
        os.makedirs(pdir, exist_ok=True)
        if allow_builtin and os.path.isfile(path):
            try:
                shutil.copyfile(path, path + ".launcher-bak")
            except Exception:  # noqa: BLE001
                pass
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("\n".join(lines) + "\n")
        return len(changes), ""
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc)


APP_TITLE = T("DSH Web 配置启动器")
HERE = os.path.dirname(os.path.abspath(__file__))
# dsh 的对话会话按「启动时的 cwd」分目录存放（~/.dsh/sessions/<cwd编码>）。
# 启动器若用自身子目录作 cwd，就看不到桌面版 web 在上级目录产生的会话。
# 因此统一用上级目录作为 dsh 进程的工作目录，使两种启动方式共享同一会话库。
LAUNCH_CWD = os.path.dirname(HERE)
PRESETS_FILE = os.path.join(HERE, "presets.json")
PLUGIN_META_FILE = os.path.join(HERE, "plugin-meta.json")
DSH_HOME = os.environ.get("DSH_HOME", os.path.join(os.path.expanduser("~"), ".dsh"))
PATCH_DIR = os.path.join(HERE, "configs")  # 用户自定义 patch 长期存放目录


# ----------------------------- 数据模型 -----------------------------
@dataclass
class Preset:
    name: str
    description: str = ""
    profile: str = "web"
    patches: List[str] = field(default_factory=list)
    # 多实例支持：端口（""/"auto"/数字）与是否自动打开浏览器。
    # port="" 用 dsh 默认端口；"auto" 让 OS 分配空闲端口；数字为固定端口。
    port: str = ""
    no_open: bool = False
    # 是否用可见的 PowerShell 窗口启动（窗口保持打开，便于查看日志/手动关闭）。
    show_console: bool = False
    # 四层配置的起始层：bundle/profile/home/patch。patch 表示不预置快照，
    # 其余层在新建预设时抓取累积快照存到 configs/ 作为 --patch 覆盖层。
    base_layer: str = "patch"
    # 是否把 patches 叠加为 --patch（取消后命令等同 `dsh --profile X`）
    use_patches: bool = True


@dataclass
class ProfileInfo:
    name: str
    bundles: List[str] = field(default_factory=list)


@dataclass
class PluginInfo:
    pid: str                       # cordis 插件 id
    package: str = ""              # npm 包名
    description: str = ""          # 插件描述
    homepage: str = ""             # 发布页 / README
    enabled: bool = True           # 当前预设下是否启用
    source: str = ""               # 来源：bundle / 用户 patch / 自定义
    version: str = ""              # 本地已安装版本（来自包 package.json）
    latest_version: str = ""       # dsh-market 发现缓存里的最新版本（可能为空/过期）
    display_name: str = ""         # 中文显示名（来自 locale/zh.json 的 meta.title）
    author: str = ""               # 作者 / 来源（来自 package.json 的 author）
    install_time: str = ""         # 安装日期（来自 dsh-market state.json installTimes）


# ----------------------------- 通用工具 -----------------------------
def patch_ref_display(raw: str) -> str:
    base = os.path.basename(raw.rstrip("/\\"))
    return base if base else raw


def _pkg_display_name(pkg: str, profile_name: str = "web") -> str:
    """从包的 locale/zh.json 里取中文显示名（meta.title）；没有则返回空串。"""
    if not pkg:
        return ""
    pdir = _npm_pkg_dir(pkg, profile_name) or _npm_pkg_dir(pkg, "web")
    if not pdir:
        return ""
    for loc in ("locale/zh.json", "locale/zh-CN.json", "locales/zh.json"):
        lf = os.path.join(pdir, *loc.split("/"))
        if os.path.isfile(lf):
            try:
                with open(lf, "r", encoding="utf-8-sig") as fh:
                    data = json.load(fh)
                meta = data.get("meta", data)
                title = str((meta.get("title") if isinstance(meta, dict) else "") or "").strip()
                if title and any("\u4e00" <= ch <= "\u9fff" for ch in title):
                    return title
            except Exception:  # noqa: BLE001
                pass
    return ""


def resolve_patch(value: str) -> Optional[str]:
    value = os.path.expandvars(os.path.expanduser(value))
    candidates: List[str] = []
    if os.path.isabs(value):
        candidates.append(value)
    else:
        candidates.append(os.path.join(HERE, value))
        candidates.append(os.path.join(os.path.expanduser("~"), value))
        candidates.append(os.path.join(DSH_HOME, value))
    for path in candidates:
        if os.path.isfile(path):
            return os.path.abspath(path)
    return None


def build_command(profile: str, patches: List[str], port: str = "", no_open: bool = False) -> List[str]:
    """生成 dsh 启动命令。

    注意：launcher 只解析自己的 flag，遇到第一个不认识的 token 就把后面全部
    原样交给 profile；因此 --port / --no-open 这类 web app 参数必须放在所有
    --patch 之后，才会被当作应用参数透传。
    """
    cmd = ["dsh", "--profile", profile]
    for raw in patches:
        cmd += ["--patch", resolve_patch(raw) or raw]
    if port and str(port).strip():
        cmd += ["--port", str(port).strip()]
    if no_open:
        cmd += ["--no-open"]
    return cmd


def pick_free_port(preferred: int = 0) -> int:
    """让 OS 分配一个当前空闲的 TCP 端口（返回后短暂释放，供 dsh 绑定）。"""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", preferred))
        s.listen(1)
        return s.getsockname()[1]


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    """检测某端口是否已有服务在监听（用于多实例启动前的冲突预检）。"""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def _is_electron_shim(path: str) -> bool:
    """判断 dsh 启动器是不是 Electron 桌面包装器。

    这类包装器把命令转发给 dsh-desktop-host，不支持 --port / --no-open，
    会让启动器的多实例端口设置静默失效，必须优先避开。
    """
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(4096).lower()
        return ("dsh-desktop-host" in head or "electron_run_as_node" in head
                or "deepseek harness.exe" in head)
    except Exception:  # noqa: BLE001
        return False


def find_dsh() -> tuple:
    """返回 (dsh 路径, 是否 Electron 包装器)。优先返回真实的 npm CLI。

    背景：DeepSeek Harness 桌面版把 Electron 包装器 dsh.cmd 放在 PATH 首位，
    它只支持 web 默认端口、且无法加载用户已装插件（bundle 与桌面版不同）。
    真实 CLI 在 fnm 的 node-versions/<ver>/installation/dsh.cmd，动态发现它。
    """
    # 1) 先按 PATH 顺序找，跳过 Electron 包装器
    try:
        out = subprocess.run(["where", "dsh"], capture_output=True, text=True,
                             timeout=5, creationflags=NO_WINDOW).stdout
        for line in out.splitlines():
            p = line.strip()
            if not p or not os.path.isfile(p):
                continue
            # fnm 把无扩展名的 bash shim 放在 PATH 首位；CreateProcess 无法执行
            # 这种 #!/bin/sh 脚本（WinError 193）。同目录的 .cmd 才是可执行的。
            if not os.path.splitext(p)[1] and os.path.isfile(p + ".cmd"):
                p = p + ".cmd"
            if not _is_electron_shim(p):
                return os.path.abspath(p), False
    except Exception:  # noqa: BLE001
        pass
    # 2) PATH 里只有包装器：在 fnm 的 node-versions 下找真实 CLI（支持多版本）
    try:
        fnm_root = os.path.join(os.environ.get("APPDATA", ""), "fnm", "node-versions")
        if os.path.isdir(fnm_root):
            cands = []
            for ver in os.listdir(fnm_root):
                p = os.path.join(fnm_root, ver, "installation", "dsh.cmd")
                if os.path.isfile(p) and not _is_electron_shim(p):
                    cands.append(p)
            if cands:
                # 版本降序取最新的
                cands.sort(reverse=True)
                return os.path.abspath(cands[0]), False
    except Exception:  # noqa: BLE001
        pass
    # 3) 兜底：PATH 第一个（可能是包装器）
    raw = shutil.which("dsh")
    return (os.path.abspath(raw), True) if raw else (None, False)


def ps_quote(value: Any) -> str:
    """把参数安全地包成 PowerShell 单引号字符串（内部单引号翻倍）。"""
    return "'" + str(value).replace("'", "''") + "'"


# ----------------------------- 进程 / 开机启动 / 服务 -----------------------------
SERVICE_NAME = "DshWebLauncher"
SERVICE_CONFIG = os.path.join(HERE, "service-config.json")
SETTINGS_FILE = os.path.join(HERE, "settings.json")
AUTOSTART_BAT = os.path.join(HERE, "dsh-autostart.bat")
AUTOSTART_VBS = os.path.join(HERE, "dsh-autostart.vbs")
AUTOSTART_CONFIG = os.path.join(HERE, "autostart-config.json")


def is_admin() -> bool:
    """当前进程是否具有管理员权限（服务注册/卸载需要）。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _ps_label(script: str) -> str:
    """把 PowerShell 脚本压成一行可读的指令名，避免常显窗口被大段脚本刷屏。"""
    if "Get-CimInstance Win32_Process" in script:
        return "查询 DSH 进程列表"
    first = next((ln.strip() for ln in script.splitlines() if ln.strip()), "PowerShell")
    return first[:110]


def _run_ps(script: str, timeout: int = 30, label: str = "") -> Tuple[int, str, str]:
    """执行一段 PowerShell，返回 (returncode, stdout, stderr)。"""
    if sys.platform != "win32":
        msg = T("仅 Windows 支持此功能")
        trace_cmd("PowerShell", msg, "warn")
        return 1, "", msg
    # 关键：Windows PowerShell 5.1 调 taskkill / sc.exe 等原生命令时，默认按
    # 控制台 OEM 代码页（中文 Windows 为 GBK）输出字节；若直接用 UTF-8 解码，
    # 「成功: 已终止 PID …」会变成一堆替换字符（用户看到的乱码）。
    # 强制把 PowerShell 与原生命令的输出编码统一设为 UTF-8 再解码。
    prefix = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
              "$OutputEncoding = [System.Text.Encoding]::UTF8; ")
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", prefix + script]
    t0 = time.monotonic()
    tag = label or _ps_label(script)
    try:
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=NO_WINDOW)
        ms = int((time.monotonic() - t0) * 1000)
        summary = _clean_text((r.stdout or "") + (r.stderr or ""), 400)
        if r.returncode != 0:
            if "sc.exe query" in script and "1060" in summary:
                trace_cmd(tag, T("服务未安装（正常）") + f"（{ms}ms）", "info")
            else:
                trace_cmd(tag, f"退出码 {r.returncode}（{ms}ms）{summary}", "warn")
        else:
            trace_cmd(tag, f"完成（{ms}ms）", "ok")
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        trace_cmd(tag, f"超时（{timeout}s）", "err")
        return 1, "", T("查询超时")
    except Exception as exc:  # noqa: BLE001
        trace_cmd(tag, str(exc), "err")
        return 1, "", str(exc)


def list_dsh_processes() -> List[Dict[str, Any]]:
    """枚举运行中的 dsh 相关进程。

    按命令行匹配 dsh 入口（bin.js 真实 CLI / cli.js 桌面包装器 / dsh-desktop-host），
    不限于进程名——桌面版 dsh 的进程名是「DeepSeek Harness.exe」而非 node.exe。
    附带其监听端口、profile、启动时间。全部在一段 PowerShell 里完成，避免逐进程慢查询。
    """
    ps = r"""
$ErrorActionPreference = 'SilentlyContinue'
$procs = Get-CimInstance Win32_Process
$out = @()
foreach ($p in $procs) {
  # 排除执行本查询的 PowerShell 自身：它的命令行含下面这些 dsh/bin.js 匹配字样，
  # 否则会把「查询进程」误判成一个正在运行的 DSH 进程（导致更新误报「DSH 正在运行」）。
  if ($p.ProcessId -eq $PID) { continue }
  $cl = [string]$p.CommandLine
  if ([string]::IsNullOrEmpty($cl)) { continue }
  if ($cl -match 'Get-CimInstance Win32_Process' -and $cl -match 'dsh\[\\/\]lib') { continue }
  $isDsh = ($cl -match '[\\/]dsh[\\/]lib[\\/]bin\.js') -or
           ($cl -match '[\\/]dsh[\\/]lib[\\/]cli\.js') -or
           ($cl -match 'dsh-desktop-host[\\/]lib[\\/]cli\.js') -or
           ($cl -match 'dsh-bin\.js') -or
           (($cl -match '\bdsh\b') -and ($cl -match 'bin\.js|cli\.js'))
  if (-not $isDsh) { continue }
  $ports = @(Get-NetTCPConnection -State Listen -OwningProcess $p.ProcessId | Select-Object -ExpandProperty LocalPort)
  $prof = ''
  if ($cl -match '--profile[= ]+"?([^\s"]+)') { $prof = $Matches[1] }
  elseif ($cl -match 'bin\.js\s+([a-zA-Z0-9_-]+)') { $prof = $Matches[1] }
  $out += [pscustomobject]@{
    Pid = $p.ProcessId; Name = [string]$p.Name; Profile = $prof; Ports = ($ports -join ',');
    Cmd = $cl; Created = ([string]$p.CreationDate)
  }
}
$out | ConvertTo-Json -Compress
"""
    rc, out, err = _run_ps(ps, timeout=40)
    if rc != 0 or not out.strip():
        return []
    try:
        data = json.loads(out)
    except Exception:  # noqa: BLE001
        return []
    if isinstance(data, dict):
        data = [data]
    result = [d for d in data if isinstance(d, dict)]
    for d in result:
        # 提取 dsh 实际安装路径，便于用户核对「到底是哪个 DSH 在运行」
        m = re.search(r"([A-Za-z]:[\\/][^\"']*?@deepseek-ai[\\/]dsh[\\/]lib[\\/](?:bin|cli)\.js)",
                      str(d.get("Cmd", "")))
        d["DshPath"] = m.group(1) if m else ""
    return result


def kill_process_tree(pid: int) -> Tuple[bool, str]:
    """强制终止进程及其整棵子进程树（dsh 会派生 runner 子进程，必须 /T）。"""
    try:
        pid = int(pid)
    except (ValueError, TypeError):
        return False, T("无效 PID")
    rc, out, err = _run_ps(f"taskkill /PID {pid} /T /F 2>&1", timeout=15,
                           label=f"taskkill /PID {pid} /T /F")
    text = _clean_text((out + err).strip(), 500)
    if rc == 0:
        return True, T("已终止进程及子进程（PID %s）") % pid
    # 失败时把原生输出映射成清晰中文，绝不把乱码或原始英文报错直接弹给用户
    low = text.lower()
    if "not found" in low or "找不到" in text or "没有找到" in text:
        reason = T("进程不存在或已退出（PID %s）") % pid
    elif "access is denied" in low or "拒绝访问" in text:
        reason = T("没有权限终止该进程（PID %s），请检查权限或安全软件") % pid
    else:
        reason = text.splitlines()[0] if text else f"{T('退出码')} {rc}"
        reason = re.sub(r"^\s*(taskkill|错误|ERROR)\s*[:：]\s*", "", reason, flags=re.I)
    return False, f"{T('终止进程失败：')}{reason}"


def _split_win_cmdline(cmdline: str) -> List[str]:
    """把 Windows 命令行字符串正确拆成 argv 列表（用系统 API，正确处理引号内的空格）。

    WMI 报的命令行里 node.exe 路径常带引号和空格，交给 shell=True 会被 cmd.exe
    错误解析，导致「还没重启成功」。用 CommandLineToArgvW 拆成列表再直接 Popen
    （shell=False）就没这问题，也不会额外多出一个 cmd.exe 中间进程。
    """
    if sys.platform != "win32" or ctypes is None:
        import shlex
        return shlex.split(cmdline)
    try:
        from ctypes import wintypes
        argc = wintypes.INT()
        argv_ptr = ctypes.windll.shell32.CommandLineToArgvW(cmdline, ctypes.byref(argc))
        if not argv_ptr:
            raise ValueError("CommandLineToArgvW failed")
        result = [ctypes.wstring_at(argv_ptr[i]) for i in range(argc.value)]
        ctypes.windll.kernel32.LocalFree(argv_ptr)
        return result
    except Exception:  # noqa: BLE001
        import shlex
        return shlex.split(cmdline)


def restart_process(cmdline: str, show_console: bool = False) -> Tuple[bool, str]:
    """按原命令行重新启动一个 dsh 进程（直接 argv，不经过 cmd.exe 中间层）。

    窗口是否可见由 show_console 决定，与「用可见 PowerShell 窗口启动」勾选框保持一致；
    之前无条件用 CREATE_NEW_CONSOLE，导致取消勾选后点「重启」仍弹出控制台窗口。
    """
    if not cmdline or not cmdline.strip():
        return False, T("命令行为空，无法重启")
    args = _split_win_cmdline(cmdline)
    if not args:
        return False, T("命令行为空，无法重启")
    if show_console:
        flags = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        flags = NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    if hasattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB"):
        flags |= subprocess.CREATE_BREAKAWAY_FROM_JOB
    si = None
    if sys.platform == "win32" and not show_console:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
    brief = " ".join(args[:4])[:120] + (" …" if len(args) > 4 else "")
    try:
        subprocess.Popen(args, cwd=HERE, creationflags=flags, startupinfo=si)
    except Exception as exc:  # noqa: BLE001
        # CREATE_BREAKAWAY_FROM_JOB 在部分 Windows 作业对象下会被拒绝（WinError 5），
        # 去掉该标志重试一次，避免「重启进程提示错误」。
        retry_flags = flags & ~getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
        if retry_flags == flags:
            trace_cmd(brief, f"{T('重启失败：')}{exc}", "err")
            return False, f"{T('重启失败：')}{exc}"
        try:
            subprocess.Popen(args, cwd=HERE, creationflags=retry_flags, startupinfo=si)
        except Exception as exc2:  # noqa: BLE001
            trace_cmd(brief, f"{T('重启失败：')}{exc2}", "err")
            return False, f"{T('重启失败：')}{exc2}"
    trace_cmd(brief, T("已按原命令行重新启动"), "ok")
    return True, T("已按原命令行重新启动")


# ----------------------------- 日志核对 -----------------------------
LOG_RUN = os.path.join(HERE, "launcher-run.log")
LOG_HISTORY = os.path.join(HERE, "launch_history.log")
DSH_HOME = os.path.join(os.path.expanduser("~"), ".dsh")


def _latest_log(folder: str, pattern: str = "*.log") -> str:
    """返回目录下最新修改的日志文件路径；没有则返回空串。"""
    try:
        files = [p for p in glob.glob(os.path.join(folder, pattern)) if os.path.isfile(p)]
        return max(files, key=os.path.getmtime) if files else ""
    except Exception:  # noqa: BLE001
        return ""


LOG_SOURCES = [
    ("启动器运行日志（PowerShell 输出）", lambda: LOG_RUN),
    ("启动历史（启动器）", lambda: LOG_HISTORY),
    ("DSH 启动日志（最新）", lambda: _latest_log(os.path.join(DSH_HOME, "logs"), "startup-*.log")),
    ("DSH 插件日志（opencode-palette 最新）",
     lambda: _latest_log(os.path.join(DSH_HOME, "logs", "dsh-opencode-palette"))),
    ("DSH 守护日志", lambda: os.path.join(DSH_HOME, "logs", "dsh-wb400-guard.jsonl")),
    ("视觉路由日志", lambda: os.path.join(DSH_HOME, "logs", "vision-router", "vision-router.log")),
    ("xdpool 启动日志", lambda: os.path.join(DSH_HOME, ".xdpool", "startup.log")),
]


def _detect_encoding(path: str) -> str:
    """按文件头 BOM 判断编码。

    Windows PowerShell 5.1 的 Tee-Object / Out-File 默认写 UTF-16LE（带 FF FE BOM），
    用 utf-8 读会变成一堆替换字符——这正是「日志核对」页看着像没内容的原因。
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(4)
    except Exception:  # noqa: BLE001
        return "utf-8"
    if head.startswith(b"\xff\xfe\x00\x00") or head.startswith(b"\x00\x00\xfe\xff"):
        return "utf-32"
    if head.startswith(b"\xff\xfe"):
        return "utf-16"
    if head.startswith(b"\xfe\xff"):
        return "utf-16-be"
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    # 无 BOM 但奇偶位大量 0x00，判为 UTF-16LE（PowerShell 偶尔不写 BOM）
    try:
        with open(path, "rb") as fh:
            sample = fh.read(4096)
        if sample and len(sample) >= 4 and sample[1::2].count(0) > len(sample[1::2]) // 3:
            return "utf-16"
    except Exception:  # noqa: BLE001
        pass
    return "utf-8"


def read_log_tail(path: str, max_lines: int = 300) -> str:
    """读取日志末尾若干行；按 BOM 自动选编码，兼容 PowerShell 的 UTF-16 输出。"""
    if not path or not os.path.isfile(path):
        return T("（日志文件不存在或尚未生成）")
    try:
        enc = _detect_encoding(path)
        with open(path, "r", encoding=enc, errors="replace") as fh:
            lines = fh.readlines()
        if max_lines > 0 and len(lines) > max_lines:
            lines = lines[-max_lines:]
        return "".join(lines)
    except Exception as exc:  # noqa: BLE001
        return f"{T('读取失败：')}{exc}"


def startup_dir() -> str:
    appdata = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def load_settings() -> Dict[str, Any]:
    if os.path.isfile(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return data
        except Exception:  # noqa: BLE001
            pass
    return {}


def save_settings(settings: Dict[str, Any]) -> None:
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"{T('保存设置失败：')}{exc}")


_settings = load_settings() if os.path.isfile(SETTINGS_FILE) else {}
LANG = "en" if _settings.get("language") == "en" else "zh"
APP_TITLE = T("DSH Web 配置启动器")  # 根据持久化的语言重算标题

def enable_autostart(preset_name: str, port: str = "", no_open: bool = True) -> None:
    """写入「启动」文件夹的静默 VBS，登录 Windows 后仅以系统托盘模式启动启动器。

    VBS 通过 WScript.Shell 以隐藏窗口方式拉起 pythonw.exe --tray-autostart：
    桌面/任务栏均无窗口，仅在通知区域留存托盘图标；由它再后台拉起 dsh，
    不弹控制台、不自动打开浏览器。改预设后需重新点一次「启用」以刷新。
    """
    if sys.platform != "win32":
        raise RuntimeError(T("仅 Windows 支持开机启动"))
    script = os.path.abspath(__file__)
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if os.path.isfile(pyw):
        runner = f'"{pyw}"'
    elif shutil.which("py"):
        runner = "py -3w"
    else:
        runner = f'"{sys.executable}"'
    # 预设名/端口含中文或空格，直接写脚本会被代码页破坏；改由 UTF-8 JSON 传参。
    with open(AUTOSTART_CONFIG, "w", encoding="utf-8") as fh:
        json.dump({"preset": preset_name, "port": port, "no_open": bool(no_open)}, fh,
                  ensure_ascii=False)
    def _vbs_quote(s: str) -> str:
        return '"' + str(s).replace('"', '""') + '"'

    cmdline = f'{runner} {_vbs_quote(script)} --tray-autostart --autostart-config {_vbs_quote(AUTOSTART_CONFIG)}'
    vbs = (
        "Set sh = CreateObject(\"WScript.Shell\")\r\n"
        f"sh.Run {_vbs_quote(cmdline)}, 0, False\r\n"
    )
    # VBS 走 wscript.exe（无控制台窗口），直接放「启动」文件夹即可，无中文路径问题。
    link = os.path.join(startup_dir(), "dsh-autostart.vbs")
    for path in (AUTOSTART_VBS, link):
        with open(path, "w", encoding="utf-8-sig") as fh:
            fh.write(vbs)
    # 清理旧版 bat，避免开机启动两次
    for old in (AUTOSTART_BAT, os.path.join(startup_dir(), "dsh-autostart.bat")):
        try:
            if os.path.isfile(old):
                os.remove(old)
        except Exception:  # noqa: BLE001
            pass


def disable_autostart() -> None:
    paths = (
        os.path.join(startup_dir(), "dsh-autostart.vbs"),
        os.path.join(startup_dir(), "dsh-autostart.bat"),
        AUTOSTART_VBS, AUTOSTART_BAT, AUTOSTART_CONFIG,
    )
    for path in paths:
        try:
            if os.path.isfile(path):
                os.remove(path)
        except Exception:  # noqa: BLE001
            pass


def autostart_enabled() -> bool:
    d = startup_dir()
    return (os.path.isfile(os.path.join(d, "dsh-autostart.vbs"))
            or os.path.isfile(os.path.join(d, "dsh-autostart.bat")))


def service_status() -> str:
    """查询 Windows 服务状态，返回简短中文字符串。"""
    if sys.platform != "win32":
        return T("仅 Windows 支持")
    rc, out, err = _run_ps(f"sc.exe query {SERVICE_NAME} 2>&1", timeout=15)
    text = (out + err).lower()
    if "state" in text or "状态" in (out + err):
        states = (("running", "运行中"), ("start_pending", "启动中"),
                  ("stop_pending", "停止中"), ("stopped", "已停止"))
        for state, label in states:
            if state in text:
                return T(label)
        return T("已安装")
    if "does not exist" in text or "1060" in text or "不存在" in text:
        return T("未安装")
    return T("未知")


def _service_py_available() -> bool:
    try:
        import win32serviceutil  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def service_install(profile: str, port: str = "", no_open: bool = True) -> Tuple[bool, str]:
    """写服务配置并以 --startup auto 安装服务（调用方需确保管理员权限）。"""
    wrapper = os.path.join(HERE, "dsh_service.py")
    if not os.path.isfile(wrapper):
        return False, T("缺少 dsh_service.py 服务包装脚本")
    if not _service_py_available():
        return False, T("缺少 pywin32，请先运行：py -3 -m pip install pywin32")
    cfg = {"profile": profile, "port": port, "no_open": no_open,
           "dsh": find_dsh()[0], "cwd": HERE}
    try:
        with open(SERVICE_CONFIG, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        return False, f"{T('写服务配置失败：')}{exc}"
    pyexe = sys.executable
    rc, out, err = _run_ps(f'& "{pyexe}" "{wrapper}" --startup auto install 2>&1', timeout=30)
    ok = rc == 0 or "already installed" in (out + err).lower() or "已安装" in (out + err)
    return ok, (out + err).strip()[:1000]


def service_remove() -> Tuple[bool, str]:
    wrapper = os.path.join(HERE, "dsh_service.py")
    if not _service_py_available():
        return False, T("缺少 pywin32，请先运行：py -3 -m pip install pywin32")
    rc, out, err = _run_ps(f'& "{sys.executable}" "{wrapper}" remove 2>&1', timeout=30)
    return rc == 0, (out + err).strip()[:1000]


def service_control(action: str) -> Tuple[bool, str]:
    """start / stop 服务。"""
    if action not in ("start", "stop"):
        return False, T("无效操作")
    rc, out, err = _run_ps(f"sc.exe {action} {SERVICE_NAME} 2>&1", timeout=30)
    text = (out + err).strip()
    ok = rc == 0 or ("1062" in text) or ("1060" in text) or ("already" in text.lower())
    return ok, text[:1000]


# ----------------------------- YAML 轻量解析 -----------------------------
# 只解析我们关心的两类顶层条目（- id: ... / - insert: ...），不引入 PyYAML 依赖。
def parse_patch(path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """返回 (条目列表, 错误列表)。条目形如 {id, name, disabled, config}。"""
    if not os.path.isfile(path):
        return [], []
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            lines = fh.readlines()
    except Exception as exc:  # noqa: BLE001
        return [], [f"{T('读取 ')}{path}{T(' 失败: ')}{exc}"]

    entries: List[Dict[str, Any]] = []
    errors: List[str] = []
    current: Optional[Dict[str, Any]] = None
    current_indent = 0
    in_insert = False
    insert_indent = 0

    def strip_comment(line: str) -> str:
        # 简单去掉行尾 # 注释（配置值里很少含 #，够用）
        return re.sub(r"\s+#.*$", "", line.rstrip("\n"))

    for lineno, raw_line in enumerate(lines, 1):
        stripped = strip_comment(raw_line)
        if not stripped.strip():
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        text = stripped.strip()

        # 顶层新条目 "- id: xxx" 或 "- insert:"
        m_top = re.match(r"^-\s+(?:id|insert):\s*(.*)$", text)
        if indent == 0 and m_top:
            if current:
                entries.append(current)
            key_val = m_top.group(1).strip()
            if text.startswith("- insert"):
                in_insert = True
                insert_indent = indent
                current = None
                continue
            in_insert = False
            # id 值可能是 None（insert 子项），跳过
            current = {"id": key_val or None, "name": "", "disabled": None, "config": {}, "_line": lineno}
            current_indent = indent
            continue

        # insert 块的子项 "- id: xxx"（缩进 > 顶层）
        if in_insert and indent > insert_indent and re.match(r"^-\s+id:\s*(.+)$", text):
            m = re.match(r"^-\s+id:\s*(.+)$", text)
            if m:
                entries.append({"id": m.group(1).strip().strip("'\""), "name": "",
                                "disabled": None, "config": {}, "_line": lineno})
            continue

        if current is None or indent <= current_indent:
            continue

        # 条目属性只在“比条目缩进正好多 2 空格”这一层解析，
        # 避免把 config 内嵌列表里的 name: / disabled: 误当成条目属性。
        if indent == current_indent + 2:
            m_name = re.match(r"^name:\s*(.+)$", text)
            m_disabled = re.match(r"^disabled:\s*(true|false)$", text, re.I)
            if m_name:
                current["name"] = m_name.group(1).strip().strip("'\"")
            elif m_disabled:
                current["disabled"] = m_disabled.group(1).lower() == "true"
            # config: 及其更深层内容不解析，仅占位

    if current:
        entries.append(current)
    return entries, errors


def write_patch(path: str, entries: List[Dict[str, Any]], comment: str) -> None:
    """把开关配置写成 dsh 可识别的 patch。"""
    os.makedirs(os.path.dirname(path) or HERE, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(comment)
        fh.write("\n")
        for entry in entries:
            pid = entry.get("id")
            if not pid:
                continue
            fh.write(f"- id: {pid}\n")
            name = entry.get("name", "")
            if name:
                fh.write(f"  name: {json.dumps(name, ensure_ascii=False)}\n")
            disabled = entry.get("disabled")
            if disabled is True:
                fh.write("  disabled: true\n")
            elif disabled is False:
                fh.write("  disabled: false\n")


# ----------------------------- 元数据扫描 -----------------------------
def load_presets() -> List[Preset]:
    data: Optional[dict] = None
    if os.path.isfile(PRESETS_FILE):
        try:
            with open(PRESETS_FILE, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except Exception as exc:  # noqa: BLE001
            messagebox.showwarning(APP_TITLE, f"{T('预设文件读取失败，使用内置默认：\n')}{PRESETS_FILE}\n\n{exc}")
            data = None
    if not data or not isinstance(data.get("presets"), list):
        return default_presets()
    result: List[Preset] = []
    for item in data["presets"]:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        result.append(Preset(
            name=str(item["name"]),
            description=str(item.get("description", "")),
            profile=str(item.get("profile", "web")),
            patches=[str(p) for p in item.get("patches", [])],
            port=str(item.get("port", "") or ""),
            no_open=bool(item.get("no_open", False)),
            show_console=bool(item.get("show_console", False)),
            base_layer=str(item.get("base_layer", "patch") or "patch"),
            use_patches=bool(item.get("use_patches", True)),
        ))
    return result or default_presets()


def default_presets() -> List[Preset]:
    return [
        Preset("Web 默认配置", T("使用 web profile 的原始配置，不叠加任何 patch。"), "web", []),
        Preset("救援 profile", T("用 rescue profile 启动，适合排错。"), "rescue", []),
    ]


def save_presets(presets: List[Preset]) -> None:
    data = {
        "presets": [
            {"name": p.name, "description": p.description, "profile": p.profile,
             "patches": p.patches, "port": p.port, "no_open": p.no_open,
             "show_console": p.show_console, "base_layer": p.base_layer,
             "use_patches": p.use_patches}
            for p in presets
        ]
    }
    try:
        with open(PRESETS_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        messagebox.showerror(APP_TITLE, f"{T('保存预设失败：\n')}{exc}")


def discover_profiles() -> List[ProfileInfo]:
    result: List[ProfileInfo] = []
    root = os.path.join(DSH_HOME, "profiles")
    if not os.path.isdir(root):
        return result
    for name in sorted(os.listdir(root)):
        pkg = os.path.join(root, name, "package.json")
        bundles: List[str] = []
        if os.path.isfile(pkg):
            try:
                with open(pkg, "r", encoding="utf-8-sig") as fh:
                    bundles = list(json.load(fh).get("dsh", {}).get("profile", {}).get("bundles", []))
            except Exception:  # noqa: BLE001
                pass
        result.append(ProfileInfo(name, bundles))
    return result


def _pkg_meta(pkg_json: str) -> Tuple[str, str, str, str]:
    """从 package.json 读取 (description, homepage, version, author)。"""
    desc = home = version = author = ""
    try:
        with open(pkg_json, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
        version = str(data.get("version", "") or "").strip()
        author = data.get("author", "")
        if isinstance(author, dict):
            author = author.get("name", "")
        author = str(author or "").strip()
        desc = str(data.get("description", "") or "").replace("\n", " ").strip()
        home = str(data.get("homepage", "") or "")
        if not home:
            repo = data.get("repository") or {}
            if isinstance(repo, dict):
                home = str(repo.get("url", "") or "")
            elif isinstance(repo, str):
                home = repo
        if not home and data.get("bugs"):
            bugs = data["bugs"]
            home = str((bugs.get("url") if isinstance(bugs, dict) else bugs) or "")
    except Exception:  # noqa: BLE001
        pass
    # 把 git+https / git:// 规整成 https
    home = re.sub(r"^git\+", "", home)
    home = re.sub(r"^git://", "https://", home)
    home = home.rstrip("/")
    if home.endswith(".git"):
        home = home[:-4]
    return desc, home, version, author


def _npm_pkg_dir(name: str, profile_name: str = "web") -> Optional[str]:
    """把 npm 包名解析到指定 profile 的 node_modules 下的目录。"""
    if not name:
        return None
    base = os.path.join(DSH_HOME, "profiles", profile_name, "node_modules")
    return os.path.join(base, *name.split("/"))


def _market_versions(profile_name: str = "web") -> Dict[str, str]:
    """从 dsh-market 发现缓存读取 {包名: 最新版本}；文件不存在或格式异常时返回空。

    缓存路径：~/.dsh/profiles/<profile>/.dsh-market/discovery-compatibility-v1.json
    结构：{"entries": {包名: {"facts": {"version": "x"}}}}
    注意：缓存版本可能比本地旧，调用方仅把它当作“可能可更新”的提示。
    """
    result: Dict[str, str] = {}
    cache = os.path.join(DSH_HOME, "profiles", profile_name, ".dsh-market",
                         "discovery-compatibility-v1.json")
    if not os.path.isfile(cache):
        return result
    try:
        with open(cache, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
        entries = data.get("entries", {}) if isinstance(data, dict) else {}
        for name, info in (entries.items() if isinstance(entries, dict) else []):
            if not isinstance(info, dict):
                continue
            facts = info.get("facts", {})
            ver = facts.get("version", "") if isinstance(facts, dict) else ""
            if ver:
                result[name] = str(ver)
    except Exception:  # noqa: BLE001
        pass
    return result


def _version_tuple(v: str) -> Tuple[int, ...]:
    """按语义版本比较：0.4.0 > 0.4.0-rc.1 > 0.4.0-beta.1 > 0.4.0-alpha.3。

    固定返回 7 位整数元组 (主, 次, 补丁, 预发布等级, 预发布序号×3)，
    避免旧实现把 `-alpha.1` 的全部数字混进末尾导致 alpha.3 被误判为高于 rc.1。
    """
    s = (v or "").strip().lstrip("vV")
    m = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-.](.+))?$", s)
    if not m:
        nums = re.findall(r"\d+", s)
        return (int(nums[0]), 0, 0, 4, 0, 0, 0) if nums else ()
    major, minor, patch, pre = int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0), m.group(4) or ""
    pl = pre.lower()
    if not pl:
        rank = 4
    elif "rc" in pl:
        rank = 3
    elif "beta" in pl or "b" in pl:
        rank = 2
    elif "alpha" in pl or "a" in pl:
        rank = 1
    else:
        rank = 0
    pnums = [int(x) for x in re.findall(r"\d+", pre)[:3]]
    while len(pnums) < 3:
        pnums.append(0)
    return (major, minor, patch, rank, pnums[0], pnums[1], pnums[2])


DSH_NPM_PACKAGE = "@deepseek-ai/dsh"
DSH_UPDATE_URL = "https://www.npmjs.com/package/@deepseek-ai/dsh"


def installed_dsh_version() -> str:
    """读取本机已安装的 DSH 版本：优先读 npm 安装目录，保证与更新目标一致。"""
    try:
        npm_exe = find_npm_cmd()
        if npm_exe:
            p = os.path.join(os.path.dirname(npm_exe), "node_modules",
                             "@deepseek-ai", "dsh", "package.json")
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    ver = str(json.load(f).get("version", ""))
                if ver:
                    return ver
    except Exception:  # noqa: BLE001
        pass
    try:
        fnm_root = os.path.join(os.environ.get("APPDATA", ""), "fnm", "node-versions")
        if not os.path.isdir(fnm_root):
            return ""
        found = []
        for vdir in os.listdir(fnm_root):
            p = os.path.join(fnm_root, vdir, "installation", "node_modules",
                             "@deepseek-ai", "dsh", "package.json")
            if not os.path.isfile(p):
                continue
            with open(p, "r", encoding="utf-8") as f:
                ver = str(json.load(f).get("version", ""))
            if ver:
                found.append((_version_tuple(ver), ver))
        if found:
            found.sort(reverse=True)
            return found[0][1]
    except Exception:  # noqa: BLE001
        pass
    return ""


def find_npm_cmd() -> str:
    """定位可用的 npm.cmd / npm，绕开桌面版启动器 PATH 里找不到 npm 的问题。

    背景：从桌面快捷方式或 pythonw 启动本程序时，继承到的 PATH 可能不含 fnm 的
    installation 目录，shutil.which("npm.cmd") 返回 None，导致版本检查静默失败。
    真实 dsh.cmd 与 npm.cmd 同在 fnm 的 node-versions/<ver>/installation 目录下，
    由 find_dsh() 动态发现，因此优先取它的同目录，再兜底扫描 fnm 各版本。
    """
    if sys.platform != "win32":
        return shutil.which("npm") or ""
    # 1) 优先 fnm 稳定安装目录（PATH 常指向 fnm_multishells 临时目录，
    #    npm install -g 装到临时目录会与桌面快捷方式/版本读取的目录不一致）
    try:
        fnm_root = os.path.join(os.environ.get("APPDATA", ""), "fnm", "node-versions")
        if os.path.isdir(fnm_root):
            cands = []
            for vdir in os.listdir(fnm_root):
                cand = os.path.join(fnm_root, vdir, "installation", "npm.cmd")
                if os.path.isfile(cand):
                    cands.append((_version_tuple(vdir.lstrip("v")), cand))
            if cands:
                cands.sort(reverse=True)
                return cands[0][1]
    except Exception:  # noqa: BLE001
        pass
    # 2) PATH 中直接可用（注意 PATH 首位可能是无扩展名的 bash shim，必须找 .cmd）
    p = shutil.which("npm.cmd")
    if p and os.path.isfile(p):
        return os.path.abspath(p)
    # 3) 当前 dsh.cmd 的同目录
    try:
        dsh_exe, _ = find_dsh()
        if dsh_exe:
            cand = os.path.join(os.path.dirname(dsh_exe), "npm.cmd")
            if os.path.isfile(cand):
                return cand
    except Exception:  # noqa: BLE001
        pass
    return ""


DSH_CHANNELS = ("latest", "next", "alpha")

# 常用 DSH 命令速查表：(分类, 命令, 说明)
# 「执行」按钮会把命令送到下方「运行输出」窗口；含 <profile>/<pkg> 的命令仅复制，不直接执行。
DSH_COMMANDS: List[Tuple[str, str, str]] = [
    ("版本与更新", "dsh --version", "查看当前生效的 DSH 版本"),
    ("版本与更新", "dsh --help", "查看 DSH 启动器参数与示例"),
    ("版本与更新", "npm view @deepseek-ai/dsh dist-tags time --json", "查询 latest / next / alpha 三通道版本与发布时间"),
    ("版本与更新", "npm install -g @deepseek-ai/dsh@latest --allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,protobufjs --no-audit --no-fund",
     "安装 latest 通道（更新前建议先结束运行中的 DSH 进程）"),
    ("版本与更新", "npm install -g @deepseek-ai/dsh@alpha --allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,protobufjs --no-audit --no-fund",
     "安装 alpha 通道（含预发布新特性）"),
    ("启动与会话", "dsh web", "启动 Web 版（默认 profile=web）"),
    ("启动与会话", "dsh web --help", "查看 Web 版支持的参数"),
    ("启动与会话", "dsh tui", "启动终端版（profile=tui）"),
    ("启动与会话", "dsh --profile web --dump-config", "打印当前 profile 合成后的配置树"),
    ("启动与会话", "dsh --profile web --dump-config-schema", "查看配置结构与字段说明"),
    ("启动与会话", "dsh --profile rescue --from-default-profile web", "用官方 web 模板重建 rescue profile"),
    ("插件管理", "dsh plugin --profile web list", "列出 web profile 已安装插件"),
    ("插件管理", "dsh plugin --profile web outdated", "检查 web profile 中可更新的插件"),
    ("插件管理", "dsh plugin --profile web up", "更新 web profile 全部插件"),
    ("插件管理", "dsh plugin --profile web add <包名>", "安装插件到 web profile（请替换 <包名>）"),
    ("插件管理", "dsh plugin --profile web remove <包名>", "从 web profile 移除插件（请替换 <包名>）"),
    ("插件管理", "dsh plugin --profile tui up", "更新 tui profile 全部插件"),
    ("诊断与维护", "npm root -g", "查看 npm 全局安装目录"),
    ("诊断与维护", "npm list -g @deepseek-ai/dsh --depth=0", "查看全局 DSH 安装版本与路径"),
    ("诊断与维护", "npm cache verify", "校验并清理 npm 缓存"),
    ("诊断与维护", "tasklist /FI \"IMAGENAME eq node.exe\"", "查看正在运行的 node 进程"),
]


def _fmt_publish_time(iso: str) -> str:
    """把 npm time 字段的 UTC ISO 字符串转成用户本地时间（含距今提示）。"""
    if not iso:
        return T("未知时间")
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
        local = dt.astimezone()
        days = (datetime.now().astimezone() - local).days
        rel = (T("今天") if days <= 0 else
               T("昨天") if days == 1 else
               (T("%d 天前") % days))
        return f"{local:%Y-%m-%d %H:%M}（{rel}）"
    except Exception:  # noqa: BLE001
        return str(iso)[:25]


def npm_dsh_channels(timeout: int = 15) -> Dict[str, Dict[str, str]]:
    """一次查询 npm 的 dist-tags 与 time，返回 latest / next / alpha 三通道版本与发布时间。

    返回结构：{channel: {"version": "0.4.0-rc.1", "iso": "...", "published": "2026-12-26 16:31（3 天前）"}}
    任一通道缺失时该项为空字典；网络失败返回空字典。
    """
    npm_exe = find_npm_cmd()
    if not npm_exe:
        trace_cmd("npm view dist-tags time", T("未找到 npm.cmd"), "err")
        return {}
    t0 = time.monotonic()
    cmd = [npm_exe, "view", DSH_NPM_PACKAGE, "dist-tags", "time", "--json"]
    try:
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=npm_env(), creationflags=NO_WINDOW)
        data = json.loads(r.stdout or "")
        tags = data.get("dist-tags", {}) if isinstance(data, dict) else {}
        times = data.get("time", {}) if isinstance(data, dict) else {}
        result: Dict[str, Dict[str, str]] = {}
        for ch in DSH_CHANNELS:
            ver = str(tags.get(ch, "") or "").strip()
            if ver:
                iso = str(times.get(ver, "") or "")
                result[ch] = {"version": ver, "iso": iso,
                              "published": _fmt_publish_time(iso)}
        ms = int((time.monotonic() - t0) * 1000)
        summary = " | ".join(f"{ch}={info['version']}" for ch, info in result.items())
        trace_cmd("npm view @deepseek-ai/dsh dist-tags time --json",
                  (summary or T("未获取到通道信息")) + f"（{ms}ms）", "ok")
        return result
    except Exception as exc:  # noqa: BLE001
        trace_cmd("npm view @deepseek-ai/dsh dist-tags time --json", str(exc), "err")
        return {}


def npm_dsh_latest_version(timeout: int = 15) -> str:
    """兼容旧调用：返回 latest 通道版本。"""
    return npm_dsh_channels(timeout).get("latest", {}).get("version", "")


def dsh_update_steps(target_version: str = "") -> str:
    """返回可核对的手动更新步骤与命令，便于用户自己判断是哪一步出错。"""
    npm_exe = find_npm_cmd() or "npm.cmd"
    ver = "@" + target_version if target_version else "@latest"
    return (T("【更新步骤 / 错误排查】\n")
            + T("1. 关闭所有 DSH 窗口与浏览器标签；若后台仍有残留进程，请在「进程与后台」页结束，或在任务管理器结束命令行含 dsh/lib/bin.js 的 node.exe。\n")
            + T("2. 在 Windows PowerShell 中执行：\n")
            + f'   $env:PATH = "{os.path.dirname(npm_exe)};$env:PATH"\n'
            + f'   "{npm_exe}" install -g {DSH_NPM_PACKAGE}{ver} --allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,protobufjs --no-audit --no-fund\n'
            + T("3. 若提示 EBUSY / EPERM（文件被占用）：先彻底结束 DSH 进程，或重启电脑后再试；若提示网络超时，请检查网络或换镜像源。\n")
            + T("4. 完成后重新打开本启动器，左侧会显示最新版本号。"))


def npm_env() -> Dict[str, str]:
    """返回带 Node/npm 目录的 PATH 环境，解决 npm.cmd 调不到 node.exe 的问题。"""
    env = os.environ.copy()
    if sys.platform != "win32":
        return env
    dirs = []
    npm_exe = find_npm_cmd()
    if npm_exe:
        dirs.append(os.path.dirname(npm_exe))
    # 同时纳入当前工作 PATH 中的 fnm 目录，避免不同副本混用
    for part in env.get("PATH", "").split(os.pathsep):
        if part and ("fnm" in part.lower()) and part not in dirs:
            dirs.append(part)
    env["PATH"] = os.pathsep.join(dirs + [env.get("PATH", "")])
    env["npm_config_update_notifier"] = "false"
    return env


def dsh_lock_processes() -> List[Dict[str, Any]]:
    """列出锁住 DSH 全局安装目录的原生子进程（不含主 host 与启动器自身）。

    实测 Windows 上 npm install -g 报 EBUSY 的根源是 dsh-cua-windows.exe 及其
    父进程 dsh-subprocess-local，而不是主 host（node.exe ... dsh/lib/bin.js）。
    同时排除当前进程的祖先链，避免把「正在执行更新的会话」自己杀掉。
    """
    if sys.platform != "win32":
        return []
    script = (
        "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,"
        "Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress"
    )
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, encoding="utf-8", errors="replace",
                           timeout=20, creationflags=NO_WINDOW)
        data = json.loads(r.stdout.strip() or "[]")
        if isinstance(data, dict):
            data = [data]
        by_pid = {int(d["ProcessId"]): d for d in data
                  if isinstance(d, dict) and d.get("ProcessId")}
        protected = set()
        cur = os.getpid()
        seen = set()
        while cur and cur not in seen and cur in by_pid:
            seen.add(cur)
            protected.add(cur)
            cur = int(by_pid[cur].get("ParentProcessId") or 0)
        out = []
        for d in data:
            if not isinstance(d, dict) or not d.get("ProcessId"):
                continue
            pid = int(d["ProcessId"])
            if pid in protected or pid == os.getpid():
                continue
            name = str(d.get("Name") or "")
            cmd = str(d.get("CommandLine") or "")
            if name == "dsh-cua-windows.exe" or (
                    name == "node.exe" and "dsh-subprocess-local" in cmd):
                out.append(d)
        return out
    except Exception:  # noqa: BLE001
        return []


def terminate_dsh_locks() -> int:
    """结束占用 DSH 原生二进制的辅助进程，返回成功结束的数量。"""
    if sys.platform != "win32":
        return 0
    procs = dsh_lock_processes()
    killed = 0
    for p in procs:
        pid = int(p.get("ProcessId") or 0)
        if not pid or pid == os.getpid():
            continue
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                           capture_output=True, encoding="utf-8", errors="replace",
                           timeout=10, creationflags=NO_WINDOW)
            killed += 1
            trace_cmd(f"taskkill /PID {pid} /F /T",
                      f"{T('释放文件占用')}：{p.get('Name', '')}", "info")
        except Exception:  # noqa: BLE001
            pass
    if killed:
        time.sleep(0.8)
    return killed


def stop_dsh_hosts_for_update() -> int:
    """结束所有正在运行的 DSH 主进程与辅助进程（保护启动器自身及祖先链）。

    Windows 上 DSH 运行时会锁住 node_modules 里的原生 DLL（sharp / node-pty /
    dsh-cua-windows），只有结束主进程才能可靠完成 npm install -g。
    """
    if sys.platform != "win32":
        return 0
    script = (
        "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,"
        "Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress"
    )
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, encoding="utf-8", errors="replace",
                           timeout=20, creationflags=NO_WINDOW)
        data = json.loads(r.stdout.strip() or "[]")
        if isinstance(data, dict):
            data = [data]
        by_pid = {int(d["ProcessId"]): d for d in data
                  if isinstance(d, dict) and d.get("ProcessId")}
        protected = set()
        cur = os.getpid()
        seen = set()
        while cur and cur not in seen and cur in by_pid:
            seen.add(cur)
            protected.add(cur)
            cur = int(by_pid[cur].get("ParentProcessId") or 0)
        targets = []
        for d in data:
            if not isinstance(d, dict) or not d.get("ProcessId"):
                continue
            pid = int(d["ProcessId"])
            if pid in protected or pid == os.getpid():
                continue
            cmd = str(d.get("CommandLine") or "")
            exe = str(d.get("ExecutablePath") or "")
            name = str(d.get("Name") or "")
            is_dsh_host = ("@deepseek-ai\\dsh\\lib\\bin.js" in cmd or
                           "@deepseek-ai/dsh/lib/bin.js" in cmd)
            is_helper = (name == "dsh-cua-windows.exe" or
                         "dsh-subprocess-local" in cmd or
                         ("dsh" in exe.lower() and "node_modules" in exe.lower()))
            if is_dsh_host or is_helper:
                targets.append(pid)
        # 先杀辅助进程再杀主进程，减少互相拉起
        for pid in sorted(set(targets), reverse=True):
            try:
                subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                               capture_output=True, encoding="utf-8", errors="replace",
                               timeout=10, creationflags=NO_WINDOW)
                trace_cmd(f"taskkill /PID {pid} /F /T", T("结束 DSH 进程以释放文件占用"), "info")
            except Exception:  # noqa: BLE001
                pass
        if targets:
            time.sleep(1.2)
        return len(targets)
    except Exception:  # noqa: BLE001
        return 0


def _cleanup_npm_staging() -> None:
    """清理 npm 失败安装遗留的 @deepseek-ai/.dsh-* 临时目录（仅 best-effort）。"""
    try:
        npm_exe = find_npm_cmd()
        if not npm_exe:
            return
        scope = os.path.join(os.path.dirname(npm_exe), "node_modules", "@deepseek-ai")
        if not os.path.isdir(scope):
            return
        for name in os.listdir(scope):
            if name.startswith(".dsh-") or name.startswith(".@deepseek-ai-dsh-"):
                try:
                    shutil.rmtree(os.path.join(scope, name), ignore_errors=True)
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass


def _sync_multishells_dsh(expected_ver: str, env: Dict[str, str]) -> None:
    """只同步当前在用的 fnm_multishells 副本，避免扫描历史数百个临时目录卡住更新。"""
    if sys.platform != "win32" or not expected_ver:
        return
    npm_exe = find_npm_cmd()
    if not npm_exe:
        return
    root = os.path.join(os.environ.get("LOCALAPPDATA", ""), "fnm_multishells")
    if not os.path.isdir(root):
        return
    # 当前 PATH 里的 dsh.cmd 所在目录（真正会影响本机的副本）
    active_dir = os.path.dirname(find_dsh()[0] or "")
    prefixes = []
    if (active_dir and active_dir.lower() != os.path.dirname(npm_exe).lower()
            and os.path.isfile(os.path.join(active_dir, "dsh.cmd"))):
        prefixes.append(active_dir)
    # 再取最近使用的一个 multishell 副本即可；fnm 每次新开终端会自建最新副本
    try:
        recent = [os.path.join(root, n) for n in os.listdir(root)]
        recent = [p for p in recent if os.path.isfile(os.path.join(p, "dsh.cmd"))]
        recent.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        for p in recent[:1]:
            if p not in prefixes:
                prefixes.append(p)
    except Exception:  # noqa: BLE001
        pass
    spec = f"{DSH_NPM_PACKAGE}@{expected_ver}"
    for prefix in prefixes:
        name = os.path.basename(prefix)
        pkg = os.path.join(prefix, "node_modules", "@deepseek-ai", "dsh", "package.json")
        try:
            cur = ""
            if os.path.isfile(pkg):
                with open(pkg, "r", encoding="utf-8") as f:
                    cur = str(json.load(f).get("version", ""))
            if cur == expected_ver:
                continue
            cmd = [npm_exe, "install", "-g", "--prefix", prefix, spec,
                   "--allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,protobufjs",
                   "--no-audit", "--no-fund"]
            trace_cmd(f"npm install -g --prefix {name} {spec}", T("同步终端副本…"), "info")
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                               timeout=300, env=env, creationflags=NO_WINDOW)
            trace_cmd(f"npm install -g --prefix {name} {spec}",
                      T("同步完成") if r.returncode == 0 else _clean_text(r.stderr, 300),
                      "ok" if r.returncode == 0 else "warn")
        except Exception as exc:  # noqa: BLE001
            trace_cmd(f"npm sync {name}", str(exc), "warn")


def update_dsh(target_version: str = "", timeout: int = 300,
               stop_host: bool = True) -> tuple[bool, str]:
    """执行 npm install -g @deepseek-ai/dsh@<目标版本> 升级 DSH 本体。

    返回 (是否成功, 输出摘要)。target_version 可以是通道名（latest/next/alpha）
    或具体版本号；为空时按 latest 标签安装。
    关键修复：补齐 PATH、允许原生脚本、结束占用文件的辅助进程、核验实际版本并同步副本。
     """
    npm_exe = find_npm_cmd()
    if not npm_exe:
        return False, T("未找到 npm.cmd")
    env = npm_env()
    channels = npm_dsh_channels()
    ch = (target_version or "latest").strip()
    expected = channels.get(ch, {}).get("version", "")
    if not expected and ch in DSH_CHANNELS:
        return False, T("无法获取 %s 通道版本，请检查网络后重试。") % ch
    ver = expected or (ch if re.match(r"^\d+\.\d+\.\d+", ch) else "")
    spec = f"{DSH_NPM_PACKAGE}@{ver or 'latest'}"
    cmd = [npm_exe, "install", "-g", spec,
           "--allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,protobufjs",
           "--no-audit", "--no-fund"]
    display_cmd = " ".join(cmd).replace(npm_exe, "npm.cmd")
    t0 = time.monotonic()
    trace_cmd(display_cmd, T("开始安装…"), "info")
    if stop_host:
        n = stop_dsh_hosts_for_update()
        if n:
            trace_cmd("stop DSH processes", T("已结束 %s 个 DSH 进程，更新后需重新启动 DSH Web") % n,
                      "warn")
    else:
        terminate_dsh_locks()
    out = ""
    rc = -1
    try:
        for attempt in range(2):
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace",
                               timeout=timeout, env=env,
                               creationflags=NO_WINDOW)
            rc, out = r.returncode, "\n".join(
                x for x in ((r.stdout or "") + "\n" + (r.stderr or "")).splitlines()
                if x.strip())
            if rc == 0:
                break
            if ("EBUSY" in out or "EPERM" in out) and attempt == 0:
                trace_cmd(display_cmd, T("文件被占用，正在释放占用后重试…"), "warn")
                if stop_host:
                    stop_dsh_hosts_for_update()
                else:
                    terminate_dsh_locks()
                _cleanup_npm_staging()
                continue
            break
        ms = int((time.monotonic() - t0) * 1000)
        if rc != 0:
            if "EBUSY" in out or "EPERM" in out:
                msg = (T("文件仍被占用（EBUSY/EPERM），更新没有完成。\n\n可能原因：DSH 后台进程未完全退出、杀毒软件占用文件，或上次更新残留。\n请在任务管理器结束所有 dsh / node 相关进程后重试，或重启电脑后再更新。\n\n")
                       + dsh_update_steps(target_version))
                trace_cmd(display_cmd, f"失败（{ms}ms）：{_clean_text(out, 500)}", "err")
                return False, msg
            msg = ((T("npm 更新失败（退出码 %s）：\n\n%s\n\n") % (rc, _clean_text(out, 1200)))
                   + dsh_update_steps(target_version))
            trace_cmd(display_cmd, f"失败（{ms}ms，退出码 {rc}）：{_clean_text(out, 500)}", "err")
            return False, msg
        actual = installed_dsh_version()
        if expected and actual != expected:
            msg = (T("安装命令已执行，但版本核验不一致：期望 %s，实际 %s。\n\n") % (expected, actual or T("未知"))
                   + dsh_update_steps(target_version))
            trace_cmd(display_cmd, msg.splitlines()[0], "err")
            return False, msg
        _cleanup_npm_staging()
        _sync_multishells_dsh(actual, env)
        pub = channels.get(ch, {}).get("published", "")
        summary = (T("已更新到 %s") % actual) + (f"（{T('发布时间')} {pub}）" if pub else "")
        trace_cmd(display_cmd, f"{T('完成')}（{ms}ms）：{summary}", "ok")
        return True, summary
    except Exception as e:  # noqa: BLE001
        trace_cmd(display_cmd, str(e), "err")
        return False, str(e)


def _update_label(p: PluginInfo) -> str:
    """返回版本列旁的“可更新”提示：有更近版本→“旧→新”，否则空。"""
    if not p.latest_version or not p.version:
        return ""
    if _version_tuple(p.latest_version) > _version_tuple(p.version):
        return f"{p.version}→{p.latest_version}"
    return ""


def _plugins_from_dump(profile_name: str, extra_patches: List[str]) -> List[PluginInfo]:
    """用 `dsh --dump-config` 抓取实际生效配置，解析出全部插件条目。

    新建的独立 profile 只含 2 个基础 bundle，其 node_modules 为空且基础 bundle
    的 patch 里没有显式 id，按文件扫描会漏掉所有插件。dsh 自身启动时会加载全部
    bundle 插件（dump 输出里可见 200+ 个 `- id:`），因此以 dump 为权威兜底源。
    """
    dsh_exe, _ = find_dsh()
    if not dsh_exe:
        return []
    cmd = [dsh_exe, "--profile", profile_name]
    for raw in extra_patches:
        p = resolve_patch(raw)
        if p:
            cmd += ["--patch", p]
    cmd += ["--dump-config"]
    try:
        proc = _run_dsh_capture(cmd, timeout=90)
    except Exception:  # noqa: BLE001
        return []
    market = _market_versions(profile_name) or _market_versions("web")
    install_times = _install_times(profile_name)
    found: Dict[str, Dict[str, Any]] = {}
    cur: Optional[Dict[str, Any]] = None
    for line in (proc.stdout or "").splitlines():
        if line.startswith("- id:"):
            pid = line[5:].strip().strip("'\"")
            cur = {"id": pid, "name": "", "disabled": False}
            if re.match(r"^[A-Za-z0-9_-]+$", pid):
                found[pid] = cur
            else:
                cur = None
        elif cur is not None:
            if line.startswith("  name:"):
                cur["name"] = line.split(":", 1)[1].strip().strip("'\"")
            elif re.match(r"^  disabled:\s*true\s*$", line):
                cur["disabled"] = True
            # `disabled: !!js '...'` 是运行时条件，按启用处理，与 parse_patch 一致。
    result: List[PluginInfo] = []
    for pid, info in found.items():
        pkg = info["name"]
        desc = home = version = author = ""
        if pkg:
            pdir = _npm_pkg_dir(pkg, profile_name) or _npm_pkg_dir(pkg, "web")
            if pdir:
                desc, home, version, author = _pkg_meta(os.path.join(pdir, "package.json"))
        source = "系统自带" if _is_system_plugin(pkg) else "bundle"
        item = PluginInfo(pid, pkg, desc, home, not info["disabled"],
                          source, version, market.get(pkg, ""),
                          _pkg_display_name(pkg, profile_name), author)
        item.install_time = install_times.get(pkg, "")
        result.append(item)
    return result


def scan_plugins(profile: ProfileInfo, extra_patches: List[str]) -> List[PluginInfo]:
    """扫描 profile 的 bundle 声明与 patch，形成插件清单 + 当前开关状态。"""
    plugins: Dict[str, PluginInfo] = {}

    # 1) 从 bundle 的 cordis.patch.yml 提取 id + 包元数据
    dsh_root = os.environ.get("DSH_INSTALL_ROOT", "")
    if not dsh_root:
        npm_root = os.environ.get("APPDATA", "")
        candidate = os.path.join(npm_root, "fnm") if npm_root else ""
        # 用 shutil.which 回溯 dsh.cmd 所在 node 安装的 node_modules
        which, _electron = find_dsh()
        if which:
            d = os.path.dirname(os.path.realpath(which))
            cand = os.path.join(d, "..", "node_modules")
            if os.path.isdir(cand):
                dsh_root = os.path.abspath(cand)
        if not dsh_root and candidate and os.path.isdir(candidate):
            dsh_root = candidate
    # 当前 profile 自己的 node_modules 优先（独立 profile 的包装在自己目录下），
    # 其次 web profile（bundle 包常共享），最后 dsh 安装根目录。
    search_roots = [
        os.path.join(DSH_HOME, "profiles", profile.name, "node_modules"),
        os.path.join(DSH_HOME, "profiles", "web", "node_modules"),
    ]
    if dsh_root:
        search_roots.append(dsh_root)

    market = _market_versions(profile.name)
    if not market:
        market = _market_versions("web")
    install_times = _install_times(profile.name)
    for bundle in profile.bundles:
        pdir = None
        for root in search_roots:
            cand = os.path.join(root, *bundle.split("/"))
            if os.path.isdir(cand):
                pdir = cand
                break
        if not pdir:
            continue
        desc, home, version, author = _pkg_meta(os.path.join(pdir, "package.json"))
        latest = market.get(bundle, "")
        disp = _pkg_display_name(bundle, profile.name)
        # 不同 bundle 的 patch 文件名不同：cordis.patch.yml / dsh.bundle.patch.yml 等
        ids: List[str] = []
        for patch_name in ("cordis.patch.yml", "dsh.bundle.patch.yml", "dsh.bundle.yml"):
            patch_file = os.path.join(pdir, patch_name)
            if os.path.isfile(patch_file):
                entries, _ = parse_patch(patch_file)
                ids += [e["id"] for e in entries
                        if e.get("id") and re.match(r"^[A-Za-z0-9_-]+$", e["id"])]
        source = "系统自带" if _is_system_plugin(bundle, bundle) else "bundle"
        for pid in ids:
            item = PluginInfo(pid, bundle, desc, home, True, source, version, latest, disp, author)
            item.install_time = install_times.get(bundle, "")
            plugins.setdefault(pid, item)

    # 1b) 以 dsh --dump-config 为权威补齐插件清单：新装插件 / bundle patch 未
    # 声明 id 的插件，按文件扫描会漏掉；dump 是 dsh 实际加载的完整清单。
    for dp in _plugins_from_dump(profile.name, extra_patches):
        if dp.pid not in plugins:
            plugins[dp.pid] = dp
        elif not plugins[dp.pid].install_time and dp.install_time:
            plugins[dp.pid].install_time = dp.install_time

    # 2) 从 profile 用户 patch 和命令行 patch 读取 disabled 覆盖与额外 id
    patch_files = [
        os.path.join(DSH_HOME, "profiles", profile.name, "cordis.patch.yml"),
        os.path.join(DSH_HOME, "cordis.patch.yml"),
    ]
    patch_files += [p for raw in extra_patches if (p := resolve_patch(raw))]
    for pf in patch_files:
        entries, _ = parse_patch(pf)
        for e in entries:
            pid = e.get("id")
            if not pid or not re.match(r"^[A-Za-z0-9_-]+$", pid):
                continue
            if pid not in plugins:
                pkg = e.get("name", "")
                desc = home = version = author = ""
                if pkg:
                    pdir = _npm_pkg_dir(pkg, profile.name) or _npm_pkg_dir(pkg, "web")
                    if pdir:
                        desc, home, version, author = _pkg_meta(os.path.join(pdir, "package.json"))
                src = "系统自带" if _is_system_plugin(pkg) else "自定义"
                plugins[pid] = PluginInfo(pid, pkg, desc, home, True, src, version,
                                          market.get(pkg, ""), _pkg_display_name(pkg, profile.name), author)
                plugins[pid].install_time = install_times.get(pkg, "")
            if e.get("disabled") is not None:
                plugins[pid].enabled = not e["disabled"]
                plugins[pid].source = "自定义" if pf not in patch_files[:2] else "用户 patch"

    return sorted(plugins.values(), key=lambda p: (p.source != "bundle", p.pid))


# ----------------------------- GUI -----------------------------

# ----------------------------- 系统托盘 -----------------------------
def _install_times(profile_name: str = "web") -> Dict[str, str]:
    """Read dsh-market installTimes -> {package: 'YYYY-MM-DD'}. Best effort."""
    state = os.path.join(DSH_HOME, "profiles", profile_name, ".dsh-market", "state.json")
    if not os.path.isfile(state):
        state = os.path.join(DSH_HOME, "profiles", "web", ".dsh-market", "state.json")
    out: Dict[str, str] = {}
    try:
        with open(state, "r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
        times = data.get("installTimes", {}) if isinstance(data, dict) else {}
        for pkg, info in times.items():
            if not isinstance(info, dict):
                continue
            stamp = info.get("installedAt") or info.get("updatedAt") or ""
            if stamp:
                out[pkg] = str(stamp)[:10]
    except Exception:  # noqa: BLE001
        pass
    return out


# 系统自带插件：官方 bundle 命名空间，或 dsh 安装自带的 bundle。
_SYSTEM_PKG_PREFIXES = ("@deepseek-ai/",)


def _is_system_plugin(package: str, bundle: str = "") -> bool:
    pkg = package or bundle or ""
    return any(pkg.startswith(pre) for pre in _SYSTEM_PKG_PREFIXES)


def _strip_iccp_png(src: str, dst: str) -> bool:
    """Strip iCCP chunk from a PNG to silence libpng 'incorrect sRGB' warning."""
    try:
        with open(src, "rb") as fh:
            data = fh.read()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return False
        out = bytearray(data[:8])
        i = 8
        while i + 12 <= len(data):
            length = int.from_bytes(data[i:i + 4], "big")
            ctype = data[i + 4:i + 8]
            end = i + 12 + length
            if end > len(data):
                break
            if ctype != b"iCCP":
                out += data[i:end]
            i = end
        out += b"\x00\x00\x00\x00IEND\xaeB`\x82"
        with open(dst, "wb") as fh:
            fh.write(bytes(out))
        return True
    except Exception:  # noqa: BLE001
        return False


def _make_ico_from_png(png_path: str, ico_path: str) -> bool:
    """把 PNG 包装成 Vista+ 可用的 ICO（纯标准库，无第三方依赖）。"""
    try:
        import struct
        with open(png_path, "rb") as f:
            data = f.read()
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return False
        # ICONDIR(6) + ICONDIRENTRY(16) + PNG；Vista+ 支持 PNG 内嵌
        header = struct.pack("<HHH", 0, 1, 1)
        entry = struct.pack("<BBBBHHII", 32, 32, 0, 0, 1, 32, len(data), 22)
        with open(ico_path, "wb") as f:
            f.write(header + entry + data)
        return True
    except Exception:  # noqa: BLE001
        return False


class TrayIcon:
    """零第三方依赖的系统托盘图标（纯 ctypes + Shell_NotifyIconW）。

    用一个仅接收消息的隐藏窗口（HWND_MESSAGE）接收托盘事件：
      左键单击/双击 -> 恢复窗口；右键 -> 菜单（恢复 / 启动 / 重启 / 日志 / 退出）。
    便携版 Python 无 pywin32 时同样可用。
    """
    def __init__(self, app: "LauncherApp", ico_path: str = "") -> None:
        self.app = app
        self.ico_path = ico_path
        self.hwnd = None
        self.created = False
        self.available = sys.platform == "win32" and ctypes is not None
        self._wm_tray = 0x0400 + 101  # WM_USER + 101
        self._user32 = ctypes.windll.user32 if self.available else None
        self._shell32 = ctypes.windll.shell32 if self.available else None
        self._cb = None
        self._nid = None
        self._shell_notify = self._shell32.Shell_NotifyIconW if self.available else None
        if self.available:
            self._setup_prototypes()

    def _setup_prototypes(self) -> None:
        u, w = self._user32, wintypes
        self._WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", w.UINT), ("lpfnWndProc", self._WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE),
                ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR),
            ]

        class NID(ctypes.Structure):
            _fields_ = [
                ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT),
                ("uFlags", w.UINT), ("uCallbackMessage", w.UINT),
                ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
                ("dwState", w.DWORD), ("dwStateMask", w.DWORD),
                ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT),
                ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON),
            ]

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", w.HWND), ("message", w.UINT),
                ("wParam", w.WPARAM), ("lParam", w.LPARAM),
                ("time", w.DWORD), ("pt", w.POINT),
            ]

        class POINT(ctypes.Structure):
            _fields_ = [("x", w.LONG), ("y", w.LONG)]

        self._WNDCLASSW, self._NID, self._MSG, self._POINT = WNDCLASSW, NID, MSG, POINT
        u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        u.CreateWindowExW.argtypes = [
            w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        u.CreateWindowExW.restype = w.HWND
        u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.DefWindowProcW.restype = ctypes.c_ssize_t
        u.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT,
                                 ctypes.c_int, ctypes.c_int, w.UINT]
        u.LoadImageW.restype = w.HICON
        u.LoadIconW.argtypes = [w.HINSTANCE, w.LPCWSTR]
        u.LoadIconW.restype = w.HICON
        u.CreatePopupMenu.restype = w.HMENU
        u.AppendMenuW.argtypes = [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]
        u.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
        u.TrackPopupMenu.argtypes = [w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, w.HWND, w.LPVOID]
        u.TrackPopupMenu.restype = ctypes.c_int
        u.DestroyMenu.argtypes = [w.HMENU]
        u.SetForegroundWindow.argtypes = [w.HWND]
        u.PeekMessageW.argtypes = [ctypes.POINTER(MSG), w.HWND, w.UINT, w.UINT, w.UINT]
        u.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
        u.DestroyWindow.argtypes = [w.HWND]
        k = ctypes.windll.kernel32
        k.GetModuleHandleW.argtypes = [w.LPCWSTR]
        k.GetModuleHandleW.restype = w.HINSTANCE
        self._kernel32 = k
        self._shell_notify.argtypes = [w.DWORD, ctypes.c_void_p]
        self._shell_notify.restype = w.BOOL

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == self._wm_tray:
            ev = lparam & 0xFFFF
            if ev in (0x0202, 0x0203):  # WM_LBUTTONUP / WM_LBUTTONDBLCLK
                self.app._restore_from_tray()
            elif ev == 0x0205:  # WM_RBUTTONUP
                self._show_menu()
            return 0
        if msg == 0x0002:  # WM_DESTROY
            return 0
        try:
            return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        except Exception:  # noqa: BLE001
            return 0

    def _show_menu(self) -> None:
        try:
            u = self._user32
            menu = u.CreatePopupMenu()
            items = [
                (1, T("恢复窗口 (&R)")), (2, T("启动 DSH Web (&S)")),
                (3, T("重启 DSH (&T)")), (4, T("打开日志 (&L)")),
                (5, T("退出 (&Q)")),
            ]
            for cid, label in items:
                u.AppendMenuW(menu, 0x0000, cid, label)  # MF_STRING
            pt = self._POINT()
            u.GetCursorPos(ctypes.byref(pt))
            try:
                u.SetForegroundWindow(self.hwnd)
            except Exception:  # noqa: BLE001
                pass
            cmd = u.TrackPopupMenu(menu, 0x0100, pt.x, pt.y, 0, self.hwnd, None)  # TPM_RETURNCMD
            u.DestroyMenu(menu)
            if cmd == 1:
                self.app._restore_from_tray()
            elif cmd == 2:
                self.app.launch()
            elif cmd == 3:
                self.app._tray_restart_all()
            elif cmd == 4:
                self.app._tray_open_logs()
            elif cmd == 5:
                self.app._quit_app()
        except Exception:  # noqa: BLE001
            pass

    def create(self) -> bool:
        if not self.available or self.created:
            return self.created
        try:
            u = self._user32
            self._cb = self._WNDPROC(self._wndproc)
            wc = self._WNDCLASSW()
            wc.lpfnWndProc = self._cb
            wc.hInstance = self._kernel32.GetModuleHandleW(None)
            wc.lpszClassName = "DSHLauncherTrayWnd"
            try:
                u.RegisterClassW(ctypes.byref(wc))
            except Exception:  # noqa: BLE001
                pass  # 类已注册
            self.hwnd = u.CreateWindowExW(
                0, "DSHLauncherTrayWnd", "DSH Launcher Tray", 0,
                0, 0, 0, 0, -3, None, wc.hInstance, None)  # HWND_MESSAGE = -3
            nid = self._NID()
            nid.cbSize = ctypes.sizeof(self._NID)
            nid.hWnd = self.hwnd
            nid.uID = 1
            nid.uFlags = 0x1 | 0x2 | 0x4  # NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = self._wm_tray
            if self.ico_path and os.path.isfile(self.ico_path):
                try:
                    nid.hIcon = u.LoadImageW(None, self.ico_path, 1, 16, 16, 0x10)
                except Exception:  # noqa: BLE001
                    nid.hIcon = u.LoadIconW(None, 32512)
            else:
                nid.hIcon = u.LoadIconW(None, 32512)  # IDI_APPLICATION
            nid.szTip = APP_TITLE[:127]
            self._nid = nid
            self._shell_notify(0, ctypes.byref(nid))  # NIM_ADD
            self.created = True
            return True
        except Exception as exc:  # noqa: BLE001
            print("tray create failed:", exc)
            return False

    def ensure(self) -> bool:
        """确保托盘图标真实存在（explorer 重启会清空图标，用 NIM_MODIFY 探活并重建）。"""
        if not self.available:
            return False
        if not self.created:
            return self.create()
        try:
            if self._shell_notify(1, ctypes.byref(self._nid)):  # NIM_MODIFY 探活
                return True
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._shell_notify(0, ctypes.byref(self._nid)):  # NIM_ADD 重建
                return True
        except Exception:  # noqa: BLE001
            pass
        self.created = False
        return False

    def remove(self) -> None:
        if not self.created:
            return
        try:
            self._shell_notify(2, ctypes.byref(self._nid))  # NIM_DELETE
            self._user32.DestroyWindow(self.hwnd)
        except Exception:  # noqa: BLE001
            pass
        self.created = False

    def pump(self) -> None:
        """在 tkinter 的 after 回调中泵送 Windows 消息（不要另起线程）。"""
        if not self.created or not self.available:
            return
        try:
            u = self._user32
            msg = self._MSG()
            while u.PeekMessageW(ctypes.byref(msg), self.hwnd, 0, 0, 0x0001):  # PM_REMOVE
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        except Exception:  # noqa: BLE001
            pass
        # 定时探活：explorer 重启后自动恢复托盘图标，避免「记忆」脱节。
        self._probe_tick = getattr(self, "_probe_tick", 0) + 1
        if self._probe_tick >= 50:  # 每 50 次 ≈ 4 秒
            self._probe_tick = 0
            self.ensure()


class FlowFrame(ttk.Frame):
    """自动换行的工具条容器：窄屏时按钮/控件自动折行，不再被挤出窗口。"""

    def __init__(self, master: Any, gap_x: int = 6, gap_y: int = 5, **kw: Any) -> None:
        kw.setdefault("height", 1)
        super().__init__(master, **kw)
        self._gap_x, self._gap_y = gap_x, gap_y
        self._last_w, self._last_h = 0, 0
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.bind("<Configure>", self._reflow)

    def _reflow(self, _event: Any = None) -> None:
        if getattr(self, "_reflowing", False):
            return
        w = self.winfo_width()
        if w <= 20:
            return
        sizes = [(c, c.winfo_reqwidth(), c.winfo_reqheight()) for c in self.winfo_children()]
        sig = tuple((id(c), cw, ch) for c, cw, ch in sizes)
        if w == self._last_w and sig == getattr(self, "_last_sig", None):
            return
        self._reflowing = True
        self._last_w = w
        self._last_sig = sig
        x = y = row_h = 0
        for child, cw, ch in sizes:
            if x + cw > w and x > 0:
                x = 0
                y += row_h + self._gap_y
                row_h = 0
            if not getattr(child, "_flow_bound", False):
                child._flow_bound = True
                child.bind("<Configure>", lambda _e: self._reflow(), add="+")
            child.place(x=x, y=y)
            x += cw + self._gap_x
            row_h = max(row_h, ch)
        h = max(y + row_h, 1)
        if h != self._last_h:
            self._last_h = h
            self.configure(height=h)
        self._reflowing = False


class ScrollFrame(ttk.Frame):
    """带纵向滚动条的容器：低分辨率下内容不被裁切。"""

    def __init__(self, master: Any, **kw: Any) -> None:
        super().__init__(master, **kw)
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0,
                                bg=THEMES[DEFAULT_THEME]["BG"])
        self.scroll_canvas = self.canvas
        sb = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        self.sb = sb
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.inner = ttk.Frame(self.canvas, style="CardFlat.TFrame")
        self.canvas._scroll_frame = self
        self.inner._scroll_frame = self
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor=tk.NW)
        self.inner.bind("<Configure>", lambda _e: self._sync())
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        # 不再 bind_all：只绑定自身画布，避免滚轮带动所有页面一起滚动
        self.canvas.bind("<MouseWheel>", self._on_wheel, add="+")
        self.canvas.bind("<Button-4>", self._on_wheel, add="+")
        self.canvas.bind("<Button-5>", self._on_wheel, add="+")

    def _on_wheel(self, event: Any) -> None:
        """仅当鼠标确实位于本滚动区内才滚动本区。"""
        w = self.winfo_containing(event.x_root, event.y_root) or getattr(event, "widget", None)
        cur = w
        inside = False
        while cur is not None:
            if cur is self or cur is self.canvas or cur is self.inner or getattr(cur, "_scroll_frame", None) is self:
                inside = True
                break
            cur = getattr(cur, "master", None)
        if not inside or not self.winfo_ismapped():
            return
        delta = (1 if getattr(event, "num", 0) == 5 else -1) if not getattr(event, "delta", 0) \
            else (-1 if event.delta < 0 else 1)
        self.canvas.yview_scroll(delta, "units")
        return "break"

    def _sync(self) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._update_scrollbar()

    def _on_canvas_configure(self, event: Any) -> None:
        # 让 inner 至少铺满画布高度，内部 expand=True 的表格/列表才能占满整屏
        need_h = max(event.height, self.inner.winfo_reqheight())
        self.canvas.itemconfigure(self._win, width=event.width, height=need_h)
        self._sync()

    def _update_scrollbar(self) -> None:
        """内容能完整显示时自动隐藏滚动条，减少视觉干扰。"""
        bbox = self.canvas.bbox("all")
        need = bool(bbox and bbox[3] > self.canvas.winfo_height() + 2)
        if need and not self.sb.winfo_ismapped():
            self.sb.pack(side=tk.RIGHT, fill=tk.Y)
        elif not need and self.sb.winfo_ismapped():
            self.sb.pack_forget()


def bind_wraplength(widget: tk.Widget, master: tk.Widget, pad: int = 8) -> None:
    """让标签的换行宽度随容器宽度变化，避免固定 wraplength 在窄屏溢出。"""
    def _on_configure(event: Any) -> None:
        try:
            widget.configure(wraplength=max(120, event.width - pad))
        except Exception:  # noqa: BLE001
            pass
    master.bind("<Configure>", _on_configure, add="+")


def center_dialog(dlg: tk.Toplevel, width: int, height: int,
                  min_w: int = 360, min_h: int = 240) -> None:
    """按当前屏幕尺寸约束并居中对话框，保证低分辨率下完整可见。"""
    try:
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        w = max(min(min_w, sw - 40), min(width, sw - 40))
        h = max(min(min_h, sh - 60), min(height, sh - 60))
        dlg.minsize(min(min_w, sw - 40), min(min_h, sh - 60))
        dlg.resizable(True, True)
        dlg.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2),
                                      max(0, (sh - h) // 2 - 10)))
    except Exception:  # noqa: BLE001
        pass


class LauncherApp(tk.Tk):
    def __init__(self, tray_only: bool = False) -> None:
        super().__init__()
        self._tray_only = tray_only
        self.title(APP_TITLE)
        self.minsize(760, 520)
        # 按屏幕自适应：小屏（如 1366x768 / 1280x720）也能完整显示，大屏更舒展。
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w = min(1280, max(860, sw - 80))
            h = min(820, max(560, sh - 120))
            self.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 2 - 20)))
        except Exception:  # noqa: BLE001
            self.geometry("1180x760")

        self.presets = load_presets()
        self.profiles = discover_profiles()
        self.profile_overrides: Dict[str, str] = {}
        self.selected_index = tk.IntVar(value=0)
        self.launch_after_save = False
        self._real_indices: List[int] = list(range(len(self.presets)))
        self._meta_override = self._load_meta_override()  # pid -> {description, homepage}
        # 窗口左上角图标：由太阳logo.png 生成 ICO（纯标准库，运行时生成）
        # 原 PNG 含 iCCP chunk，tk.PhotoImage 会打印 libpng sRGB 警告；
        # 先剥离 iCCP 生成干净 PNG 供界面与 ICO 使用（临时文件，不污染仓库）。
        png_path = os.path.join(HERE, "太阳logo.png")
        try:
            import tempfile
            self._logo_clean = os.path.join(tempfile.gettempdir(), "dsh_launcher_logo_clean.png")
            if not _strip_iccp_png(png_path, self._logo_clean):
                self._logo_clean = png_path
        except Exception:  # noqa: BLE001
            self._logo_clean = png_path
        ico_path = os.path.join(HERE, "太阳logo.ico")
        if os.path.isfile(png_path):
            _make_ico_from_png(self._logo_clean, ico_path)
        self._ico_path = ico_path if os.path.isfile(ico_path) else ""
        if self._ico_path:
            try:
                self.iconbitmap(self._ico_path)
            except Exception:  # noqa: BLE001
                pass
        self.tray = TrayIcon(self, self._ico_path)
        s = load_settings()
        self.close_to_tray_var = tk.BooleanVar(value=bool(s.get("close_to_tray", True)))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._after_tray = None
        self._theme_name = load_theme_name()
        # 启动时即建立托盘图标（不再等到首次关闭才建），避免内存标志与真实图标脱节。
        if self.tray.available and self.close_to_tray_var.get():
            self.tray.create()
        if tray_only and self.tray.available:
            self.tray.create()  # 托盘自启模式：无论设置如何都必须有托盘图标
        self._schedule_tray_pump()

        self._build_style()
        self._build_ui()
        # 鼠标滚轮只滚动指针所在区域（由 _on_app_wheel 分派）
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind(ev, self._on_app_wheel, add="+")
        global CMD_TRACE
        CMD_TRACE = self.emit_cmd
        if tray_only:
            # 开机托盘模式：不打开界面、不弹提示、不主动发起 npm 网络请求。
            self.withdraw()
        else:
            self._start_version_check()
        if hasattr(self, "autostart_status_var"):
            self._refresh_status()
        self._populate_list()
        if self.preset_listbox.size():
            self.preset_listbox.selection_set(0)
            self._on_select()

    def start_tray_autostart(self, cfg: Dict[str, Any]) -> None:
        """开机托盘模式入口：按配置静默拉起 dsh，仅托盘图标常驻。"""
        name = cfg.get("preset", "")
        idx = next((i for i, p in enumerate(self.presets) if p.name == name), None)
        if idx is None:
            idx = 0
        if idx is not None and idx < self.preset_listbox.size():
            self.preset_listbox.selection_clear(0, tk.END)
            self.preset_listbox.selection_set(idx)
            self._on_select()
        port = str(cfg.get("port") or "").strip()
        if port:
            self.port_var.set(port)
        if cfg.get("no_open") is not None:
            self.no_open_var.set(bool(cfg.get("no_open")))
        self.withdraw()
        trace_cmd("开机托盘启动", T("仅系统托盘常驻，后台启动 DSH Web"), "info")
        self.launch(silent=True)

    # ---- 系统托盘 / 关闭行为 ----
    def _schedule_tray_pump(self) -> None:
        if self.tray.available:
            self._after_tray = self.after(80, self._pump_tray)

    def _pump_tray(self) -> None:
        try:
            if not self.winfo_exists():
                return
            self.tray.pump()
            self._after_tray = self.after(80, self._pump_tray)
        except tk.TclError:
            pass

    def _restore_from_tray(self) -> None:
        try:
            self.deiconify()
            self.lift()
            self.attributes("-topmost", True)
            self.after(200, lambda: self.attributes("-topmost", False))
            self.focus_force()
        except tk.TclError:
            pass

    def _on_close(self) -> None:
        # 默认隐藏到托盘；设置里可改为直接退出。
        if self.tray.available and self.close_to_tray_var.get():
            # 每次关闭都探活，确保图标真实存在（explorer 重启会清空图标）。
            if not self.tray.ensure():
                self._quit_app()
                return
            self.withdraw()
        else:
            self._quit_app()

    def _quit_app(self) -> None:
        global CMD_TRACE
        CMD_TRACE = None
        self.tray.remove()
        if self._after_tray is not None:
            try:
                self.after_cancel(self._after_tray)
            except Exception:  # noqa: BLE001
                pass
        self.destroy()

    def _tray_restart_all(self) -> None:
        """托盘菜单：重启所有运行中的 dsh 进程（先杀进程树，再按原命令行拉起）。"""
        procs = list_dsh_processes()
        if not procs:
            messagebox.showinfo(APP_TITLE, T("未发现运行中的 dsh 进程。"))
            return
        if not messagebox.askyesno(
                APP_TITLE, T("将重启所有运行中的 dsh 进程（含其子进程）。继续？")):
            return
        errs = []
        for d in procs:
            pid = str(d.get("Pid", ""))
            cmd = str(d.get("Cmd", ""))
            ok, msg = kill_process_tree(pid)
            if not ok:
                errs.append(f"PID {pid}: {msg[:200]}")
                continue
            time.sleep(0.6)
            ok2, msg2 = restart_process(cmd, bool(self.show_console_var.get()))
            if not ok2:
                errs.append(f"PID {pid}: {msg2[:200]}")
        if errs:
            messagebox.showerror(APP_TITLE, T("部分进程重启失败：\n") + "\n".join(errs))
        else:
            messagebox.showinfo(APP_TITLE, T("已重启所有 dsh 进程。"))

    def _tray_open_logs(self) -> None:
        """托盘菜单：恢复窗口并切到日志核对页。"""
        self._restore_from_tray()
        if hasattr(self, "_log_tab"):
            try:
                self.notebook.select(self._log_tab)
                self._refresh_log_view()
            except Exception:  # noqa: BLE001
                pass

    def _on_close_action_change(self) -> None:
        s = load_settings()
        s["close_to_tray"] = bool(self.close_to_tray_var.get())
        save_settings(s)
        if not self.close_to_tray_var.get() and self.tray.created:
            self.tray.remove()

    # ---- 主题 / 布局 ----
    def _on_app_wheel(self, event: Any) -> Optional[str]:
        """滚轮分派：只滚动鼠标所在的一个控件/滚动区，避免所有页面同时滚动。"""
        w = self.winfo_containing(event.x_root, event.y_root) or getattr(event, "widget", None)
        cur = w
        while cur is not None:
            cls = cur.winfo_class()
            if cls in ("Text", "Listbox", "Treeview", "TCombobox", "Spinbox"):
                return None  # 这些控件已有自身的类绑定，只滚自己
            sf = getattr(cur, "_scroll_frame", None)
            if sf is not None:
                if getattr(event, "widget", None) is not sf.canvas:
                    delta = (1 if getattr(event, "num", 0) == 5 else -1) \
                        if not getattr(event, "delta", 0) \
                        else (-1 if event.delta < 0 else 1)
                    sf.canvas.yview_scroll(delta, "units")
                return "break"
            cur = getattr(cur, "master", None)
        return None

    def _build_style(self) -> None:
        """按当前经典配色方案重建样式；只改颜色，不改任何尺寸/字号/间距。"""
        name = getattr(self, "_theme_name", None) or load_theme_name()
        self._theme_name = name
        p = THEMES.get(name, THEMES[DEFAULT_THEME])
        self._palette = p
        bd = p["BORDER_DARK"]
        BG, CARD, ELEV, BORDER = p["BG"], p["CARD"], p["ELEV"], p["BORDER"]
        TEXT, MUTED, ACCENT = p["TEXT"], p["MUTED"], p["ACCENT"]
        OK, WARN, ERR = p["OK"], p["WARN"], p["ERR"]
        self.configure(bg=BG)
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=BG, foreground=TEXT, font=("Microsoft YaHei UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("TLabelframe", background=CARD, bordercolor=BORDER, relief=tk.SOLID)
        style.configure("TLabelframe.Label", background=CARD, foreground=TEXT,
                        font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Title.TLabel", background=CARD, foreground=TEXT,
                        font=("Microsoft YaHei UI", 14, "bold"))
        style.configure("Sub.TLabel", background=BG, foreground=MUTED,
                        font=("Microsoft YaHei UI", 10))
        style.configure("CardSub.TLabel", background=CARD, foreground=MUTED,
                        font=("Microsoft YaHei UI", 10))
        style.configure("Section.TLabel", background=BG, foreground=TEXT,
                        font=("Microsoft YaHei UI", 11, "bold"))
        style.configure("Card.TLabel", background=CARD, foreground=TEXT)
        style.configure("CardTitle.TLabel", background=CARD,
                         foreground=p["TITLE_FG"] if "TITLE_FG" in p else _blend(TEXT, ACCENT, 0.28),
                         font=("Microsoft YaHei UI", 11, "bold"))
        style.configure("ChannelName.TLabel", background=CARD, foreground=ACCENT,
                        font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("ChannelVer.TLabel", background=CARD, foreground=TEXT,
                        font=("Microsoft YaHei UI", 13, "bold"))
        style.configure("ChannelTime.TLabel", background=CARD, foreground=MUTED,
                        font=("Microsoft YaHei UI", 10))
        style.configure("New.TLabel", background=CARD, foreground=WARN,
                        font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Ok.TLabel", background=CARD, foreground=OK,
                        font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Panel.TFrame", background=CARD, relief=tk.SOLID,
                        borderwidth=2, bordercolor=p["BORDER_DARK"])
        style.configure("Card.TFrame", background=CARD, relief=tk.SOLID,
                        borderwidth=1, bordercolor=bd)
        style.configure("CardFlat.TFrame", background=CARD)
        style.configure("Elev.TFrame", background=ELEV)
        # 普通按钮：独立底色 + 实线边框 + 悬停高亮，确保一眼能看出是可点击按钮
        style.configure("TButton", padding=(11, 5), background=p["BTN_BG"],
                         foreground=TEXT, bordercolor=bd, relief=tk.SOLID,
                         borderwidth=1, width=-2)
        style.map("TButton",
                  background=[("active", p["BTN_HOVER"]), ("pressed", p["BTN_PRESS"]),
                              ("disabled", ELEV)],
                  bordercolor=[("active", ACCENT), ("pressed", ACCENT), ("disabled", BORDER)],
                  foreground=[("disabled", p["DISABLED_FG"])])
        style.configure("Accent.TButton", font=("Microsoft YaHei UI", 10, "bold"),
                         background=p["BTN_ACC_BG"], foreground=p["BTN_ACC_FG"],
                         bordercolor=p["BTN_ACC_BORDER"], relief=tk.SOLID,
                         borderwidth=1, padding=(14, 6))
        style.map("Accent.TButton",
                  background=[("active", p["BTN_ACC_ACTIVE"]),
                              ("pressed", p["BTN_ACC_PRESS"]),
                              ("disabled", p["BTN_ACC_DISABLED"])],
                  foreground=[("disabled", p["DISABLED_FG"])])
        style.configure("Soft.TButton", background=p["BTN_BG"], bordercolor=bd,
                         foreground=TEXT, relief=tk.SOLID, borderwidth=1, padding=(9, 4))
        style.map("Soft.TButton", background=[("active", p["BTN_HOVER"]),
                                              ("pressed", p["BTN_PRESS"])],
                  bordercolor=[("active", ACCENT)])
        style.configure("TEntry", padding=4, fieldbackground=p["ENTRY_BG"],
                         foreground=TEXT, bordercolor=bd, relief=tk.SOLID,
                         borderwidth=1, insertcolor=TEXT)
        style.map("TEntry", bordercolor=[("focus", ACCENT)])
        style.configure("TCombobox", padding=4, fieldbackground=p["ENTRY_BG"],
                         foreground=TEXT, background=p["BTN_BG"], bordercolor=bd,
                         arrowcolor=TEXT, relief=tk.SOLID, borderwidth=1)
        style.map("TCombobox", fieldbackground=[("readonly", p["ENTRY_BG"])],
                   foreground=[("readonly", TEXT)], bordercolor=[("focus", ACCENT)])
        style.configure("TCheckbutton", background=BG, foreground=TEXT,
                         selectcolor=p["ENTRY_BG"], indicatorcolor=bd)
        style.map("TCheckbutton", background=[("active", BG)],
                    foreground=[("disabled", p["DISABLED_FG"])])
        style.configure("TRadiobutton", background=CARD, foreground=TEXT,
                         selectcolor=p["ENTRY_BG"], indicatorcolor=bd)
        style.map("TRadiobutton", background=[("active", CARD)])
        style.configure("Treeview", background=CARD, fieldbackground=CARD,
                         foreground=TEXT, rowheight=26, bordercolor=bd,
                         relief=tk.SOLID, borderwidth=1)
        style.configure("Treeview.Heading", background=ELEV, foreground=TEXT,
                         font=("Microsoft YaHei UI", 9, "bold"),
                         bordercolor=bd, relief=tk.SOLID, borderwidth=1)
        style.map("Treeview", background=[("selected", p["SEL_BG"])],
                   foreground=[("selected", TEXT)])
        style.configure("TNotebook", background=BG, tabmargins=(0, 4, 0, 0),
                        bordercolor=BORDER)
        style.configure("TNotebook.Tab", padding=(14, 7), background=CARD,
                          foreground=MUTED, bordercolor=bd, borderwidth=1,
                          font=("Microsoft YaHei UI", 10))
        # clam 主题默认给选中态 padding=(6,4,6,2)，导致点击后选项卡变小；
        # 显式锁定所有状态的 padding 与 lightcolor，保证选中前后尺寸完全一致。
        tab_pad = (14, 7)
        style.map("TNotebook.Tab",
                  background=[("selected", p["TAB_SEL_BG"])],
                  foreground=[("selected", p["TAB_SEL_FG"])],
                  padding=[("selected", tab_pad), ("!selected", tab_pad)],
                   lightcolor=[("selected", bd), ("!selected", bd)])
        # 配置文件二级选项卡数量多，缩紧内边距与字号避免标签被裁切
        style.configure("Files.TNotebook", background=BG, tabmargins=(0, 3, 0, 0),
                        bordercolor=BORDER)
        style.configure("Files.TNotebook.Tab", padding=(5, 4), background=CARD,
                        foreground=MUTED, bordercolor=bd, borderwidth=1,
                        font=("Microsoft YaHei UI", 8))
        style.map("Files.TNotebook.Tab",
                  background=[("selected", p["TAB_SEL_BG"])],
                  foreground=[("selected", p["TAB_SEL_FG"])],
                  padding=[("selected", (5, 4)), ("!selected", (5, 4))],
                  lightcolor=[("selected", bd), ("!selected", bd)])
        style.configure("TPanedwindow", background=BG)
        style.configure("Vertical.TScrollbar", background=p["SCROLL_BG"],
                         troughcolor=p["SCROLL_TROUGH"], arrowcolor=p["SCROLL_ARROW"],
                         bordercolor=BORDER)
        style.configure("Horizontal.TScrollbar", background=p["SCROLL_BG"],
                         troughcolor=p["SCROLL_TROUGH"], arrowcolor=p["SCROLL_ARROW"],
                         bordercolor=BORDER)
        self._apply_dynamic_colors()

    def _apply_dynamic_colors(self) -> None:
        """同步更新非 ttk 控件（tk.Text / Listbox / 手写前景色）的颜色。"""
        p = self._palette
        for name, kwargs in (
            ("preset_listbox", dict(bg=p["LIST_BG"], fg=p["LIST_FG"],
                                    selectbackground=p["LIST_SEL_BG"],
                                    selectforeground=p["LIST_SEL_FG"])),
            ("patch_list", dict(bg=p["LIST_BG"], fg=p["LIST_FG"],
                                selectbackground=p["LIST_SEL_BG"],
                                selectforeground=p["LIST_SEL_FG"],
                                highlightbackground=p["BORDER"])),
            ("cmd_text", dict(background=p["PREVIEW_BG"], foreground=p["PREVIEW_FG"],
                              insertbackground=p["PREVIEW_FG"],
                              highlightbackground=p["BORDER"])),
            ("run_text", dict(bg=p["RUN_BG"], fg=p["RUN_FG"],
                              insertbackground=p["RUN_FG"])),
            ("plugin_desc_label", dict(foreground=p["MUTED"])),
            ("home_link", dict(foreground=p["LINK"])),
        ):
            w = getattr(self, name, None)
            if w is not None and w.winfo_exists():
                try:
                    w.configure(**kwargs)
                except Exception:  # noqa: BLE001
                    pass
        rt = getattr(self, "run_text", None)
        if rt is not None and rt.winfo_exists():
            for tag, key in (("ok", "RUN_OK"), ("err", "RUN_ERR"), ("warn", "RUN_WARN"),
                             ("info", "RUN_INFO"), ("time", "RUN_TIME"), ("dsh", "RUN_INFO")):
                 rt.tag_configure(tag, foreground=p[key])
        sc = getattr(self, "scroll_canvas", None)
        if sc is not None and sc.winfo_exists():
            try:
                sc.configure(bg=p["BG"])
            except Exception:  # noqa: BLE001
                pass

    def _on_theme_change(self, _event: Any = None) -> None:
        """切换配色方案：即时生效并保存，不改窗口/控件尺寸。"""
        val = self.theme_var.get()
        name = val if val in THEMES else next(
            (k for k, v in THEME_EN.items() if v == val), "")
        if name not in THEMES:
            return
        self._theme_name = name
        save_theme_name(name)
        self._build_style()
        trace_cmd(T("切换配色：%s") % name, T("已生效并保存"), "ok")

    def _build_ui(self) -> None:
        main = ttk.Frame(self, padding=(12, 8, 12, 8))
        main.pack(fill=tk.BOTH, expand=True)

        # 顶部标题栏：副标题紧跟标题，单行紧凑，把空间让给功能区
        header = ttk.Frame(main)
        header.pack(fill=tk.X, pady=(0, 5))
        header.configure(style="Panel.TFrame")
        head_inner = ttk.Frame(header, style="CardFlat.TFrame", padding=(10, 4))
        head_inner.pack(fill=tk.X)
        png_path = getattr(self, "_logo_clean", os.path.join(HERE, "太阳logo.png"))
        if os.path.isfile(png_path):
            try:
                self.logo_img = tk.PhotoImage(file=png_path).subsample(8, 8)
                ttk.Label(head_inner, image=self.logo_img, style="Card.TLabel").pack(
                    side=tk.LEFT, padx=(0, 6))
            except Exception:  # noqa: BLE001
                pass
        title_box = ttk.Frame(head_inner, style="CardFlat.TFrame")
        title_box.pack(side=tk.LEFT, fill=tk.X, expand=True)
        trow = ttk.Frame(title_box, style="CardFlat.TFrame")
        trow.pack(fill=tk.X)
        ttk.Label(trow, text=T("DSH Web 配置启动器"), style="Title.TLabel").pack(side=tk.LEFT)
        self.version_var = tk.StringVar(value=T("DSH 版本检查中…"))
        self.version_label = ttk.Label(head_inner, textvariable=self.version_var,
                                       style="CardSub.TLabel")
        self.lang_var = tk.StringVar(value="中文" if LANG == "zh" else "English")
        lang_cb = ttk.Combobox(head_inner, textvariable=self.lang_var,
                               values=["中文", "English"], state="readonly", width=8)
        lang_cb.bind("<<ComboboxSelected>>", self._on_language_change)
        theme_labels = list(THEMES.keys()) if LANG == "zh" else [THEME_EN[k] for k in THEMES]
        self.theme_var = tk.StringVar(value=(
            self._theme_name if LANG == "zh" else THEME_EN.get(self._theme_name, self._theme_name)))
        theme_cb = ttk.Combobox(head_inner, textvariable=self.theme_var,
                                values=theme_labels, state="readonly", width=14)
        theme_cb.bind("<<ComboboxSelected>>", self._on_theme_change)
        self.check_update_btn = ttk.Button(head_inner, text=T("检查更新"),
                                           command=self._on_update_dsh_click)
        self.restart_dsh_btn = ttk.Button(head_inner, text=T("重启 DSH"),
                                          style="Soft.TButton", command=self._restart_dsh)
        self.launch_btn = ttk.Button(head_inner, text=T("启动 DSH"),
                                     style="Accent.TButton", command=self.launch)
        # side=RIGHT 的 pack 顺序与视觉顺序相反：
        # 视觉：本机版本 → 检查更新 → 主题 → 语言 → 重启 DSH → 启动 DSH
        self.launch_btn.pack(side=tk.RIGHT, padx=(6, 0))
        self.restart_dsh_btn.pack(side=tk.RIGHT, padx=(6, 0))
        lang_cb.pack(side=tk.RIGHT)
        theme_cb.pack(side=tk.RIGHT, padx=(4, 0))
        self.check_update_btn.pack(side=tk.RIGHT, padx=(6, 0))
        self.version_label.pack(side=tk.RIGHT, padx=(8, 0))
        self._head_theme_cb = theme_cb
        self._head_lang_cb = lang_cb

        if getattr(self, "_dsh_updating", False):
            self.version_var.set(T("正在更新 DSH…"))
            self.check_update_btn.configure(state=tk.DISABLED)

        # 主体：全宽选项卡，一眼可见所有功能
        self.notebook = ttk.Notebook(main)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        self._tab_defs: list[tuple[Any, str, Any]] = []

        def _add_tab(label: str, builder: Any) -> Any:
            tab = ttk.Frame(self.notebook, padding=(8, 6), style="Panel.TFrame")
            self.notebook.add(tab, text=T(label))
            sf = ScrollFrame(tab)
            sf.pack(fill=tk.BOTH, expand=True)
            builder(sf.inner)
            self._tab_defs.append((tab, label, builder))
            return tab

        self.tab_presets = _add_tab(" 预设配置 ", self._build_presets_tab)
        self.tab_launch = _add_tab(" 启动 ", self._build_launch_tab)
        _add_tab(" 插件与功能配置 ", self._build_plugins_tab)
        _add_tab(" 进程与后台 ", self._build_manage_tab)
        _add_tab(" 开机启动与服务 ", self._build_boot_service_tab)
        _add_tab(" 配置整理 ", self._build_organizer_tab)
        self.tab_files = _add_tab(" 编辑预设文件 ", self._build_config_files_tab)
        _add_tab(" 日志核对 ", self._build_log_tab)
        _add_tab(" 常用命令 ", self._build_commands_tab)
        self.tab_run = _add_tab(" 运行输出 ", self._build_run_tab)
        _add_tab(" 关于 ", self._build_about_tab)
        self.notebook.select(self.tab_launch)
        self.bind("<Configure>", self._adapt_density, add="+")
        self.after(150, self._adapt_density)

        if getattr(self, "_version_result", None):
            self._on_version_checked(*self._version_result)

    def _adapt_density(self, _event: Any = None) -> None:
        """按窗口宽度自适应选项卡密度，默认一屏显示所有功能。"""
        w = self.winfo_width()
        if w < 400:
            return
        mode = "narrow" if w < 960 else ("medium" if w < 1180 else "wide")
        if mode == getattr(self, "_density_mode", ""):
            return
        self._density_mode = mode
        if mode == "narrow":
            pad, font_sz = (6, 4), 9
            short = {
                " 预设配置 ": " 预设 ", " 插件与功能配置 ": " 插件 ",
                " 进程与后台 ": " 进程 ", " 开机启动与服务 ": " 开机/服务 ",
                " 配置整理 ": " 配置整理 ", " 编辑预设文件 ": " 编辑文件 ",
                " 日志核对 ": " 日志 ", " 常用命令 ": " 命令 ",
                " 运行输出 ": " 输出 ",
            }
        elif mode == "medium":
            pad, font_sz = (9, 5), 9
            short = {
                " 插件与功能配置 ": " 插件与功能 ", " 开机启动与服务 ": " 开机与服务 ",
                " 编辑预设文件 ": " 编辑文件 ",
            }
        else:
            pad, font_sz = (12, 6), 10
            short = {}
        style = ttk.Style(self)
        style.configure("TNotebook.Tab", padding=pad,
                        font=("Microsoft YaHei UI", font_sz))
        style.map("TNotebook.Tab",
                  padding=[("selected", pad), ("!selected", pad)])
        for tab, label, _builder in getattr(self, "_tab_defs", []):
            self.notebook.tab(tab, text=T(short.get(label, label)))
        self.check_update_btn.configure(text=T("更新" if mode == "narrow" else "检查更新"))
        if mode == "narrow":
            self._head_theme_cb.configure(width=8)
            self._head_lang_cb.configure(width=5)
        else:
            self._head_theme_cb.configure(width=14)
            self._head_lang_cb.configure(width=8)
        self._set_version_text()

    def _rebuild_channel_cards(self) -> None:
        """按窗口宽度把 latest / next / alpha 排成 3 列或 1 列卡片，含直接更新按钮。"""
        grid = getattr(self, "channel_grid", None)
        if grid is None or not grid.winfo_exists():
            return
        w = grid.winfo_width()
        if w < 50:
            return
        cols = 3 if w >= 720 else 1
        if cols == getattr(self, "_channel_cols", 0):
            return
        self._channel_cols = cols
        for child in grid.winfo_children():
            child.destroy()
        local = (getattr(self, "_version_result", None) or ("", {}))[0]
        channels = (getattr(self, "_version_result", None) or ("", {}))[1] or {}
        for idx, ch in enumerate(DSH_CHANNELS):
            card = ttk.Frame(grid, style="Card.TFrame", padding=(10, 8))
            card.grid(row=idx // cols, column=idx % cols, sticky="nsew",
                      padx=(0 if idx % cols == cols - 1 else 8, 0),
                      pady=(0 if idx // cols == 0 else 8, 0))
            grid.columnconfigure(idx % cols, weight=1)
            info = channels.get(ch) or {}
            ver = info.get("version", "")
            pub = info.get("published", "")
            top = ttk.Frame(card, style="Card.TFrame")
            top.pack(fill=tk.X)
            ttk.Label(top, text=ch.upper(), style="ChannelName.TLabel").pack(side=tk.LEFT)
            if ver and local:
                tv, tl = _version_tuple(ver), _version_tuple(local)
                if tv > tl:
                    badge, bstyle = T("可更新"), "New.TLabel"
                elif tv == tl:
                    badge, bstyle = T("当前版本"), "Ok.TLabel"
                else:
                    badge, bstyle = T("旧版本"), "ChannelTime.TLabel"
            else:
                badge, bstyle = T("待查询"), "ChannelTime.TLabel"
            ttk.Label(top, text=badge, style=bstyle).pack(side=tk.RIGHT)
            ttk.Label(card, text=ver or T("暂无版本"), style="ChannelVer.TLabel").pack(
                anchor=tk.W, pady=(2, 0))
            ttk.Label(card, text=T("发布时间：%s") % (pub or T("未知")),
                      style="ChannelTime.TLabel").pack(anchor=tk.W, pady=(1, 4))
            btn = ttk.Button(card, text=T("更新到此版本"), style="Soft.TButton",
                             command=lambda c=ch: self._confirm_channel_update_direct(c))
            btn.pack(anchor=tk.W)
            if not ver:
                btn.configure(state=tk.DISABLED)

    def _confirm_channel_update_direct(self, ch: str) -> None:
        """点击通道卡片上的「更新」按钮：直接确认并安装该通道，无需再弹选择框。"""
        result = getattr(self, "_version_result", None) or ("", {})
        local, channels = result if isinstance(result, tuple) else ("", {})
        info = (channels or {}).get(ch) or {}
        if not info.get("version"):
            messagebox.showwarning(APP_TITLE, T("该通道暂无可用版本，请先点击「检查更新」。"), parent=self)
            return
        self._dlg_channels = channels
        self._dlg_channel_var = tk.StringVar(value=ch)
        self._dlg_local = local
        self._confirm_channel_update()

    def _build_commands_tab(self, parent: ttk.Frame) -> None:
        """常用 DSH 命令页：分类展示、搜索、一键复制或执行（结果显示在运行输出）。"""
        bar = FlowFrame(parent, gap_x=8, gap_y=4)
        bar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(bar, text=T("搜索命令："), style="Section.TLabel")
        self.cmd_search_var = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.cmd_search_var, width=24)
        entry.pack(side=tk.LEFT)
        entry.bind("<KeyRelease>", lambda _e: self._populate_commands())
        ttk.Button(bar, text=T("重置搜索"), command=lambda: (
            self.cmd_search_var.set(""), self._populate_commands())).pack(side=tk.LEFT)
        ttk.Label(bar, text=T("含 <包名> 等占位符的命令仅支持复制后自行修改。"), style="Sub.TLabel")

        cols = ("category", "command", "desc")
        body = ttk.Frame(parent)
        body.pack(fill=tk.BOTH, expand=True)
        tree = ttk.Treeview(body, columns=cols, show="headings", height=12)
        tree.heading("category", text=T("分类"))
        tree.heading("command", text=T("命令"))
        tree.heading("desc", text=T("说明"))
        tree.column("category", width=90, minwidth=80, anchor=tk.W)
        tree.column("command", width=430, minwidth=220, anchor=tk.W, stretch=True)
        tree.column("desc", width=270, minwidth=160, anchor=tk.W, stretch=True)
        ysb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=tree.yview)
        xsb = ttk.Scrollbar(body, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        xsb.pack(side=tk.BOTTOM, fill=tk.X)
        tree.bind("<Double-Button-1>", lambda _e: self._copy_selected_command(tree))

        ops = FlowFrame(parent, gap_x=8, gap_y=4)
        ops.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(ops, text=T("复制选中命令"), command=lambda: self._copy_selected_command(tree)).pack(
            side=tk.LEFT, padx=(0, 6))
        ttk.Button(ops, text=T("在下方运行输出中执行"), style="Accent.TButton",
                   command=lambda: self._execute_selected_command(tree)).pack(side=tk.LEFT)
        self.cmd_tree = tree
        self._populate_commands()

    def _populate_commands(self) -> None:
        tree = getattr(self, "cmd_tree", None)
        if tree is None or not tree.winfo_exists():
            return
        kw = (getattr(self, "cmd_search_var", None) and self.cmd_search_var.get() or "").strip().lower()
        for item in tree.get_children():
            tree.delete(item)
        for cat, cmd, desc in DSH_COMMANDS:
            if kw and kw not in (cat + " " + cmd + " " + desc).lower():
                continue
            tree.insert("", tk.END, values=(cat, cmd, desc))

    def _selected_command(self) -> str:
        tree = getattr(self, "cmd_tree", None)
        if tree is None:
            return ""
        sel = tree.selection()
        return str(tree.item(sel[0], "values")[1]) if sel else ""

    def _copy_selected_command(self, tree: Optional[ttk.Treeview] = None) -> None:
        cmd = self._selected_command()
        if not cmd:
            messagebox.showinfo(APP_TITLE, T("请先选中一条命令。"), parent=self)
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(cmd)
            trace_cmd(cmd, T("已复制到剪贴板"), "ok")
        except Exception as exc:  # noqa: BLE001
            trace_cmd(cmd, f"{T('复制失败')}：{exc}", "err")

    def _execute_selected_command(self, tree: Optional[ttk.Treeview] = None) -> None:
        cmd = self._selected_command()
        if not cmd:
            messagebox.showinfo(APP_TITLE, T("请先选中一条命令。"), parent=self)
            return
        if "<" in cmd and ">" in cmd:
            messagebox.showwarning(APP_TITLE, T("该命令含占位符，请复制后替换再手动执行。"), parent=self)
            return
        if "npm install" in cmd and not messagebox.askokcancel(
                APP_TITLE, T("执行安装命令会更新 DSH 本体，运行中 DSH 进程需先结束。确定继续？"), parent=self):
            return
        q: "queue.Queue[Tuple[int, str, str]]" = queue.Queue()

        def worker() -> None:
            q.put(_run_ps(cmd, timeout=180, label=cmd))

        threading.Thread(target=worker, daemon=True, name="cmd-runner").start()

        def poll() -> None:
            try:
                rc, out, err = q.get_nowait()
            except queue.Empty:
                self.after(300, poll)
                return
            text = _clean_text((out + "\n" + err).strip(), 2000)
            trace_cmd(cmd, (T("完成") if rc == 0 else f"{T('退出码')} {rc}")
                      + (f"\n{text}" if text else ""), "ok" if rc == 0 else "warn")
        self.after(300, poll)
    # ---- 常显「运行输出」窗口 ----
    def _select_tab(self, tab: Any) -> None:
        try:
            self.notebook.select(tab)
        except Exception:  # noqa: BLE001
            pass

    def _build_run_tab(self, parent: ttk.Frame) -> None:
        box = ttk.Frame(parent, style="CardFlat.TFrame")
        box.pack(fill=tk.BOTH, expand=True)
        bar = FlowFrame(box, gap_x=8, gap_y=3, style="CardFlat.TFrame")
        bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(bar, text=T("运行输出 · 实时指令与结果"), style="CardTitle.TLabel")
        ttk.Label(bar, text=T("（所有按钮执行结果都会显示在此）"), style="CardSub.TLabel")
        self.bg_echo_var = tk.BooleanVar(value=True)
        self.bg_echo_var.trace_add("write", lambda *_a: self._toggle_bg_echo())
        ttk.Checkbutton(bar, text=T("记录后台 dsh 进程输出（echo 到本页）"),
                        variable=self.bg_echo_var).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(bar, text=T("复制"), style="Soft.TButton", command=self._copy_run_output)
        ttk.Button(bar, text=T("清空"), style="Soft.TButton", command=self._clear_run_output)
        ttk.Button(bar, text=T("打开运行日志"), style="Soft.TButton", command=self._open_run_log)

        body = ttk.Frame(box, style="CardFlat.TFrame")
        body.pack(fill=tk.BOTH, expand=True)
        p = self._palette
        self.run_text = tk.Text(body, height=12, wrap=tk.WORD, font=("Consolas", 9),
                                  bg=p["RUN_BG"], fg=p["RUN_FG"], insertbackground=p["RUN_FG"],
                                  relief=tk.FLAT, borderwidth=0, padx=10, pady=7)
        self.run_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        rysb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.run_text.yview)
        rysb.pack(side=tk.RIGHT, fill=tk.Y)
        self.run_text.configure(yscrollcommand=rysb.set)
        self.run_text.tag_configure("ok", foreground=p["RUN_OK"])
        self.run_text.tag_configure("err", foreground=p["RUN_ERR"])
        self.run_text.tag_configure("warn", foreground=p["RUN_WARN"])
        self.run_text.tag_configure("info", foreground=p["RUN_INFO"])
        self.run_text.tag_configure("time", foreground=p["RUN_TIME"])
        self.run_text.configure(state=tk.DISABLED)
        self.run_text.tag_configure("dsh", foreground=p["RUN_INFO"])
        self._append_run_output(
            f"[{datetime.now():%H:%M:%S}] {T('等待指令…')}", "info")
        self._log_read_offset = os.path.getsize(LOG_RUN) if os.path.isfile(LOG_RUN) else 0
        self._bg_echo_after = None
        self.after(900, self._poll_dsh_echo)

    def _toggle_bg_echo(self) -> None:
        if not hasattr(self, "bg_echo_var"):
            return
        on = self.bg_echo_var.get()
        if on and getattr(self, "_bg_echo_after", None) is None:
            self._log_read_offset = os.path.getsize(LOG_RUN) if os.path.isfile(LOG_RUN) else 0
            trace_cmd("后台 DSH 输出回显", T("后台 dsh 输出已开始回显。"), "ok")
            self.after(900, self._poll_dsh_echo)
        elif not on:
            if getattr(self, "_bg_echo_after", None) is not None:
                try:
                    self.after_cancel(self._bg_echo_after)
                except Exception:  # noqa: BLE001
                    pass
                self._bg_echo_after = None
            trace_cmd("后台 DSH 输出回显", T("后台 dsh 输出回显已关闭。"), "info")

    def _poll_dsh_echo(self) -> None:
        """定时把后台 dsh 写入 LOG_RUN 的新增输出 echo 到「运行输出」页。"""
        self._bg_echo_after = None
        if not hasattr(self, "bg_echo_var") or not self.bg_echo_var.get():
            return
        try:
            if os.path.isfile(LOG_RUN):
                size = os.path.getsize(LOG_RUN)
                off = getattr(self, "_log_read_offset", 0)
                if size > off:
                    with open(LOG_RUN, "rb") as fh:
                        fh.seek(off)
                        raw = fh.read(size - off)
                    self._log_read_offset = size
                    for line in _clean_text(raw.decode("utf-8", errors="replace"), 800).splitlines():
                        s = line.strip()
                        if not s:
                            continue
                        lvl = "err" if any(k in s.lower() for k in ("error", "failed", "exception")) else "dsh"
                        self._append_run_output(s, lvl)
                elif size < off:
                    self._log_read_offset = size
        except Exception:  # noqa: BLE001
            pass
        self._bg_echo_after = self.after(900, self._poll_dsh_echo)

    def _restart_dsh(self) -> None:
        """一键重启当前选中的（或首个）dsh 进程。"""
        if not hasattr(self, "proc_tree"):
            self._select_tab(self.tab_run)
            messagebox.showinfo(APP_TITLE, T("未找到运行中的 dsh 进程，请先点“启动 DSH Web”。"), parent=self)
            return
        self._refresh_processes(notify_empty=False)
        sel = self.proc_tree.selection()
        if not sel:
            children = self.proc_tree.get_children()
            sel = children[:1]
            if sel:
                self.proc_tree.selection_set(sel[0])
        if not sel:
            self._select_tab(self.tab_run)
            trace_cmd("重启 DSH", T("未找到运行中的 dsh 进程，请先点“启动 DSH Web”。"), "warn")
            return
        values = self.proc_tree.item(sel[0], "values")
        pid = str(values[0]) if len(values) > 0 else ""
        cmd = str(values[3]) if len(values) > 3 else ""
        if not messagebox.askyesno(APP_TITLE, T("重启会先强制停止当前选中的 dsh 进程（含子进程），再按原命令行重新启动。继续？"),
                                   parent=self):
            return
        self._select_tab(self.tab_run)
        trace_cmd(f"taskkill /PID {pid} /T /F", T("重启 DSH 进程"), "info")
        ok, msg = kill_process_tree(pid)
        if not ok:
            trace_cmd("重启 DSH", f"{T('重启 dsh 进程失败：')}{msg}", "err")
            return
        time.sleep(0.6)
        ok2, msg2 = restart_process(cmd, bool(getattr(self, "show_console_var", None)
                                              and self.show_console_var.get()))
        if not ok2:
            trace_cmd("重启 DSH", f"{T('重启 dsh 进程失败：')}{msg2}", "err")
            return
        trace_cmd("重启 DSH", T("已重启 dsh 进程（PID %s）。") % pid, "ok")
        self._refresh_processes(notify_empty=False)

    def emit_cmd(self, cmd: str, detail: str = "", level: str = "info") -> None:
        """供后台线程调用：把指令和结果写入常显窗口与运行日志文件。"""
        ts = datetime.now()
        line = f"[{ts:%H:%M:%S}] {_clean_text(cmd, 240)}"
        if detail:
            line += f"  →  {_clean_text(detail, 600)}"
        # 同步落盘到启动器运行日志，便于「日志核对」页回看
        try:
            with open(LOG_RUN, "a", encoding="utf-8") as fh:
                self._log_read_offset = fh.tell()
                fh.write(f"[{ts:%Y-%m-%d %H:%M:%S}] {line.split('] ', 1)[-1]}\n")
        except Exception:  # noqa: BLE001
            pass
        try:
            self.after(0, lambda: self._append_run_output(line, level))
        except Exception:  # noqa: BLE001
            pass

    def _append_run_output(self, line: str, level: str = "info") -> None:
        if not hasattr(self, "run_text"):
            return
        try:
            at_bottom = self.run_text.yview()[1] >= 0.97
            self.run_text.configure(state=tk.NORMAL)
            self.run_text.insert(tk.END, line + "\n", level if level in ("ok", "err", "warn") else "info")
            # 限制行数，避免长跑后内存增长
            if int(self.run_text.index("end-1c").split(".")[0]) > 600:
                self.run_text.delete("1.0", "200.0")
            self.run_text.configure(state=tk.DISABLED)
            if at_bottom:
                self.run_text.see(tk.END)
        except tk.TclError:
            pass

    def _toggle_run_panel(self) -> None:
        cur = self.run_height_var.get()
        nxt = 14 if cur == 7 else (3 if cur == 14 else 7)
        self.run_height_var.set(nxt)
        self.run_text.configure(height=nxt)

    def _clear_run_output(self) -> None:
        try:
            self.run_text.configure(state=tk.NORMAL)
            self.run_text.delete("1.0", tk.END)
            self.run_text.configure(state=tk.DISABLED)
        except tk.TclError:
            pass

    def _copy_run_output(self) -> None:
        try:
            text = self.run_text.get("1.0", tk.END).strip()
            self.clipboard_clear()
            self.clipboard_append(text)
            self._flash_copy(T("已复制到剪贴板。"))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, str(exc), parent=self)

    def _open_run_log(self) -> None:
        if os.path.isfile(LOG_RUN):
            try:
                os.startfile(LOG_RUN)
                return
            except Exception:  # noqa: BLE001
                pass
        messagebox.showinfo(APP_TITLE, T("（日志文件不存在或尚未生成）"), parent=self)

    # ---- 日志核对：PowerShell 运行日志 + dsh 各类日志 ----
    def _build_log_tab(self, parent: ttk.Frame) -> None:
        self._log_tab = parent
        top = FlowFrame(parent, gap_x=5, gap_y=4)
        top.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(top, text=T("日志源"), style="Section.TLabel")
        self.log_source_var = tk.StringVar()
        self.log_source_cb = ttk.Combobox(
            top, textvariable=self.log_source_var,
            values=[T(n) for n, _ in LOG_SOURCES] + [T("自定义文件…")],
            state="readonly", width=40)
        self.log_source_cb.current(0)
        self.log_source_cb.bind("<<ComboboxSelected>>", lambda _e: self._refresh_log_view())
        ttk.Label(top, text=T("行数"))
        self.log_lines_var = tk.StringVar(value="300")
        ttk.Combobox(top, textvariable=self.log_lines_var,
                     values=["100", "300", "800", "2000"], width=6)
        ttk.Button(top, text=T("刷新"), command=self._refresh_log_view)
        ttk.Button(top, text=T("打开文件"), command=self._open_log_file)
        self.log_auto_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text=T("自动刷新"), variable=self.log_auto_var,
                        command=self._toggle_log_auto)
        ttk.Button(top, text=T("清空显示"), command=lambda: self._set_log_text(""))

        body = ttk.Frame(parent)
        body.pack(fill=tk.BOTH, expand=True)
        self._log_text = tk.Text(body, wrap=tk.NONE, font=("Consolas", 10),
                                 bg="#1e1e1e", fg="#d4d4d4", insertbackground="#d4d4d4")
        self._log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ysb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self._log_text.yview)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        self._log_text.configure(yscrollcommand=ysb.set)
        self._log_text.tag_configure("err", foreground="#f48771")
        self._log_text.configure(state=tk.DISABLED)

        self.log_status_var = tk.StringVar(value="")
        status_lbl = ttk.Label(parent, textvariable=self.log_status_var, style="Sub.TLabel")
        status_lbl.pack(anchor=tk.W, fill=tk.X, pady=(6, 0))
        bind_wraplength(status_lbl, parent, pad=8)
        hint_lbl = ttk.Label(parent,
                             text=T("日志核对提示：勾选“用可见 PowerShell 窗口启动”后，该窗口的输出会同步写入启动器运行日志。"),
                             style="Sub.TLabel")
        hint_lbl.pack(anchor=tk.W, fill=tk.X, pady=(2, 0))
        bind_wraplength(hint_lbl, parent, pad=8)
        self._log_after = None
        self._custom_log_path = ""
        self._refresh_log_view()

    def _set_log_text(self, text: str) -> None:
        if not hasattr(self, "_log_text"):
            return
        self._log_text.configure(state=tk.NORMAL)
        self._log_text.delete("1.0", tk.END)
        if text:
            self._log_text.insert(tk.END, text)
            for i, line in enumerate(text.splitlines(), 1):
                if any(k in line for k in ("ERROR", "Error", "error", "Exception",
                                           "Traceback", "失败", "failed")):
                    self._log_text.tag_add("err", f"{i}.0", f"{i}.end")
        self._log_text.configure(state=tk.DISABLED)
        self._log_text.see(tk.END)

    def _log_path_for_current(self) -> str:
        name = self.log_source_var.get()
        if name == T("自定义文件…"):
            return self._custom_log_path
        for zh, fn in LOG_SOURCES:
            if T(zh) == name:
                return fn()
        return ""

    def _refresh_log_view(self) -> None:
        if not hasattr(self, "_log_text"):
            return
        path = self._log_path_for_current()
        if not path or not os.path.isfile(path):
            self._set_log_text(T("（日志文件不存在或尚未生成）"))
            self.log_status_var.set(T("日志源：") + (path or "—"))
            return
        try:
            n = int(self.log_lines_var.get() or "300")
        except ValueError:
            n = 300
        content = read_log_tail(path, n)
        self._set_log_text(content)
        try:
            st = os.stat(path)
            self.log_status_var.set(
                f"{path}  |  {st.st_size} bytes  |  "
                f"{datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M:%S}")
        except Exception:  # noqa: BLE001
            self.log_status_var.set(path)

    def _open_log_file(self) -> None:
        path = self._log_path_for_current()
        if path and os.path.isfile(path):
            try:
                os.startfile(path)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror(APP_TITLE, f"{T('打开文件失败：')}{exc}", parent=self)
            return
        picked = filedialog.askopenfilename(
            title=T("选择日志文件"), parent=self,
            filetypes=[("Log", "*.log *.jsonl *.txt"), ("All", "*.*")])
        if picked:
            self._custom_log_path = picked
            self.log_source_var.set(T("自定义文件…"))
            self._refresh_log_view()

    def _toggle_log_auto(self) -> None:
        if self._log_after is not None:
            try:
                self.after_cancel(self._log_after)
            except Exception:  # noqa: BLE001
                pass
            self._log_after = None
        if self.log_auto_var.get():
            self._log_after = self.after(2000, self._auto_log_tick)

    def _auto_log_tick(self) -> None:
        if not self.log_auto_var.get():
            return
        try:
            if self.notebook.index(self.notebook.select()) == self.notebook.index(self._log_tab):
                self._refresh_log_view()
        except Exception:  # noqa: BLE001
            pass
        self._log_after = self.after(2000, self._auto_log_tick)

    # ---- DSH 本体版本检查：后台静默，发现新版只提示，不打断启动 ----
    def _start_version_check(self) -> None:
        """开守护线程查本机版本与 latest/next/alpha 三通道；不弹窗打扰。"""
        self._version_queue: "queue.Queue[Tuple[str, Dict[str, Dict[str, str]]]]" = queue.Queue()

        def worker() -> None:
            local = installed_dsh_version()
            channels = npm_dsh_channels()
            self._version_queue.put((local, channels))

        threading.Thread(target=worker, daemon=True, name="dsh-version-check").start()
        self.after(300, self._poll_version_check)

    def _poll_version_check(self) -> None:
        """主线程轮询后台结果，避免跨线程操作 tkinter 控件。"""
        try:
            local, channels = self._version_queue.get_nowait()
        except queue.Empty:
            self.after(300, self._poll_version_check)
            return
        self._on_version_checked(local, channels)

    def _on_version_checked(self, local: str,
                            channels: Dict[str, Dict[str, str]]) -> None:
        """更新顶部本机版本提示；三通道详情在「检查更新」对话框中展示。"""
        self._version_result = (local, channels)
        if getattr(self, "_dsh_updating", False):
            return
        self._version_local = local
        self._set_version_text()

    def _set_version_text(self) -> None:
        """按窗口宽度显示完整或精简的本机版本，避免顶部控件被挤出窗口。"""
        local = getattr(self, "_version_local", "")
        narrow = getattr(self, "_density_mode", "wide") == "narrow"
        if not local:
            self.version_var.set(T("版本未知") if narrow
                                 else T("本机版本未知（不影响启动）"))
        else:
            self.version_var.set(local if narrow else T("本机版本：%s") % local)

    def _open_dsh_update_page(self, _event: Any = None) -> None:
        try:
            self._open_url(DSH_UPDATE_URL)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, T("打开 DSH 更新页面失败：") + str(e), parent=self)

    def _on_update_dsh_click(self, _event: Any = None) -> None:
        """点击「检查更新」：后台查询三通道，弹出版本选择与直接更新对话框。"""
        if getattr(self, "_dsh_updating", False) or getattr(self, "_checking_updates", False):
            return
        self._checking_updates = True
        if hasattr(self, "check_update_btn"):
            self.check_update_btn.configure(state=tk.DISABLED)
        self.version_var.set(T("正在检查 DSH 版本…"))
        trace_cmd("npm view @deepseek-ai/dsh dist-tags time --json",
                  T("正在检查三通道…"), "info")
        q: "queue.Queue[Tuple[str, Dict[str, Dict[str, str]]]]" = queue.Queue()

        def check_worker() -> None:
            q.put((installed_dsh_version(), npm_dsh_channels()))

        threading.Thread(target=check_worker, daemon=True, name="dsh-channel-check").start()

        def poll_check() -> None:
            try:
                local, channels = q.get_nowait()
            except queue.Empty:
                self.after(300, poll_check)
                return
            self._checking_updates = False
            if hasattr(self, "check_update_btn"):
                try:
                    self.check_update_btn.configure(state=tk.NORMAL)
                except tk.TclError:
                    pass
            self._on_version_checked(local, channels)
            newest = max((v.get("version", "") for v in channels.values()),
                         key=_version_tuple, default="")
            if local and newest and _version_tuple(newest) > _version_tuple(local):
                self.version_var.set(T("本机版本：%s · 发现新版本 %s") % (local, newest))
            else:
                self.version_var.set(T("已是最新版本：%s") % local)
            self._show_channel_dialog(local, channels)

        self.after(300, poll_check)

    def _show_channel_dialog(self, local: str,
                             channels: Dict[str, Dict[str, str]],
                             preselect: Any = None) -> None:
        """显示 latest / next / alpha 三通道版本、发布时间与选择更新对话框。"""
        old = getattr(self, "_channel_dialog", None)
        if old is not None:
            try:
                old.destroy()
            except tk.TclError:
                pass
        dlg = tk.Toplevel(self)
        self._channel_dialog = dlg
        self._dlg_local, self._dlg_channels = local, channels
        dlg.title(T("检查 DSH 更新"))
        dlg.transient(self)
        dlg.resizable(True, True)
        dlg.minsize(560, 340)
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w, h = min(680, sw - 60), min(460, sh - 80)
            dlg.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2),
                                          max(0, (sh - h) // 2)))
        except Exception:  # noqa: BLE001
            pass

        body = ttk.Frame(dlg, padding=14)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=T("本机版本：%s") % (local or T("未知")),
                  style="Section.TLabel").pack(anchor=tk.W)
        ttk.Label(body, text=T("选择要更新的通道"), style="Sub.TLabel").pack(anchor=tk.W, pady=(2, 8))

        card = ttk.Frame(body, style="Card.TFrame", padding=(10, 8))
        card.pack(fill=tk.BOTH, expand=True)
        self._dlg_channel_var = tk.StringVar(value="")
        for ch in DSH_CHANNELS:
            info = channels.get(ch) or {}
            ver = info.get("version", "")
            pub = info.get("published", T("未知时间"))
            if ver and local and _version_tuple(ver) > _version_tuple(local):
                badge, bstyle = T("可更新"), "New.TLabel"
            elif ver and local and ver == local:
                badge, bstyle = T("已是当前版本"), "Ok.TLabel"
            elif ver:
                badge, bstyle = T("旧版本"), "Sub.TLabel"
            else:
                badge, bstyle = T("无此通道"), "Sub.TLabel"
            row = ttk.Frame(card, style="CardFlat.TFrame", padding=(6, 6))
            row.pack(fill=tk.X, pady=2)
            top = ttk.Frame(row, style="CardFlat.TFrame")
            top.pack(fill=tk.X)
            ttk.Radiobutton(top, text=ch, variable=self._dlg_channel_var, value=ch,
                            width=9, command=self._on_dlg_channel_change).pack(side=tk.LEFT)
            ttk.Label(top, text=ver or "—", style="ChannelVer.TLabel").pack(
                side=tk.LEFT, padx=(4, 10))
            ttk.Label(top, text=badge, style=bstyle).pack(side=tk.LEFT)
            row_btn = ttk.Button(top, text=T("更新到此版本"), style="Soft.TButton",
                                 command=lambda c=ch: self._confirm_channel_update_direct(c))
            row_btn.pack(side=tk.RIGHT)
            ttk.Label(row, text=T("发布时间：%s") % pub, style="ChannelTime.TLabel").pack(
                anchor=tk.W, pady=(3, 0))
            if not ver:
                row_btn.configure(state=tk.DISABLED)

        note = ttk.Label(body, text="", style="Sub.TLabel", justify=tk.LEFT)
        note.pack(anchor=tk.W, fill=tk.X, pady=(8, 0))
        bind_wraplength(note, body, pad=6)
        self._dlg_note = note

        btns = FlowFrame(body, gap_x=8, gap_y=4)
        btns.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(btns, text=T("刷新版本"),
                   command=lambda: self._on_update_dsh_click(channel=self._dlg_channel_var.get()))
        ttk.Button(btns, text=T("关闭"), command=dlg.destroy)
        self._dlg_update_btn = ttk.Button(btns, text=T("更新到所选版本"),
                                          style="Accent.TButton",
                                          command=self._confirm_channel_update)

        candidates = [ch for ch in DSH_CHANNELS if channels.get(ch, {}).get("version")]
        newer = [ch for ch in candidates
                 if local and _version_tuple(channels[ch]["version"]) > _version_tuple(local)]
        default = (preselect if isinstance(preselect, str) and preselect in candidates
                   else (newer[0] if newer else "latest"))
        self._dlg_channel_var.set(default)
        self._on_dlg_channel_change()
        dlg.grab_set()
        dlg.focus_set()

    def _on_dlg_channel_change(self) -> None:
        ch = self._dlg_channel_var.get()
        info = (getattr(self, "_dlg_channels", {}) or {}).get(ch) or {}
        ver, pub = info.get("version", ""), info.get("published", "")
        note = getattr(self, "_dlg_note", None)
        btn = getattr(self, "_dlg_update_btn", None)
        if not ver:
            if note is not None:
                note.configure(text=T("该通道暂无可用版本或版本检查失败，请点“刷新版本”重试。"))
            if btn is not None:
                btn.configure(state=tk.DISABLED)
            return
        if btn is not None:
            try:
                btn.configure(state=tk.NORMAL)
            except tk.TclError:
                pass
        parts = [T("更新将执行：") + f"npm install -g {DSH_NPM_PACKAGE}@{ch}"]
        parts.append(f"{T('版本')} {ver}  ·  {T('发布时间')} {pub or T('未知时间')}")
        if any(k in ver.lower() for k in ("alpha", "beta", "rc")):
            parts.append(T("注意：该版本为预发布测试版，更新前建议备份数据目录。"))
        local = getattr(self, "_dlg_local", "")
        if local and _version_tuple(ver) < _version_tuple(local):
            parts.append(T("注意：所选版本低于本机版本，更新将降级/切换通道。"))
        parts.append(T("更新期间请勿关闭本程序。"))
        if note is not None:
            note.configure(text="\n".join(parts))

    def _confirm_channel_update(self) -> None:
        ch = self._dlg_channel_var.get()
        info = (getattr(self, "_dlg_channels", {}) or {}).get(ch) or {}
        if not info.get("version"):
            messagebox.showwarning(APP_TITLE, T("该通道暂无可用版本。"),
                                   parent=getattr(self, "_channel_dialog", self))
            return
        ver = info["version"]
        msg = (T("确认安装 DSH 版本 %s（通道：%s）？\n\n"
                 "运行中 DSH 进程会占用安装文件，更新时会自动结束它们；"
                 "更新完成后请重新启动 DSH Web 以加载新版本。\n\n"
                 "更新期间请勿关闭本启动器。") % (ver, ch))
        if not messagebox.askokcancel(APP_TITLE, msg,
                                      parent=getattr(self, "_channel_dialog", self)):
            return
        dlg = getattr(self, "_channel_dialog", None)
        if dlg is not None:
            try:
                dlg.destroy()
            except tk.TclError:
                pass
        self._start_dsh_update(ch)

    def _start_dsh_update(self, target_version: str = "") -> None:
        """后台执行 DSH 升级，界面显示进度，完成后弹结果并刷新版本显示。"""
        self._dsh_updating = True
        self.version_var.set(T("正在更新 DSH…"))
        btn = getattr(self, "check_update_btn", None)
        if btn is not None:
            btn.configure(state=tk.DISABLED)
        q: "queue.Queue[Tuple[bool, str]]" = queue.Queue()

        def worker() -> None:
            q.put(update_dsh(target_version))

        threading.Thread(target=worker, daemon=True, name="dsh-updater").start()

        def poll_update() -> None:
            try:
                ok, detail = q.get_nowait()
            except queue.Empty:
                self.after(400, poll_update)
                return
            self._dsh_updating = False
            cur_btn = getattr(self, "check_update_btn", None)
            if cur_btn is not None:
                try:
                    cur_btn.configure(state=tk.NORMAL)
                except tk.TclError:
                    pass
            if ok:
                new_ver = installed_dsh_version()
                trace_cmd("DSH update", f"{T('更新完成')}：{new_ver}", "ok")
                self._start_version_check()
                messagebox.showinfo(APP_TITLE,
                                    T("DSH 更新成功，当前版本：%s\n\n运行中的 DSH Web 已结束，请重新启动后使用。") % new_ver,
                                    parent=self)
            else:
                trace_cmd("DSH update", T("更新失败"), "err")
                self._start_version_check()
                messagebox.showerror(APP_TITLE, T("DSH 更新失败：") + "\n" + detail, parent=self)

        self.after(400, poll_update)

    def _build_about_tab(self, parent: ttk.Frame) -> None:
        sf = ScrollFrame(parent)
        sf.pack(fill=tk.BOTH, expand=True)
        body = sf.inner
        ttk.Label(body, text=T("DSH Web 配置启动器"), style="Title.TLabel").pack(anchor=tk.W, pady=(4, 2))
        ttk.Label(body, text=T("版本 v4.7（三通道更新、全选项卡布局、后台输出 echo、常用命令）  ·  作者：BiCang"),
                  style="Section.TLabel").pack(anchor=tk.W)
        info = (
            T("制作时间：2026-11-29\n\n")
            + T("软件说明：本启动器为 DSH Web 提供图形化管理：选择/新建预设配置、按 dsh 四层机制生成配置快照、勾选启用或禁用插件与功能、管理独立 Profile、查看运行中的 dsh 进程并支持重启、开机启动与 Windows 服务注册、系统托盘常驻、中英文界面切换。\n\n")
            + T("所有额外配置均保存在软件目录 configs/ 下，通过 --patch 叠加，绝不修改 dsh 默认的 web/desktop 配置。\n\n")
        )
        lbl = ttk.Label(body, text=info, justify=tk.LEFT)
        lbl.pack(anchor=tk.W, fill=tk.X, pady=(10, 0))
        bind_wraplength(lbl, sf.canvas, pad=24)
        links = [
            (T("GitHub 地址："), "https://github.com/etkane/Dsh-Launcher-Multi-configuration"),
            (T("吾爱破解："), "https://www.52pojie.cn/thread-2139493-1-1.html"),
            (T("微信号："), "kanebi"),
        ]
        for cap, url in links:
            row = FlowFrame(body, gap_x=5, gap_y=3)
            row.pack(anchor=tk.W, fill=tk.X, pady=(6, 0))
            ttk.Label(row, text=cap)
            le = ttk.Entry(row, width=48)
            le.insert(0, url)
            le.configure(state="readonly")
            ttk.Button(row, text=T("复制"), command=lambda u=url: self._copy_text(u))

    def _copy_text(self, text: str) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            messagebox.showinfo(APP_TITLE, T("已复制到剪贴板。"), parent=self)
        except Exception:  # noqa: BLE001
            pass

    def _on_language_change(self, _event: Any = None) -> None:
        """切换界面语言：保存选择、重算标题、重建整个界面。"""
        new_lang = "en" if self.lang_var.get() == "English" else "zh"
        set_language(new_lang)
        self.title(APP_TITLE)
        # 记录要保留的预设/筛选状态
        sel = self._current_preset()
        sel_name = sel.name if sel else None
        # 先停掉日志自动刷新，避免它操作即将被销毁的控件
        if getattr(self, "_log_after", None) is not None:
            try:
                self.after_cancel(self._log_after)
            except Exception:  # noqa: BLE001
                pass
            self._log_after = None
        for w in list(self.winfo_children()):
            w.destroy()
        self._build_ui()
        if hasattr(self, "autostart_status_var"):
            self._refresh_status()
        self._populate_list()
        if sel_name:
            for i, preset in enumerate(self.presets):
                if preset.name == sel_name and i in getattr(self, "_real_indices", []):
                    pos = self._real_indices.index(i)
                    self.preset_listbox.selection_clear(0, tk.END)
                    self.preset_listbox.selection_set(pos)
                    self._on_select()
                    break
        if not self.preset_listbox.curselection() and self.preset_listbox.size():
            self.preset_listbox.selection_set(0)
            self._on_select()

    # ---- 预设配置 Tab（原左侧栏改为独立选项卡，给主功能区腾出空间）----
    def _build_presets_tab(self, parent: ttk.Frame) -> None:
        top = FlowFrame(parent, gap_x=6, gap_y=4)
        top.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(top, text=T("当前预设"), style="Section.TLabel")
        self.cur_preset_var = tk.StringVar(value="—")
        ttk.Label(top, textvariable=self.cur_preset_var, style="ChannelVer.TLabel")
        sf = ttk.Frame(parent, style="Card.TFrame", padding=(4, 4))
        sf.pack(fill=tk.X, pady=(0, 6))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(sf, textvariable=self.search_var)
        self.search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.search_entry.bind("<KeyRelease>", lambda _e: self._populate_list())
        ttk.Button(sf, text="×", width=3, command=self._clear_search).pack(side=tk.LEFT, padx=(2, 0))

        lf = ttk.Frame(parent, style="CardFlat.TFrame")
        lf.pack(fill=tk.BOTH, expand=True)
        p = self._palette
        self.preset_listbox = tk.Listbox(lf, font=("Microsoft YaHei UI", 10), activestyle="none",
                                         exportselection=False, selectbackground=p["LIST_SEL_BG"],
                                         selectforeground=p["LIST_SEL_FG"], relief=tk.FLAT,
                                         highlightthickness=0, bg=p["LIST_BG"], fg=p["LIST_FG"], bd=0)
        self.preset_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb = ttk.Scrollbar(lf, orient=tk.VERTICAL, command=self.preset_listbox.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.preset_listbox.configure(yscrollcommand=sb.set)
        self.preset_listbox.bind("<<ListboxSelect>>", lambda _e: (self._on_select(), self._sync_cur_preset()))
        self.preset_listbox.bind("<Double-Button-1>", lambda _e: self.launch())

        lbtn = FlowFrame(parent, gap_x=6, gap_y=4)
        lbtn.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(lbtn, text=T("＋ 新建"), command=self._new_preset)
        ttk.Button(lbtn, text=T("复制"), command=self._copy_preset)
        ttk.Button(lbtn, text=T("删除"), command=self._delete_preset)
        ttk.Button(lbtn, text=T("启动 DSH Web"), style="Accent.TButton", command=self.launch)
        ttk.Label(lbtn, text=T("提示：启动的是全新独立会话，不影响当前页面。"),
                  style="Sub.TLabel")

    def _sync_cur_preset(self) -> None:
        if hasattr(self, "cur_preset_var"):
            sel = self._current_preset()
            self.cur_preset_var.set(sel.name if sel else "—")

    # ---- 编辑预设文件 Tab：二级选项卡列明所有配置文件 ----
    def _collect_config_files(self) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        seen: set[str] = set()

        def _add(path: str, label: str) -> None:
            norm = os.path.normcase(os.path.abspath(path))
            if norm not in seen and os.path.isfile(path):
                seen.add(norm)
                found.append((label, path))

        for name in ("presets.json", "settings.json", "launcher_theme.json",
                     "autostart-config.json", "service-config.json"):
            _add(os.path.join(HERE, name), name)
        for folder in (os.path.join(HERE, "configs"), os.path.join(HERE, "patches")):
            if os.path.isdir(folder):
                for root, _dirs, files in os.walk(folder):
                    for fn in sorted(files):
                        if fn.lower().endswith((".json", ".yaml", ".yml", ".toml")):
                            fp = os.path.join(root, fn)
                            _add(fp, os.path.relpath(fp, HERE).replace("\\", "/"))
        pf = os.path.join(DSH_HOME, "profiles")
        if os.path.isdir(pf):
            for d in sorted(os.listdir(pf)):
                _add(os.path.join(pf, d, "settings.json"), f"profile/{d}/settings.json")
        if os.path.isdir(DSH_HOME):
            for d in sorted(os.listdir(DSH_HOME)):
                if d.startswith("."):
                    continue
                _add(os.path.join(DSH_HOME, d, "settings.json"), f"dsh/{d}/settings.json")
        return found

    def _build_config_files_tab(self, parent: ttk.Frame) -> None:
        bar = FlowFrame(parent, gap_x=6, gap_y=4)
        bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(bar, text=T("所有配置文件（点击二级选项卡切换编辑）"),
                  style="Section.TLabel")
        ttk.Button(bar, text=T("刷新"), style="Soft.TButton",
                   command=self._rebuild_config_files)
        ttk.Button(bar, text=T("保存"), style="Soft.TButton",
                   command=self._save_current_config)
        ttk.Button(bar, text=T("重载"), style="Soft.TButton",
                   command=self._reload_current_config)
        ttk.Button(bar, text=T("打开文件"), style="Soft.TButton",
                   command=self._open_current_config)
        ttk.Button(bar, text=T("打开所在目录"), style="Soft.TButton",
                   command=self._open_current_config_dir)
        ttk.Button(bar, text=T("复制路径"), style="Soft.TButton",
                   command=self._copy_current_config_path)
        self.cfg_nb = ttk.Notebook(parent, style="Files.TNotebook")
        self.cfg_nb.pack(fill=tk.BOTH, expand=True)
        self._cfg_editors: dict[str, Any] = {}
        self._rebuild_config_files()

    def _rebuild_config_files(self) -> None:
        nb = getattr(self, "cfg_nb", None)
        if nb is None or not nb.winfo_exists():
            return
        keep = None
        try:
            cur = nb.select()
            if cur:
                keep = nb.tab(cur, "text")
        except Exception:  # noqa: BLE001
            pass
        for t in nb.tabs():
            nb.forget(t)
        self._cfg_editors = {}
        files = self._collect_config_files()
        self._cfg_order = [path for _label, path in files]
        if not files:
            ttk.Label(nb, text=T("没有找到可编辑的配置文件。"),
                      style="Sub.TLabel").pack(anchor=tk.W, pady=10)
            return
        for label, path in files:
            page = ttk.Frame(nb, padding=(4, 4), style="CardFlat.TFrame")
            # 二级选项卡自动分配等宽，过长文件名会被硬裁切；显示精简标签，完整路径在上方 path_row 展示
            parts = label.replace("\\", "/").split("/")
            if len(parts) > 2 and parts[0] in ("dsh", "profile"):
                folder = parts[1]
                if len(folder) > 10:
                    folder = folder[:9] + "…"
                short = f"{folder}/{parts[-1]}"
            else:
                short = label
            if len(short) > 22:
                short = short[:19] + "…"
            nb.add(page, text=f" {short} ")
            path_row = FlowFrame(page, gap_x=6, gap_y=2, style="CardFlat.TFrame")
            path_row.pack(fill=tk.X, pady=(0, 4))
            ttk.Label(path_row, text=path, style="Sub.TLabel")
            body = ttk.Frame(page, style="CardFlat.TFrame")
            body.pack(fill=tk.BOTH, expand=True)
            p = self._palette
            ed = tk.Text(body, wrap=tk.NONE, font=("Consolas", 9),
                         bg=p["ENTRY_BG"], fg=p["TEXT"],
                         insertbackground=p["TEXT"], relief=tk.FLAT,
                         borderwidth=1, highlightbackground=p["BORDER"])
            ed.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            sb = ttk.Scrollbar(body, orient=tk.VERTICAL, command=ed.yview)
            sb.pack(side=tk.RIGHT, fill=tk.Y)
            ed.configure(yscrollcommand=sb.set)
            xsb = ttk.Scrollbar(page, orient=tk.HORIZONTAL, command=ed.xview)
            xsb.pack(side=tk.BOTTOM, fill=tk.X)
            ed.configure(xscrollcommand=xsb.set)
            try:
                with open(path, "r", encoding="utf-8-sig") as fh:
                    ed.insert("1.0", fh.read())
            except Exception as exc:  # noqa: BLE001
                ed.insert("1.0", f"{T('读取配置文件失败：')}{exc}")
            ed.configure(undo=True)
            self._cfg_editors[path] = ed
        if keep:
            for tab in nb.tabs():
                if nb.tab(tab, "text").strip() == keep.strip():
                    nb.select(tab)
                    break

    def _current_config_path(self) -> str | None:
        nb = getattr(self, "cfg_nb", None)
        if nb is None or not nb.tabs():
            return None
        try:
            idx = nb.index(nb.select())
            paths = getattr(self, "_cfg_order", [])
            return paths[idx] if 0 <= idx < len(paths) else None
        except Exception:  # noqa: BLE001
            return None

    def _save_current_config(self) -> None:
        path = self._current_config_path()
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self._cfg_editors[path].get("1.0", tk.END))
            trace_cmd("保存配置文件", f"{T('配置文件已保存：')}{os.path.basename(path)}", "ok")
        except Exception as exc:  # noqa: BLE001
            trace_cmd("保存配置文件", f"{T('保存配置文件失败：\n')}{exc}", "err")

    def _reload_current_config(self) -> None:
        path = self._current_config_path()
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                text = fh.read()
            ed = self._cfg_editors[path]
            ed.delete("1.0", tk.END)
            ed.insert("1.0", text)
            trace_cmd("重载配置文件", os.path.basename(path), "ok")
        except Exception as exc:  # noqa: BLE001
            trace_cmd("重载配置文件", f"{T('读取配置文件失败：')}{exc}", "err")

    def _open_current_config(self) -> None:
        path = self._current_config_path()
        if path:
            self._open_file(path)

    def _open_current_config_dir(self) -> None:
        path = self._current_config_path()
        if path:
            self._open_file(os.path.dirname(path))

    def _copy_current_config_path(self) -> None:
        path = self._current_config_path()
        if path:
            self._copy_text(path)

    def _build_launch_tab(self, parent: ttk.Frame) -> None:
        detail = ttk.LabelFrame(parent, text=T("预设详情"), padding=(8, 5))
        detail.pack(fill=tk.X)
        self.name_var = tk.StringVar(value="—")
        ttk.Label(detail, textvariable=self.name_var, font=("Microsoft YaHei UI", 13, "bold")).pack(anchor=tk.W)
        self.desc_var = tk.StringVar(value="")
        desc_lbl = ttk.Label(detail, textvariable=self.desc_var, justify=tk.LEFT)
        desc_lbl.pack(anchor=tk.W, fill=tk.X, pady=(2, 0))
        bind_wraplength(desc_lbl, detail, pad=8)

        cfg = ttk.LabelFrame(parent, text=T("启动配置"), padding=(8, 6))
        cfg.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        row = FlowFrame(cfg, gap_x=6, gap_y=4)
        row.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(row, text="Profile：")
        self.profile_combo = ttk.Combobox(row, state="readonly", width=26)
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_profile_change)
        ttk.Button(row, text=T("刷新"), command=self._refresh_profiles)

        # 多实例端口配置行
        prow = FlowFrame(cfg, gap_x=6, gap_y=4)
        prow.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(prow, text=T("端口："))
        self.port_var = tk.StringVar(value="")
        self.port_entry = ttk.Entry(prow, textvariable=self.port_var, width=14)
        self.port_entry.bind("<KeyRelease>", self._on_port_input_change)
        ttk.Button(prow, text=T("保存端口设置"), command=self._save_port_setting)
        ttk.Button(prow, text=T("恢复默认"), command=self._reset_port)
        ttk.Button(prow, text=T("自动空闲端口"), command=self._use_auto_port)
        ttk.Label(prow, text=T("留空=默认；auto=自动；改完点“保存端口设置”"),
                  style="Sub.TLabel")

        # 启动选项单独一行，避免被端口行的按钮挤出可视区
        orow = FlowFrame(cfg, gap_x=14, gap_y=4)
        orow.pack(fill=tk.X, pady=(0, 4))
        self.no_open_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(orow, text=T("不自动打开浏览器窗口"), variable=self.no_open_var,
                        command=self._on_launch_opt_change)
        self.show_console_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(orow, text=T("用可见 PowerShell 窗口启动（显示日志，窗口保持打开，便于手动关闭）"),
                        variable=self.show_console_var,
                        command=self._on_launch_opt_change)

        # 关闭窗口行为：默认隐藏到系统托盘，可取消改为直接退出。
        crow = FlowFrame(cfg, gap_x=14, gap_y=4)
        crow.pack(fill=tk.X, pady=(0, 4))
        ttk.Checkbutton(crow, text=T("关闭窗口时隐藏到系统托盘（取消则直接退出程序）"),
                        variable=self.close_to_tray_var,
                        command=self._on_close_action_change)

        patch_toggle = ttk.Frame(cfg)
        patch_toggle.pack(fill=tk.X, pady=(2, 1))
        self.use_patches_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(patch_toggle, text=T("叠加 patch 层（取消则命令不含 --patch）"),
                        variable=self.use_patches_var,
                        command=self._on_use_patches_change).pack(side=tk.LEFT)

        ttk.Label(cfg, text=T("叠加的 patch 层（按顺序，后者覆盖前者）：")).pack(anchor=tk.W, pady=(2, 2))
        p = self._palette
        self.patch_list = tk.Listbox(cfg, font=("Consolas", 9), height=2, exportselection=False,
                                      bg=p["LIST_BG"], fg=p["LIST_FG"],
                                      selectbackground=p["LIST_SEL_BG"],
                                      selectforeground=p["LIST_SEL_FG"], relief=tk.FLAT,
                                      highlightthickness=1, highlightbackground=p["BORDER"])
        self.patch_list.pack(fill=tk.X)
        pb = FlowFrame(cfg, gap_x=6, gap_y=4)
        pb.pack(fill=tk.X, pady=(3, 4))
        ttk.Button(pb, text=T("添加 patch…"), command=self._add_patch)
        ttk.Button(pb, text=T("移除选中"), command=self._remove_patch)
        ttk.Button(pb, text=T("打开选中 patch"), command=self._open_patch)

        ttk.Label(cfg, text=T("预览命令（只读）：")).pack(anchor=tk.W, pady=(2, 2))
        self.cmd_text = tk.Text(cfg, height=1, font=("Consolas", 9), wrap=tk.WORD,
                                background=p["PREVIEW_BG"], foreground=p["PREVIEW_FG"],
                                insertbackground=p["PREVIEW_FG"], relief=tk.FLAT, borderwidth=1,
                                highlightbackground=p["BORDER"])
        self.cmd_text.pack(fill=tk.BOTH, expand=True)
        self.cmd_text.configure(state=tk.DISABLED)

    # ---- 进程与后台 Tab ----
    def _build_manage_tab(self, parent: ttk.Frame) -> None:
        if sys.platform != "win32":
            ttk.Label(parent, text=T("进程 / 开机启动 / 服务管理仅支持 Windows。")).pack(anchor=tk.W)
            return

        # 运行中的 dsh 进程
        run_box = ttk.LabelFrame(parent, text=T("运行中的 DSH 进程"), padding=10)
        run_box.pack(fill=tk.BOTH, expand=True)
        cols = ("pid", "profile", "ports", "cmd")
        self.proc_tree = ttk.Treeview(run_box, columns=cols, show="headings", height=8)
        for key, label, width in (("pid", "PID", 70), ("profile", "Profile", 110),
                                  ("ports", T("端口"), 110), ("cmd", T("命令行"), 620)):
            self.proc_tree.heading(key, text=label)
            self.proc_tree.column(key, width=width, minwidth=50, stretch=(key == "cmd"), anchor=tk.W)
        pysb = ttk.Scrollbar(run_box, orient=tk.VERTICAL, command=self.proc_tree.yview)
        pysb.pack(side=tk.RIGHT, fill=tk.Y)
        self.proc_tree.configure(yscrollcommand=pysb.set)
        pxsb = ttk.Scrollbar(run_box, orient=tk.HORIZONTAL, command=self.proc_tree.xview)
        pxsb.pack(side=tk.BOTTOM, fill=tk.X)
        self.proc_tree.configure(xscrollcommand=pxsb.set)
        self.proc_tree.pack(fill=tk.BOTH, expand=True)
        self.proc_status_var = tk.StringVar(value="")
        ttk.Label(run_box, textvariable=self.proc_status_var,
                  style="Sub.TLabel").pack(anchor=tk.W, pady=(4, 0))
        pbtns = FlowFrame(run_box, gap_x=6, gap_y=4)
        pbtns.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(pbtns, text=T("刷新进程列表"),
                   command=lambda: self._refresh_processes(notify_empty=True))
        ttk.Button(pbtns, text=T("重启选中进程"), command=self._restart_selected_process)
        ttk.Button(pbtns, text=T("强制停止选中"), command=self._stop_selected_process)

    # ---- 开机启动与服务 Tab ----
    def _build_boot_service_tab(self, parent: ttk.Frame) -> None:
        if sys.platform != "win32":
            ttk.Label(parent, text=T("进程 / 开机启动 / 服务管理仅支持 Windows。")).pack(anchor=tk.W)
            return

        # 开机启动
        boot_box = ttk.LabelFrame(parent, text=T("开机启动（登录 Windows 后仅系统托盘常驻，无需管理员）"), padding=10)
        boot_box.pack(fill=tk.X, pady=(10, 0))
        self.autostart_status_var = tk.StringVar(value="")
        ttk.Label(boot_box, textvariable=self.autostart_status_var).pack(anchor=tk.W)
        bout = FlowFrame(boot_box, gap_x=6, gap_y=4)
        bout.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(bout, text=T("启用（用当前预设）"), command=self._enable_autostart)
        ttk.Button(bout, text=T("关闭开机启动"), command=self._disable_autostart)
        boot_hint = ttk.Label(boot_box,
                              text=T("提示：启用后桌面与任务栏不显示窗口，仅在通知区域留存托盘图标；"
                                     "双击托盘图标可唤出界面。后台 dsh 不弹控制台、不自动打开浏览器。"
                                     "改了预设后请重新点一次“启用”以刷新。"),
                              style="Sub.TLabel")
        boot_hint.pack(anchor=tk.W, fill=tk.X, pady=(6, 0))
        bind_wraplength(boot_hint, boot_box, pad=8)

        # Windows 服务
        svc_box = ttk.LabelFrame(parent, text=T("Windows 服务（开机自启、后台常驻，需管理员 + pywin32）"), padding=10)
        svc_box.pack(fill=tk.X, pady=(10, 0))
        self.svc_status_var = tk.StringVar(value="")
        ttk.Label(svc_box, textvariable=self.svc_status_var).pack(anchor=tk.W)
        admin_lbl = ttk.Label(svc_box, text=T("当前会话是否管理员：%s") % (
            T("是") if is_admin() else T("否（服务管理需“以管理员身份运行”本启动器）")),
            style="Sub.TLabel")
        admin_lbl.pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        bind_wraplength(admin_lbl, svc_box, pad=8)
        sbtns = FlowFrame(svc_box, gap_x=6, gap_y=4)
        sbtns.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(sbtns, text=T("安装服务（用当前预设）"), command=self._service_install)
        ttk.Button(sbtns, text=T("卸载服务"), command=self._service_remove)
        ttk.Button(sbtns, text=T("启动服务"), command=lambda: self._service_ctl("start"))
        ttk.Button(sbtns, text=T("停止服务"), command=lambda: self._service_ctl("stop"))

    def _refresh_status(self) -> None:
        self.autostart_status_var.set(T("开机托盘自启：已启用") if autostart_enabled()
                                      else T("开机托盘自启：未启用"))
        self.svc_status_var.set(T("服务状态：%s") % service_status())

    def _refresh_processes(self, notify_empty: bool = False) -> None:
        if not hasattr(self, "proc_tree"):
            return
        for row in self.proc_tree.get_children():
            self.proc_tree.delete(row)
        trace_cmd("查询 DSH 进程列表", T("开始刷新…"), "info")
        procs = list_dsh_processes()

        def _port_key(d: Dict[str, Any]) -> int:
            nums = [int(x) for x in re.findall(r"\d+", str(d.get("Ports", ""))) if x.isdigit()]
            return min(nums) if nums else 999999

        procs = sorted(procs, key=_port_key)
        for d in procs:
            cmd = str(d.get("Cmd", ""))
            self.proc_tree.insert("", tk.END, values=(d.get("Pid", ""), d.get("Profile", ""),
                                                       d.get("Ports", ""), cmd))
        self._refresh_status()
        if hasattr(self, "proc_status_var"):
            self.proc_status_var.set(T("共 %d 个运行中进程") % len(procs) if procs
                                     else T("未发现运行中的 dsh 进程。"))
        trace_cmd("查询 DSH 进程列表", T("共 %d 个运行中进程") % len(procs), "ok")
        if notify_empty and not procs:
            messagebox.showinfo(APP_TITLE, T("未发现运行中的 dsh 进程。"), parent=self)

    def _restart_selected_process(self) -> None:
        sel = self.proc_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, T("请先在列表里选中一个 dsh 进程。"), parent=self)
            return
        rows = [self.proc_tree.item(i, "values") for i in sel]
        if not messagebox.askyesno(APP_TITLE,
                                   T("重启会先强制停止选中的 dsh 进程（含其子进程），再按原命令行重新启动。继续？"),
                                   parent=self):
            return
        errs = []
        for values in rows:
            pid = values[0] if len(values) > 0 else ""
            cmd = str(values[3]) if len(values) > 3 else ""
            trace_cmd(f"taskkill /PID {pid} /T /F", T("重启选中进程…"), "info")
            ok, msg = kill_process_tree(pid)
            if not ok:
                errs.append(f"PID {pid}: {msg[:200]}")
                continue
            time.sleep(0.6)
            ok2, msg2 = restart_process(cmd, bool(self.show_console_var.get()))
            if not ok2:
                errs.append(f"PID {pid}: {msg2[:200]}")
        self._refresh_processes(notify_empty=False)
        if errs:
            messagebox.showerror(APP_TITLE, T("部分进程重启失败：\n") + "\n".join(errs), parent=self)
        else:
            messagebox.showinfo(APP_TITLE, T("已重启选中的 dsh 进程。"), parent=self)

    def _stop_selected_process(self) -> None:
        sel = self.proc_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, T("请先在列表里选中一个 dsh 进程。"), parent=self)
            return
        pids = [self.proc_tree.item(i, "values")[0] for i in sel]
        names = ", ".join(str(p) for p in pids)
        if not messagebox.askyesno(APP_TITLE, f"{T('强制停止以下 dsh 进程（含其子进程）？\nPID: ')}{names}", parent=self):
            return
        errs = []
        for pid in pids:
            trace_cmd(f"taskkill /PID {pid} /T /F", T("强制停止选中…"), "info")
            ok, msg = kill_process_tree(pid)
            if not ok:
                errs.append(f"PID {pid}: {msg[:200]}")
        self._refresh_processes(notify_empty=False)
        if errs:
            messagebox.showerror(APP_TITLE, T("部分进程停止失败：\n") + "\n".join(errs), parent=self)
        else:
            messagebox.showinfo(APP_TITLE, T("已强制停止选中的 dsh 进程。"), parent=self)

    def _enable_autostart(self) -> None:
        preset = self._current_preset()
        if not preset:
            return
        port = self._current_port()
        try:
            trace_cmd("启用开机启动", f"preset={preset.name} port={port}", "info")
            enable_autostart(preset.name, port, self.no_open_var.get())
        except Exception as exc:  # noqa: BLE001
            trace_cmd("启用开机启动", str(exc), "err")
            messagebox.showerror(APP_TITLE, f"{T('启用开机启动失败：\n')}{exc}", parent=self)
            return
        trace_cmd("启用开机启动", T("已启用"), "ok")
        self._refresh_status()
        messagebox.showinfo(APP_TITLE,
            f"{T('已启用开机启动：登录 Windows 后自动启动预设“')}{preset.name}”。\n\n"
             + T("如需取消，点“关闭开机启动”。"), parent=self)

    def _disable_autostart(self) -> None:
        trace_cmd("关闭开机启动", T("开始…"), "info")
        disable_autostart()
        trace_cmd("关闭开机启动", T("已关闭"), "ok")
        self._refresh_status()
        messagebox.showinfo(APP_TITLE, T("已关闭开机启动。"), parent=self)

    def _require_admin(self) -> bool:
        if not is_admin():
            messagebox.showwarning(APP_TITLE,
                T("服务管理需要管理员权限。\n请关闭本启动器，右键“以管理员身份运行”后重试。"), parent=self)
            return False
        return True

    def _service_install(self) -> None:
        if not self._require_admin():
            return
        preset = self._current_preset()
        if not preset:
            return
        port = self._current_port()
        profile = self.profile_combo.get() or preset.profile
        trace_cmd(f"安装服务（{preset.name}）", T("开始…"), "info")
        ok, msg = service_install(preset.name, port, self.no_open_var.get())
        self._refresh_status()
        if ok:
            trace_cmd("安装服务", T("安装成功"), "ok")
            messagebox.showinfo(APP_TITLE, T("服务已安装并设为开机自动启动。\n可用“启动/停止服务”按钮控制。\n\n") + msg[:400], parent=self)
        else:
            trace_cmd("安装服务", _clean_text(msg, 400), "err")
            messagebox.showerror(APP_TITLE, T("安装服务失败：\n") + msg, parent=self)

    def _service_remove(self) -> None:
        if not self._require_admin():
            return
        ok, msg = service_remove()
        self._refresh_status()
        if ok:
            trace_cmd("卸载服务", T("卸载成功"), "ok")
            messagebox.showinfo(APP_TITLE, T("服务已卸载。"), parent=self)
        else:
            trace_cmd("卸载服务", _clean_text(msg, 400), "err")
            messagebox.showerror(APP_TITLE, T("卸载服务失败：\n") + msg, parent=self)

    def _service_ctl(self, action: str) -> None:
        if not self._require_admin():
            return
        ok, msg = service_control(action)
        self._refresh_status()
        if ok:
            trace_cmd(f"服务{action}", T("操作成功"), "ok")
            messagebox.showinfo(APP_TITLE, f"{T('服务已')}{T('启动') if action == 'start' else T('停止')}。", parent=self)
        else:
            trace_cmd(f"服务{action}", _clean_text(msg, 400), "err")
            messagebox.showerror(APP_TITLE, f"{T('服务')}{action}{T('失败：\n')}{msg}", parent=self)

    def _build_plugins_tab(self, parent: ttk.Frame) -> None:
        # 第一行：搜索 + 来源过滤 + 状态过滤 + 排序 + 扫描
        filt = FlowFrame(parent, gap_x=6, gap_y=4)
        filt.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(filt, text=T("搜索："))
        self.plugin_search_var = tk.StringVar()
        self.plugin_search_var.trace_add("write", lambda *_: self._populate_plugin_tree())
        ttk.Entry(filt, textvariable=self.plugin_search_var, width=22)
        ttk.Label(filt, text=T("来源："))
        self.source_filter_var = tk.StringVar(value=disp_key("全部"))
        self.source_combo = ttk.Combobox(filt, textvariable=self.source_filter_var,
                                         values=disp_options(["全部"]), state="readonly", width=14)
        self.source_combo.bind("<<ComboboxSelected>>", lambda _e: self._populate_plugin_tree())
        ttk.Label(filt, text=T("状态："))
        self.status_filter_var = tk.StringVar(value=disp_key("全部"))
        ttk.Combobox(filt, textvariable=self.status_filter_var, values=disp_options(STATUS_KEYS),
                     state="readonly", width=12)
        self.status_filter_var.trace_add("write", lambda *_: self._populate_plugin_tree())
        ttk.Label(filt, text=T("排序："))
        self.sort_var = tk.StringVar(value=disp_key("ID"))
        self.sort_combo = ttk.Combobox(filt, textvariable=self.sort_var, values=disp_options(SORT_KEYS),
                                       state="readonly", width=12)
        self.sort_combo.bind("<<ComboboxSelected>>", self._on_sort_change)
        ttk.Button(filt, text=T("重新扫描"), command=self._scan_plugins)

        # 第二行：提示 + 快捷筛选按钮 + 计数
        hint = FlowFrame(parent, gap_x=5, gap_y=4)
        hint.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(hint, text=T("点“启用”列切换；点“名称/插件 ID”列复制；双击查看说明/发布页"),
                  style="Sub.TLabel")
        # 批量操作：只作用于当前筛选/排序后“显示出来”的插件，隐藏的不受影响
        batch = FlowFrame(parent, gap_x=5, gap_y=4)
        batch.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(batch, text=T("批量（仅当前显示项）："), style="Sub.TLabel")
        ttk.Button(batch, text=T("全部启用"), command=lambda: self._batch_enable(True))
        ttk.Button(batch, text=T("全部禁用"), command=lambda: self._batch_enable(False))
        ttk.Button(batch, text=T("更新选中插件"), command=self._update_selected_plugin)
        ttk.Button(hint, text=T("仅看已禁用"), command=lambda: self._quick_filter("仅禁用"))
        ttk.Button(hint, text=T("仅看已启用"), command=lambda: self._quick_filter("仅启用"))
        ttk.Button(hint, text=T("全部插件"), command=lambda: self._quick_filter("全部"))

        panes = ttk.PanedWindow(parent, orient=tk.HORIZONTAL)
        panes.pack(fill=tk.BOTH, expand=True)

        tree_frame = ttk.Frame(panes)
        panes.add(tree_frame, weight=3)
        tree_wrap = ttk.Frame(tree_frame)
        tree_wrap.pack(fill=tk.BOTH, expand=True)
        columns = ("enabled", "name", "id", "package", "source", "version", "update", "author", "install")
        self.plugin_tree = ttk.Treeview(tree_wrap, columns=columns, show="headings", selectmode="browse")
        self.plugin_tree.heading("enabled", text=T("启用"), command=lambda: self._sort_by_column("enabled"))
        self.plugin_tree.heading("name", text=T("名称"), command=lambda: self._sort_by_column("name"))
        self.plugin_tree.heading("id", text=T("插件 ID"), command=lambda: self._sort_by_column("id"))
        self.plugin_tree.heading("package", text=disp_key("来源包"), command=lambda: self._sort_by_column("package"))
        self.plugin_tree.heading("source", text=disp_key("来源"), command=lambda: self._sort_by_column("source"))
        self.plugin_tree.heading("version", text=T("版本"), command=lambda: self._sort_by_column("version"))
        self.plugin_tree.heading("update", text=T("可更新"), command=lambda: self._sort_by_column("update"))
        self.plugin_tree.heading("author", text=T("作者/来源"), command=lambda: self._sort_by_column("author"))
        self.plugin_tree.heading("install", text=T("安装时间"), command=lambda: self._sort_by_column("install"))
        for col, width, stretch in (("enabled", 50, False), ("name", 150, True),
                                    ("id", 150, True), ("package", 140, True),
                                    ("source", 80, False), ("version", 80, False),
                                    ("update", 90, False), ("author", 100, True),
                                    ("install", 90, False)):
            self.plugin_tree.column(col, width=width, minwidth=45, stretch=stretch,
                                    anchor=tk.CENTER if col == "enabled" else tk.W)
        tsb = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.plugin_tree.yview)
        tsb.pack(side=tk.RIGHT, fill=tk.Y)
        tsx = ttk.Scrollbar(tree_wrap, orient=tk.HORIZONTAL, command=self.plugin_tree.xview)
        tsx.pack(side=tk.BOTTOM, fill=tk.X)
        self.plugin_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.plugin_tree.configure(yscrollcommand=tsb.set, xscrollcommand=tsx.set)
        self.plugin_tree.bind("<Button-1>", self._on_tree_click)
        self.plugin_tree.bind("<<TreeviewSelect>>", lambda _e: self._on_plugin_select())
        self.plugin_tree.bind("<Double-Button-1>", self._on_plugin_double_click)

        info = ttk.LabelFrame(panes, text=T("插件说明"), padding=10)
        panes.add(info, weight=2)
        self.plugin_title = tk.StringVar(value=T("未选择插件"))
        title_lbl = ttk.Label(info, textvariable=self.plugin_title,
                              font=("Microsoft YaHei UI", 11, "bold"), justify=tk.LEFT)
        title_lbl.pack(anchor=tk.W, fill=tk.X)
        bind_wraplength(title_lbl, info, pad=8)
        self.plugin_desc = tk.StringVar(value="")
        desc_lbl = ttk.Label(info, textvariable=self.plugin_desc, justify=tk.LEFT,
                             foreground=self._palette["MUTED"])
        self.plugin_desc_label = desc_lbl
        desc_lbl.pack(anchor=tk.W, fill=tk.X, pady=(8, 0))
        bind_wraplength(desc_lbl, info, pad=8)
        self.home_link_var = tk.StringVar(value="")
        self.home_link = ttk.Label(info, textvariable=self.home_link_var,
                                   foreground=self._palette["LINK"],
                                   cursor="hand2")
        self.home_link.pack(anchor=tk.W, fill=tk.X, pady=(12, 0))
        bind_wraplength(self.home_link, info, pad=8)
        self.home_link.bind("<Button-1>", lambda _e: self._open_homepage())
        ttk.Label(info, text=T("（点击链接打开发布页 / README）"), style="Sub.TLabel").pack(anchor=tk.W, pady=(2, 0))
        edit_frame = FlowFrame(info, gap_x=5, gap_y=4)
        edit_frame.pack(fill=tk.X, pady=(16, 0))
        ttk.Button(edit_frame, text=T("编辑说明/链接…"), command=self._edit_meta)
        ttk.Button(edit_frame, text=T("恢复自动获取"), command=self._reset_meta)
        self.update_btn = ttk.Button(edit_frame, text=T("更新选中插件"), command=self._update_selected_plugin)
        ttk.Button(edit_frame, text=T("补充安装 / 脚本…"), command=self._install_plugin_dialog)

        target_row = FlowFrame(parent, gap_x=6, gap_y=4)
        target_row.pack(fill=tk.X, pady=(10, 0))
        ttk.Label(target_row, text=T("写入目标："), style="Sub.TLabel")
        saved_target = (load_settings().get("plugin_write_target") or "直接改 Profile")
        self.write_target_var = tk.StringVar(value=saved_target)
        ttk.Combobox(target_row, textvariable=self.write_target_var,
                     values=["直接改 Profile", "外挂 patch"], state="readonly",
                     width=18)
        ttk.Label(target_row,
                  text=T("（直接改 Profile：命令等同 dsh web，无 --patch；外挂 patch：写入 configs/ 并叠加 --patch）"),
                  style="Sub.TLabel")
        self.write_target_var.trace_add("write", lambda *_: self._on_write_target_change())

        tmpl_row = FlowFrame(parent, gap_x=5, gap_y=4)
        tmpl_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(tmpl_row, text=T("插件开关模板") + "：", style="Sub.TLabel")
        self.tmpl_var = tk.StringVar(value=T("（无模板）"))
        self.tmpl_combo = ttk.Combobox(tmpl_row, textvariable=self.tmpl_var,
                                       values=[T("（无模板）")], state="readonly", width=20)
        ttk.Button(tmpl_row, text=T("保存为模板"), command=self._save_template)
        ttk.Button(tmpl_row, text=T("套用模板"), command=self._apply_template)
        ttk.Button(tmpl_row, text=T("删除模板"), command=self._delete_template)
        self._refresh_template_combo()

        save_bar = FlowFrame(parent, gap_x=6, gap_y=4)
        save_bar.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(save_bar, text=T("配置名："), style="Sub.TLabel")
        self.config_name_var = tk.StringVar(value="我的配置")
        ttk.Entry(save_bar, textvariable=self.config_name_var, width=20)
        ttk.Button(save_bar, text=T("保存为长期配置并用于当前预设"), command=self._save_plugin_config)

    # ---- 预设列表 ----
    def _clear_search(self) -> None:
        self.search_var.set("")
        self._populate_list()

    def _populate_list(self) -> None:
        keyword = self.search_var.get().strip().lower()
        self.preset_listbox.delete(0, tk.END)
        self._real_indices = []
        for idx, preset in enumerate(self.presets):
            if keyword and keyword not in f"{preset.name} {preset.description} {preset.profile}".lower():
                continue
            self.preset_listbox.insert(tk.END, preset.name)
            self._real_indices.append(idx)
        if self.preset_listbox.size():
            self.preset_listbox.selection_set(0)

    def _current_preset(self) -> Optional[Preset]:
        sel = self.preset_listbox.curselection()
        if not sel or sel[0] >= len(self._real_indices):
            return None
        idx = self._real_indices[sel[0]]
        if idx >= len(self.presets):
            return None
        return self.presets[idx]

    def _on_select(self) -> None:
        preset = self._current_preset()
        if not preset:
            return
        self.name_var.set(preset.name)
        self.desc_var.set(preset.description or T("（无说明）"))
        names = [p.name for p in self.profiles] or ["web"]
        if preset.profile not in names:
            names.append(preset.profile)
        self.profile_combo.configure(values=names)
        self.profile_combo.set(self.profile_overrides.get(preset.name, preset.profile))
        self.port_var.set(preset.port)
        self.no_open_var.set(preset.no_open)
        self.show_console_var.set(preset.show_console)
        if hasattr(self, "use_patches_var"):
            self.use_patches_var.set(getattr(preset, "use_patches", True))
        self.patch_list.delete(0, tk.END)
        for raw in preset.patches:
            path = resolve_patch(raw)
            display = patch_ref_display(raw) + ("" if path else T("  （文件不存在）"))
            self.patch_list.insert(tk.END, display)
        self._refresh_cmd()
        self.config_name_var.set(f"{preset.name}{T(' - 插件配置')}")
        self._scan_plugins()

    def _on_profile_change(self, _e: Any = None) -> None:
        preset = self._current_preset()
        if preset:
            self.profile_overrides[preset.name] = self.profile_combo.get()
        self._refresh_cmd()
        self._scan_plugins()

    def _refresh_profiles(self) -> None:
        self.profiles = discover_profiles()
        messagebox.showinfo(APP_TITLE, f"{T('已刷新，发现 ')}{len(self.profiles)}{T(' 个 profile。')}")
        self._on_select()

    def _on_use_patches_change(self) -> None:
        preset = self._current_preset()
        if preset and hasattr(self, "use_patches_var"):
            preset.use_patches = bool(self.use_patches_var.get())
            save_presets(self.presets)
        self._refresh_cmd()

    def _current_patch_refs(self) -> List[str]:
        preset = self._current_preset()
        if not preset:
            return []
        if hasattr(self, "use_patches_var") and not self.use_patches_var.get():
            return []
        return list(preset.patches)

    def _current_port(self) -> str:
        raw = self.port_var.get().strip() if hasattr(self, "port_var") else ""
        return raw

    def _on_launch_opt_change(self, _event: Any = None) -> None:
        # 浏览器选项改动即时回写内存中的预设，并持久化 + 刷新命令预览
        self._save_launch_options()
        save_presets(self.presets)
        self._refresh_cmd()

    def _on_port_input_change(self, _event: Any = None) -> None:
        # 端口输入框：只刷新命令预览，不自动持久化。
        # 改完端口必须显式点“保存端口设置”（或“恢复默认”），否则下次选中预设会回退。
        self._refresh_cmd()

    def _save_port_setting(self) -> None:
        """保存端口到当前预设；留空即恢复默认端口（3080），可正常保存。"""
        preset = self._current_preset()
        if not preset:
            messagebox.showinfo(APP_TITLE, T("请先选择一个预设。"))
            return
        raw = self.port_var.get().strip()
        # 校验：除留空 / auto 外必须是 1-65535 的合法端口
        if raw and raw.lower() != "auto":
            if not raw.isdigit() or not (1 <= int(raw) <= 65535):
                messagebox.showwarning(APP_TITLE, T("端口必须是 1-65535 的数字，或留空（默认），或 auto。"))
                return
        value = raw.lower() if raw.lower() == "auto" else raw
        self.port_var.set(value)
        preset.port = value
        save_presets(self.presets)
        self._refresh_cmd()
        label = T("默认端口（3080）") if not value else (T("自动空闲端口") if value == "auto" else f"{T('固定端口 ')}{value}")
        messagebox.showinfo(APP_TITLE, f"{T('已保存：')}{label}{T('\n预设“')}{preset.name}{T('”的端口设置已持久化。')}")

    def _reset_port(self) -> None:
        """一键恢复默认端口并保存。"""
        self.port_var.set("")
        self._save_port_setting()

    def _use_auto_port(self) -> None:
        # 填入 "auto"：真正的空闲端口在启动时才向 OS 申请，避免预览与实占不一致
        self.port_var.set("auto")
        self._save_port_setting()

    def _save_launch_options(self) -> None:
        """把 no-open 写回当前预设对象（浏览器选项改动时调用）。

        端口不在此处写入：端口改动只在显式点“保存端口设置 / 恢复默认”或启动时持久化，
        避免切换复选框时把未保存的端口输入一起带进去。
        """
        preset = self._current_preset()
        if not preset:
            return
        preset.no_open = self.no_open_var.get() if hasattr(self, "no_open_var") else False
        preset.show_console = self.show_console_var.get() if hasattr(self, "show_console_var") else False

    def _refresh_cmd(self) -> None:
        preset = self._current_preset()
        if not preset:
            return
        profile = self.profile_combo.get() or preset.profile
        cmd = build_command(profile, self._current_patch_refs(),
                            self._current_port(), self.no_open_var.get() if hasattr(self, "no_open_var") else False)
        self.cmd_text.configure(state=tk.NORMAL)
        self.cmd_text.delete("1.0", tk.END)
        self.cmd_text.insert("1.0", subprocess.list2cmdline(cmd))
        self.cmd_text.configure(state=tk.DISABLED)

    # ---- patch 增删 ----
    def _add_patch(self) -> None:
        preset = self._current_preset()
        if not preset:
            return
        path = filedialog.askopenfilename(title=T("选择 patch 文件"), filetypes=[("YAML", "*.yml *.yaml"), (T("所有文件"), "*.*")],
                                          initialdir=HERE)
        if path:
            preset.patches.append(os.path.abspath(path))
            self._on_select()

    def _remove_patch(self) -> None:
        preset = self._current_preset()
        sel = self.patch_list.curselection()
        if not preset or not sel:
            return
        del preset.patches[sel[0]]
        self._on_select()

    def _open_patch(self) -> None:
        preset = self._current_preset()
        sel = self.patch_list.curselection()
        if not preset or not sel:
            return
        path = resolve_patch(preset.patches[sel[0]])
        if not path:
            messagebox.showwarning(APP_TITLE, T("该 patch 文件不存在。"))
            return
        self._open_file(path)

    # ---- 插件扫描与显示 ----
    def _load_meta_override(self) -> Dict[str, Dict[str, str]]:
        if os.path.isfile(PLUGIN_META_FILE):
            try:
                with open(PLUGIN_META_FILE, "r", encoding="utf-8-sig") as fh:
                    return json.load(fh)
            except Exception:  # noqa: BLE001
                pass
        return {}

    def _save_meta_override(self) -> None:
        try:
            with open(PLUGIN_META_FILE, "w", encoding="utf-8") as fh:
                json.dump(self._meta_override, fh, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('保存说明失败：\n')}{exc}")

    def _scan_plugins(self) -> None:
        profile_name = self.profile_combo.get() or "web"
        profile = next((p for p in self.profiles if p.name == profile_name), ProfileInfo(profile_name))
        plugins = scan_plugins(profile, self._current_patch_refs())
        for p in plugins:
            override = self._meta_override.get(p.pid, {})
            if override.get("description"):
                p.description = override["description"]
            if override.get("homepage"):
                p.homepage = override["homepage"]
        self._plugin_cache = {p.pid: p for p in plugins}
        self._plugin_baseline = {pid: p.enabled for pid, p in self._plugin_cache.items()}
        # 动态更新来源下拉（保留当前选择，若已失效则回到“全部”）
        sources = sorted({p.source for p in plugins if p.source}) or ["bundle"]
        keys = ["全部"] + sources
        self.source_combo.configure(values=disp_options(keys))
        if key_from_disp(self.source_filter_var.get()) not in keys:
            self.source_filter_var.set(disp_key("全部"))
        self._sort_reverse = False
        self._sort_key = "id"
        self._populate_plugin_tree()
        self.home_link_var.set("")

    def _visible_plugins(self) -> List[PluginInfo]:
        """当前筛选条件下“显示出来”的插件（搜索 + 来源 + 状态），未显示的不在内。

        批量启用/禁用与本方法共用同一筛选口径，保证“只对显示项生效”。
        """
        cache: Dict[str, PluginInfo] = getattr(self, "_plugin_cache", {})
        keyword = self.plugin_search_var.get().strip().lower() if hasattr(self, "plugin_search_var") else ""
        source = key_from_disp(self.source_filter_var.get()) if hasattr(self, "source_filter_var") else "全部"
        status = key_from_disp(self.status_filter_var.get()) if hasattr(self, "status_filter_var") else "全部"

        rows: List[PluginInfo] = []
        for p in cache.values():
            if source != "全部" and p.source != source:
                continue
            if status == "仅启用" and not p.enabled:
                continue
            if status == "仅禁用" and p.enabled:
                continue
            haystack = f"{p.pid} {p.package} {p.description} {p.source}".lower()
            if keyword and keyword not in haystack:
                continue
            rows.append(p)
        return rows

    def _batch_enable(self, enabled: bool) -> None:
        """把当前显示出来的插件全部设为启用/禁用；隐藏的插件不动。"""
        rows = self._visible_plugins()
        if not rows:
            messagebox.showinfo(APP_TITLE, T("当前筛选条件下没有显示的插件，无可操作项。"))
            return
        protected: List[str] = []
        for p in rows:
            if not enabled and is_core_plugin(p.pid):
                protected.append(p.pid)
                continue
            p.enabled = enabled
            if self.plugin_tree.exists(p.pid):
                self.plugin_tree.set(p.pid, "enabled", "✓" if enabled else "✗")
        self._persist_toggles_auto()
        self._populate_plugin_tree()
        verb = T("启用") if enabled else T("禁用")
        msg = f"{T('已将当前显示的 ')}{len(rows) - len(protected)}{T(' 个插件全部设为')}{verb}。\n\n"
        if protected:
            msg += f"{T('出于保护，以下核心服务插件未禁用：')}{', '.join(protected)}\n\n"
        msg += T("隐藏的插件未改动；改动已自动保存。")
        messagebox.showinfo(APP_TITLE, msg)

    def _populate_plugin_tree(self) -> None:
        """按搜索关键字 / 来源 / 状态过滤并排序后重建列表。"""
        if not hasattr(self, "plugin_tree"):
            return
        rows = self._visible_plugins()

        key = getattr(self, "_sort_key", "id")
        reverse = getattr(self, "_sort_reverse", False)
        if key == "enabled":
            rows.sort(key=lambda p: (p.enabled, p.pid.lower()), reverse=reverse)
        elif key == "name":
            rows.sort(key=lambda p: ((p.display_name or p.pid).lower(), p.pid.lower()), reverse=reverse)
        elif key == "package":
            rows.sort(key=lambda p: ((p.package or "").lower(), p.pid.lower()), reverse=reverse)
        elif key == "source":
            rows.sort(key=lambda p: (p.source.lower(), p.pid.lower()), reverse=reverse)
        elif key == "version":
            rows.sort(key=lambda p: (_version_tuple(p.version), p.pid.lower()), reverse=reverse)
        elif key == "update":
            rows.sort(key=lambda p: (bool(_update_label(p)), p.pid.lower()), reverse=reverse)
        elif key == "author":
            rows.sort(key=lambda p: ((p.author or "").lower(), p.pid.lower()), reverse=reverse)
        elif key == "install":
            rows.sort(key=lambda p: (p.install_time or "9999", p.pid.lower()), reverse=reverse)
        else:  # id
            key = "id"
            rows.sort(key=lambda p: p.pid.lower(), reverse=reverse)
        self._sort_key = key

        self.plugin_tree.delete(*self.plugin_tree.get_children())
        for p in rows:
            self.plugin_tree.insert("", tk.END, iid=p.pid,
                                    values=("✓" if p.enabled else "✗", p.display_name or "—",
                                            p.pid, p.package or "—",
                                            p.source, p.version or "—", _update_label(p),
                                            p.author or "—", p.install_time or "—"))
        shown = len(rows)
        total = len(getattr(self, "_plugin_cache", {}))
        title = f"{T('显示 ')}{shown} / {total}{T(' 个插件/功能')}"
        if shown != total:
            title += f"（✓ {sum(1 for p in rows if p.enabled)}{T(' 启用 / ✗ ')}{sum(1 for p in rows if not p.enabled)}{T(' 禁用）')}"
        self.plugin_title.set(title)
        sel = self.plugin_tree.selection()
        if sel:
            self._on_plugin_select()

    def _quick_filter(self, status: str) -> None:
        self.status_filter_var.set(disp_key(status))
        self._populate_plugin_tree()

    def _sort_by_column(self, col: str) -> None:
        mapping = {"enabled": "enabled", "name": "name", "id": "id", "package": "package", "source": "source",
                   "version": "version", "update": "update", "author": "author", "install": "install"}
        key = mapping.get(col, "id")
        if getattr(self, "_sort_key", "") == key:
            self._sort_reverse = not getattr(self, "_sort_reverse", False)
        else:
            self._sort_reverse = False
        self._sort_key = key
        display = {"enabled": "状态", "id": "ID", "package": "来源包", "source": "来源",
                   "version": "版本", "update": "可更新", "author": "作者/来源"}.get(key, "ID")
        if key in ("version", "update", "author", "install"):
            # 排序下拉不含新键，直接排列表即可，不强行设置 sort_var
            self._populate_plugin_tree()
            return
        self.sort_var.set(disp_key(display))
        self._populate_plugin_tree()

    def _on_sort_change(self, _event: Any = None) -> None:
        label_to_key = {"ID": "id", "来源包": "package", "来源": "source", "状态": "enabled"}
        self._sort_key = label_to_key.get(key_from_disp(self.sort_var.get()), "id")
        self._populate_plugin_tree()

    def _on_plugin_double_click(self, event: tk.Event) -> None:
        col = self.plugin_tree.identify_column(event.x)
        iid = self.plugin_tree.identify_row(event.y)
        if not iid:
            return
        if col == "#1":  # 双击“启用”列只切换，不打开详情
            return
        self.plugin_tree.selection_set(iid)
        self._on_plugin_select()
        # 双击非启用列：若有发布页则直接打开
        plugin = getattr(self, "_plugin_cache", {}).get(iid)
        if plugin and plugin.homepage and plugin.homepage.startswith("http"):
            self._open_url(plugin.homepage)

    def _on_tree_click(self, event: tk.Event) -> None:
        region = self.plugin_tree.identify("region", event.x, event.y)
        if region != "cell":
            return
        col = self.plugin_tree.identify_column(event.x)
        iid = self.plugin_tree.identify_row(event.y)
        if col in ("#2", "#3") and iid:  # 名称 / 插件 ID 列：点击复制
            plugin = getattr(self, "_plugin_cache", {}).get(iid)
            if plugin:
                text = (plugin.display_name or plugin.pid) if col == "#2" else plugin.pid
                self._flash_copy(text)
            return
        if col != "#1":  # 只有“启用”列可切换
            return
        iid = self.plugin_tree.identify_row(event.y)
        if not iid:
            return
        plugin = getattr(self, "_plugin_cache", {}).get(iid)
        if not plugin:
            return
        if plugin.enabled and is_core_plugin(iid):
            messagebox.showwarning(APP_TITLE, f"{T('核心服务插件不能禁用（禁用会导致 Web 启动失败）：')}{iid}")
            return
        plugin.enabled = not plugin.enabled
        self.plugin_tree.set(iid, "enabled", "✓" if plugin.enabled else "✗")
        self._persist_toggles_auto()
        self._on_plugin_select()

    def _flash_copy(self, text: str) -> None:
        """点插件名/ID 复制，并短暂浮出提示，不打断操作。"""
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except Exception:  # noqa: BLE001
            return
        try:
            tip = tk.Toplevel(self)
            tip.overrideredirect(True)
            ttk.Label(tip, text=f"{T('已复制：')}{text}", background=self._palette["TIP_BG"],
                      foreground=self._palette["TIP_FG"]).pack(padx=6, pady=3)
            tip.geometry(f"+{self.winfo_pointerx() + 14}+{self.winfo_pointery() + 14}")
            tip.after(900, tip.destroy)
        except Exception:  # noqa: BLE001
            pass

    def _on_write_target_change(self) -> None:
        s = load_settings()
        s["plugin_write_target"] = self.write_target_var.get()
        save_settings(s)

    def _install_plugin_dialog(self) -> None:
        """补充安装/脚本：自动预填 npm 包与 GitHub 地址，可手动补全；拉取版本差异由用户决定是否更新。"""
        sel = self.plugin_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, T("请先选择一个插件。"), parent=self)
            return
        plugin = getattr(self, "_plugin_cache", {}).get(sel[0])
        if not plugin:
            return
        preset = self._current_preset()
        profile = preset.profile if preset else (self.profile_combo.get() or "web")
        dsh_exe, _ = find_dsh()
        if not dsh_exe:
            messagebox.showerror(APP_TITLE, T("找不到真实 dsh CLI，无法安装插件。"), parent=self)
            return
        dlg = tk.Toplevel(self)
        dlg.title(f"{T('补充安装 / 脚本 - ')}{plugin.pid}")
        center_dialog(dlg, 620, 460)
        dlg.transient(self)
        dlg.grab_set()
        ttk.Label(dlg, text=f"{T('插件：')}{plugin.display_name or plugin.pid}",
                  font=("Microsoft YaHei UI", 11, "bold")).pack(anchor=tk.W, padx=14, pady=(14, 6))
        ttk.Label(dlg, text=T("安装渠道（自动获取，可手动修改）："), style="Sub.TLabel").pack(anchor=tk.W, padx=14)
        ttk.Label(dlg, text=T("npm 包名：")).pack(anchor=tk.W, padx=14, pady=(10, 2))
        npm_var = tk.StringVar(value=plugin.package or "")
        ttk.Entry(dlg, textvariable=npm_var, width=72).pack(fill=tk.X, padx=14)
        ttk.Label(dlg, text=T("GitHub 地址：")).pack(anchor=tk.W, padx=14, pady=(10, 2))
        home = plugin.homepage or ""
        gh_default = home if "github.com" in home else ""
        gh_var = tk.StringVar(value=gh_default)
        ttk.Entry(dlg, textvariable=gh_var, width=72).pack(fill=tk.X, padx=14)
        if not gh_default:
            ttk.Label(dlg, text=T("（无 GitHub 地址，可手动填写）"), style="Sub.TLabel").pack(anchor=tk.W, padx=14, pady=(2, 0))
        ver_var = tk.StringVar(value="")
        ver_lbl = ttk.Label(dlg, textvariable=ver_var, wraplength=560, justify=tk.LEFT,
                            foreground=self._palette["MUTED"])
        ver_lbl.pack(anchor=tk.W, fill=tk.X, padx=14, pady=(12, 0))
        bind_wraplength(ver_lbl, dlg, pad=28)

        def fetch() -> None:
            pkg = npm_var.get().strip()
            market = _market_versions(profile) or _market_versions("web")
            latest = market.get(pkg, "") or (plugin.latest_version if pkg == plugin.package else "")
            local = plugin.version if pkg == plugin.package else ""
            if latest or local:
                if latest and local and _version_tuple(latest) > _version_tuple(local):
                    diff = f"{local} -> {latest}"
                else:
                    diff = T("未发现更新或已为最新")
                ver_var.set(f"{T('本地版本：')}{local or '—'}    {T('最新版本：')}{latest or '—'}\n{T('版本差异：')}{diff}")
            else:
                ver_var.set(T("未获取到版本信息，可手动填写后安装。"))

        def run() -> None:
            spec = gh_var.get().strip() or npm_var.get().strip()
            if not spec:
                messagebox.showinfo(APP_TITLE, T("请填写 npm 包名或 GitHub 地址。"), parent=self)
                return
            spec = re.sub(r"\.git$", "", spec)
            cmd = f'& "{dsh_exe}" plugin --profile "{profile}" add "{spec}"'
            if not messagebox.askyesno(APP_TITLE, T("更新命令将在新窗口执行：\n") + cmd + "\n\n" + T("继续？"), parent=self):
                return
            subprocess.Popen(["powershell", "-NoProfile", "-NoExit", "-Command", cmd],
                             cwd=HERE, creationflags=subprocess.CREATE_NEW_CONSOLE)
            dlg.destroy()

        bar = ttk.Frame(dlg)
        bar.pack(fill=tk.X, padx=14, pady=(18, 14))
        ttk.Button(bar, text=T("拉取版本差异"), command=fetch).pack(side=tk.LEFT)
        ttk.Button(bar, text=T("安装 / 更新"), command=run).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(bar, text=T("取消"), command=dlg.destroy).pack(side=tk.RIGHT)

    def _on_plugin_select(self) -> None:
        sel = self.plugin_tree.selection()
        if not sel:
            return
        plugin = getattr(self, "_plugin_cache", {}).get(sel[0])
        if not plugin:
            return
        self.plugin_title.set(f"{plugin.pid}")
        extra = []
        if plugin.package:
            extra.append(f"{T('来源包：')}{plugin.package}")
        if plugin.source:
            extra.append(f"{T('来源：')}{plugin.source}")
        extra.append(f"{T('当前：')}{T('启用') if plugin.enabled else T('禁用')}")
        if plugin.version:
            extra.append(f"{T('版本：')}{plugin.version}")
        if plugin.author:
            extra.append(f"{T('作者：')}{plugin.author}")
        upl = _update_label(plugin)
        if upl:
            extra.append(f"{T('可更新：')}{upl}")
        self.plugin_desc.set((plugin.description or T("（暂无描述，可点下方按钮自行补充）")) + "\n\n" + " · ".join(extra))
        self.home_link_var.set(plugin.homepage or T("（暂无发布页链接，可点下方按钮补充）"))
        if hasattr(self, "update_btn"):
            self.update_btn.configure(state=tk.NORMAL if _update_label(plugin) else tk.DISABLED)

    def _update_selected_plugin(self) -> None:
        """在启动器内执行 dsh plugin --profile <profile> up <pkg>，输出实时显示在「运行输出」窗口。"""
        sel = self.plugin_tree.selection()
        if not sel:
            return
        plugin = getattr(self, "_plugin_cache", {}).get(sel[0])
        if not plugin or not plugin.package:
            messagebox.showinfo(APP_TITLE, T("该插件没有可更新的 npm 包名（来源为 bundle/自定义）。"), parent=self)
            return
        preset = self._current_preset()
        profile = preset.profile if preset else "web"
        dsh_exe, _is_electron = find_dsh()
        if not dsh_exe:
            messagebox.showerror(APP_TITLE, T("找不到真实 dsh CLI，无法更新插件。"), parent=self)
            return
        cmd = [dsh_exe, "plugin", "--profile", profile, "up", plugin.package]
        display = " ".join(cmd).replace(dsh_exe, "dsh")
        if getattr(self, "_plugin_updating", False):
            return
        if not messagebox.askyesno(APP_TITLE,
                                   T("将执行插件更新命令：\n") + display + "\n\n" + T("继续？"), parent=self):
            return
        self._plugin_updating = True
        self.update_btn.configure(state=tk.DISABLED)
        trace_cmd(display, T("开始更新插件…"), "info")
        q: "queue.Queue[Tuple[bool, str]]" = queue.Queue()

        def worker() -> None:
            try:
                r = subprocess.run(cmd, capture_output=True, env=npm_env(),
                                   encoding="utf-8", errors="replace", timeout=600,
                                   creationflags=NO_WINDOW)
                text = "\n".join(x for x in ((r.stdout or "") + "\n" + (r.stderr or "")).splitlines()
                                 if x.strip())
                q.put((r.returncode == 0, _clean_text(text, 1200)))
            except Exception as exc:  # noqa: BLE001
                q.put((False, str(exc)))

        threading.Thread(target=worker, daemon=True, name="plugin-updater").start()

        def poll() -> None:
            try:
                ok, detail = q.get_nowait()
            except queue.Empty:
                self.after(400, poll)
                return
            self._plugin_updating = False
            try:
                self.update_btn.configure(state=tk.NORMAL)
            except tk.TclError:
                pass
            if ok:
                trace_cmd(display, T("插件更新完成") + ("：" + detail[:300] if detail else ""), "ok")
            else:
                trace_cmd(display, T("插件更新失败") + ("：" + detail[:500] if detail else ""), "err")
                messagebox.showerror(APP_TITLE, T("插件更新失败：\n") + detail, parent=self)
            self._scan_plugins()

        self.after(400, poll)

    def _open_homepage(self) -> None:
        url = self.home_link_var.get()
        if url.startswith("http"):
            self._open_url(url)
        else:
            messagebox.showinfo(APP_TITLE, T("该插件没有可用发布页链接。"))

    def _edit_meta(self) -> None:
        sel = self.plugin_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, T("请先选择一个插件。"))
            return
        pid = sel[0]
        plugin = self._plugin_cache[pid]
        dlg = tk.Toplevel(self)
        dlg.title(f"{T('编辑说明 - ')}{pid}")
        center_dialog(dlg, 560, 300)
        dlg.transient(self)
        dlg.grab_set()
        ttk.Label(dlg, text=T("描述：")).pack(anchor=tk.W, padx=12, pady=(12, 2))
        desc = tk.StringVar(value=self._meta_override.get(pid, {}).get("description", plugin.description))
        ttk.Entry(dlg, textvariable=desc, width=70).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text=T("发布页 / README 链接：")).pack(anchor=tk.W, padx=12, pady=(10, 2))
        home = tk.StringVar(value=self._meta_override.get(pid, {}).get("homepage", plugin.homepage))
        ttk.Entry(dlg, textvariable=home, width=70).pack(fill=tk.X, padx=12)
        ttk.Label(dlg, text=T("（留空并保存可恢复自动获取的值）"), style="Sub.TLabel").pack(anchor=tk.W, padx=12, pady=(4, 0))

        def save() -> None:
            entry = self._meta_override.setdefault(pid, {})
            entry["description"] = desc.get().strip()
            entry["homepage"] = home.get().strip()
            self._save_meta_override()
            dlg.destroy()
            self._scan_plugins()
            messagebox.showinfo(APP_TITLE, T("说明已保存。"), parent=self)

        ttk.Button(dlg, text=T("保存"), command=save).pack(pady=18)

    def _reset_meta(self) -> None:
        sel = self.plugin_tree.selection()
        if not sel or sel[0] not in self._meta_override:
            return
        del self._meta_override[sel[0]]
        self._save_meta_override()
        self._scan_plugins()

    def _is_independent_profile(self, profile_name: str = "") -> bool:
        if not profile_name:
            profile_name = self.profile_combo.get() if hasattr(self, "profile_combo") else ""
        return is_independent_profile(profile_name)

    def _persist_plugin_toggles(self, show_message: bool = False, allow_builtin: bool = False) -> bool:
        """把变化的插件开关直接写进该 profile 自身配置（allow_builtin 时也允许内置 profile）。"""
        profile = self.profile_combo.get() if hasattr(self, "profile_combo") else ""
        if not profile or (not allow_builtin and not self._is_independent_profile(profile)):
            return False
        cache = getattr(self, "_plugin_cache", {})
        baseline = getattr(self, "_plugin_baseline", {})
        changes = {pid: (p.enabled, p.package)
                   for pid, p in cache.items()
                   if pid in baseline and baseline[pid] != p.enabled}
        if not changes:
            if show_message:
                messagebox.showinfo(APP_TITLE, T("独立 Profile 未更改任何插件开关。"))
            return True
        count, err = save_plugins_to_profile(profile, changes, allow_builtin=allow_builtin)
        if err:
            messagebox.showerror(APP_TITLE, f"{T('写入 profile 配置失败：\n')}{err}")
            return False
        self._plugin_baseline = {pid: p.enabled for pid, p in cache.items()}
        if show_message:
            messagebox.showinfo(
                APP_TITLE,
                f"{T('插件开关已写入该 profile 自身配置，启动命令无需 --patch。')}\n\n"
                + f"{T('已写入 ')}{count}{T(' 项。')}")
        return True

    def _write_preset_plugin_patch(self, name: str, show_message: bool = False) -> bool:
        """内置 profile：把当前勾选写成 configs/ 下的 patch 并挂到当前预设。返回是否成功。"""
        preset = self._current_preset()
        cache = getattr(self, "_plugin_cache", {})
        if not preset or not cache:
            return False
        filename = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name).strip("_") or "config"
        path = os.path.join(PATCH_DIR, filename + ".yml")
        payload = [
            {"id": p.pid, "name": p.package, "disabled": not p.enabled}
            for p in cache.values()
        ]
        comment = (
            T("# 由 DSH Web 配置启动器生成 —— 插件启用/禁用配置\n")
             + f"{T('# 配置名：')}{name}{T('    生成时间：')}{datetime.now():%Y-%m-%d %H:%M:%S}\n"
             + T("# 勾选状态见下方 disabled：false=启用，true=禁用\n")
        )
        try:
            write_patch(path, payload, comment)
        except Exception as exc:  # noqa: BLE001
            if show_message:
                messagebox.showerror(APP_TITLE, f"{T('保存配置失败：\n')}{exc}")
            return False

        # 若当前预设已引用同名旧配置则替换，否则追加
        existing = [p for p in preset.patches if os.path.abspath(resolve_patch(p) or p) == os.path.abspath(path)]
        if existing:
            idx = preset.patches.index(existing[0])
            preset.patches[idx] = os.path.relpath(path, HERE)
        else:
            preset.patches.append(os.path.relpath(path, HERE))
        save_presets(self.presets)
        self._on_select()
        if show_message:
            messagebox.showinfo(APP_TITLE,
                                f"{T('配置“')}{name}{T('”已保存并长期存储：\n')}{path}{T('\n\n已挂到预设“')}{preset.name}{T('”，下次启动自动叠加。')}")
        return True

    def _persist_toggles_auto(self) -> None:
        """点击“启用/禁用”后按“写入目标”自动持久化。"""
        target = getattr(self, "write_target_var", None)
        mode = target.get() if target else ""
        if "patch" not in mode:  # 默认：直接改 profile（含内置 web）
            self._persist_plugin_toggles(allow_builtin=True)
            return
        profile = self.profile_combo.get() if hasattr(self, "profile_combo") else ""
        if self._is_independent_profile(profile):
            self._persist_plugin_toggles()
            return
        preset = self._current_preset()
        if not preset:
            return
        # 文件名以预设名固定，重复点击覆盖同一文件，不累积
        base = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", preset.name).strip("_") or "config"
        self._write_preset_plugin_patch(base + "_插件配置", show_message=False)

    # ---- 插件开关模板 ----
    def _templates(self) -> Dict[str, Any]:
        s = load_settings()
        t = s.get("plugin_templates", {})
        return t if isinstance(t, dict) else {}

    def _refresh_template_combo(self) -> None:
        if not hasattr(self, "tmpl_combo"):
            return
        names = sorted(self._templates().keys())
        self.tmpl_combo.configure(values=names or [T("（无模板）")])
        if names:
            if self.tmpl_var.get() not in names:
                self.tmpl_var.set(names[0])
        else:
            self.tmpl_var.set(T("（无模板）"))

    def _save_template(self) -> None:
        if not getattr(self, "_plugin_cache", None):
            messagebox.showinfo(APP_TITLE, T("请先在插件页选择/扫描插件。"))
            return
        name = simpledialog.askstring(APP_TITLE, T("模板名称："), parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        toggles = {pid: p.enabled for pid, p in self._plugin_cache.items()}
        try:
            s = load_settings()
            t = s.get("plugin_templates", {})
            if not isinstance(t, dict):
                t = {}
            t[name] = {"profile": self.profile_combo.get() or "web", "toggles": toggles}
            s["plugin_templates"] = t
            save_settings(s)
            self._refresh_template_combo()
            self.tmpl_var.set(name)
            messagebox.showinfo(APP_TITLE, f"{T('模板已保存：')}{name}")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('模板保存失败：')}{exc}")

    def _apply_template(self) -> None:
        name = self.tmpl_var.get() if hasattr(self, "tmpl_var") else ""
        t = self._templates()
        if not name or name not in t:
            messagebox.showinfo(APP_TITLE, T("没有可套用的模板。"))
            return
        toggles = t[name].get("toggles", {}) if isinstance(t[name], dict) else {}
        changed = 0
        for pid, p in getattr(self, "_plugin_cache", {}).items():
            if pid in toggles and not is_core_plugin(pid):
                p.enabled = bool(toggles[pid])
                changed += 1
        self._persist_toggles_auto()
        self._populate_plugin_tree()
        messagebox.showinfo(APP_TITLE, f"{T('已套用模板：')}{name}（{changed}）")

    def _delete_template(self) -> None:
        name = self.tmpl_var.get() if hasattr(self, "tmpl_var") else ""
        t = self._templates()
        if not name or name not in t:
            messagebox.showinfo(APP_TITLE, T("没有可删除的模板。"))
            return
        try:
            s = load_settings()
            s["plugin_templates"].pop(name, None)
            save_settings(s)
            self._refresh_template_combo()
            messagebox.showinfo(APP_TITLE, f"{T('模板已删除：')}{name}")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('模板保存失败：')}{exc}")

    def _save_plugin_config(self) -> None:
        """手动保存（保留按钮作为显式命名入口）：按“写入目标”决定写 profile 还是 patch。"""
        preset = self._current_preset()
        cache = getattr(self, "_plugin_cache", {})
        if not preset or not cache:
            return
        target = getattr(self, "write_target_var", None)
        mode = target.get() if target else ""
        if "patch" not in mode:
            self._persist_plugin_toggles(show_message=True, allow_builtin=True)
            return
        if self._is_independent_profile(self.profile_combo.get() or preset.profile):
            self._persist_plugin_toggles(show_message=True)
            return
        name = self.config_name_var.get().strip() or "我的插件配置"
        self._write_preset_plugin_patch(name, show_message=True)

    # ---- 预设管理 ----
    def _new_preset(self) -> None:
        self._preset_dialog(T("新建预设"), Preset(T("新预设"), "", self.profile_combo.get() or "web", []), allow_new_profile=True)

    def _copy_preset(self) -> None:
        src = self._current_preset()
        if src:
            # 复制时也带上端口/浏览器选项；端口若已固定则留空，避免两个预设抢同一端口
            copy_port = src.port
            if copy_port and copy_port.lower() != "auto" and copy_port.isdigit():
                copy_port = ""  # 固定端口副本默认留空，提示用户重新指定
            self._preset_dialog(T("复制预设"), Preset(src.name + T(" - 副本"), src.description, src.profile,
                                                   list(src.patches), copy_port, src.no_open, src.show_console,
                                                   src.base_layer, src.use_patches), allow_new_profile=False)

    @staticmethod
    def _preset_config_files(preset: "Preset") -> List[str]:
        """列出该预设在 configs/ 下、由本启动器生成的配置文件绝对路径。

        只处理 configs/ 目录内的文件，绝不触及 ~/.dsh/profiles 下的系统 profile。
        匹配两条：(a) 预设 patches 里指向 configs/ 的文件；(b) 文件头带本启动器
        标记且“配置名”包含预设名的文件（覆盖快照/插件配置等历史遗留）。
        """
        found = set()
        for p in preset.patches:
            if not p:
                continue
            ap = p if os.path.isabs(p) else os.path.join(HERE, p)
            ap = os.path.normpath(ap)
            try:
                if os.path.commonpath([ap, PATCH_DIR]) == PATCH_DIR and os.path.isfile(ap):
                    found.add(ap)
            except ValueError:
                pass
        try:
            for fn in os.listdir(PATCH_DIR):
                if not fn.lower().endswith((".yml", ".yaml")):
                    continue
                fp = os.path.normpath(os.path.join(PATCH_DIR, fn))
                if fp in found or not os.path.isfile(fp):
                    continue
                try:
                    with open(fp, "r", encoding="utf-8") as fh:
                        head = "".join(fh.readline() for _ in range(4))
                except Exception:  # noqa: BLE001
                    continue
                if "DSH Web 配置启动器" in head and preset.name in head:
                    found.add(fp)
        except Exception:  # noqa: BLE001
            pass
        return sorted(found)

    def _delete_preset(self) -> None:
        preset = self._current_preset()
        if not preset:
            return
        if len(self.presets) <= 1:
            messagebox.showwarning(APP_TITLE, T("至少保留一个预设。"))
            return
        # 其它预设仍在引用的配置文件要保留，避免误删共享 patch。
        keep = set()
        for other in self.presets:
            if other is preset:
                continue
            for fp in self._preset_config_files(other):
                keep.add(os.path.normcase(fp))
        targets = [fp for fp in self._preset_config_files(preset)
                   if os.path.normcase(fp) not in keep]
        # 独立 Profile：仅当没有其它预设引用、且不是系统内置 profile 时才一并删除。
        profile_used = any(o is not preset and o.profile == preset.profile for o in self.presets)
        plow = (preset.profile or "").lower()
        del_profile = (not profile_used and plow not in SHIPPED_PROFILE_NAMES
                       and plow != "rescue" and bool(preset.profile))
        msg = f"{T('确定删除预设“')}{preset.name}{T('”及其生成的配置文件？（不影响系统内置 web/desktop 等 profile）')}"
        if targets:
            msg += "\n" + T("将删除：") + "\n" + "\n".join(os.path.basename(f) for f in targets)
        if del_profile:
            msg += "\n" + f"{T('同时删除独立 Profile：')}{preset.profile}"
        if messagebox.askyesno(APP_TITLE, msg):
            for fp in targets:
                try:
                    os.remove(fp)
                except Exception as exc:  # noqa: BLE001
                    messagebox.showwarning(APP_TITLE, f"{T('删除配置文件失败：\n')}{exc}")
            if del_profile:
                ok, err = delete_isolated_profile(preset.profile)
                if not ok:
                    messagebox.showwarning(APP_TITLE, f"{T('删除独立 Profile 失败：\n')}{err}")
            self.presets.remove(preset)
            save_presets(self.presets)
            self.profiles = discover_profiles()
            # 先重建列表与 _real_indices，再刷新 profile。
            # _refresh_profiles 内部会调用 _on_select；若列表仍是删除前的，
            # <<ListboxSelect>> 会用失效索引访问已缩短的 presets → IndexError。
            self.preset_listbox.selection_clear(0, tk.END)
            self._populate_list()
            if hasattr(self, "profile_combo"):
                self._refresh_profiles()
            else:
                self._on_select()

    def _preset_dialog(self, title: str, preset: Preset, allow_new_profile: bool = True) -> None:
        dlg = tk.Toplevel(self)
        dlg.title(title)
        # 不再固定 320 高：内容 reqh 约 460，固定高度会把底部“确定”按钮挤扁到看不见文字。
        center_dialog(dlg, 600, 700, min_w=420, min_h=420)
        dlg.transient(self)
        dlg.grab_set()

        ttk.Label(dlg, text=T("名称：")).pack(anchor=tk.W, padx=12, pady=(12, 2))
        name = tk.StringVar(value=preset.name)
        name_entry = ttk.Entry(dlg, textvariable=name, width=60)
        name_entry.pack(fill=tk.X, padx=12)
        name_entry.bind("<KeyRelease>", lambda _e: _refresh_preview())

        ttk.Label(dlg, text=T("说明：")).pack(anchor=tk.W, padx=12, pady=(10, 2))
        desc = tk.StringVar(value=preset.description)
        ttk.Entry(dlg, textvariable=desc, width=60).pack(fill=tk.X, padx=12)

        # ---- Profile 选择：使用现有 / 新建独立 Profile ----
        existing = [p.name for p in self.profiles]
        prof = tk.StringVar(value=preset.profile if preset.profile in existing else (existing[0] if existing else "web"))
        new_name = tk.StringVar(value="")
        template = tk.StringVar(value="web")
        # 默认沿用 v1.3.0 的“现有 Profile + 起始层(Patch/Home/...)”流程；
        # 新建独立 Profile 保留为可选项，不再抢占默认路径。
        default_mode = "existing"
        mode = tk.StringVar(value=default_mode)

        pf = ttk.LabelFrame(dlg, text="Profile", padding=8)
        pf.pack(fill=tk.X, padx=12, pady=(12, 0))
        ttk.Radiobutton(pf, text=T("使用现有 Profile"), variable=mode, value="existing",
                        command=lambda: (_toggle_profile(), _refresh_preview())).pack(anchor=tk.W)
        row_existing = ttk.Frame(pf)
        row_existing.pack(fill=tk.X, pady=(2, 4))
        prof_cb = ttk.Combobox(row_existing, textvariable=prof, values=existing,
                               state="readonly", width=30)
        prof_cb.pack(side=tk.LEFT)
        prof_cb.bind("<<ComboboxSelected>>", lambda _e: _refresh_preview())
        ttk.Radiobutton(pf, text=T("新建独立 Profile（与 web/desktop 完全隔离）"),
                        variable=mode, value="new",
                        command=lambda: (_toggle_profile(), _refresh_preview())).pack(anchor=tk.W, pady=(6, 0))
        row_new = ttk.Frame(pf)
        row_new.pack(fill=tk.X, pady=(2, 0))
        ttk.Label(row_new, text=T("新 Profile 名称：")).pack(side=tk.LEFT)
        new_name_entry = tk.Entry(row_new, textvariable=new_name, width=24)
        new_name_entry.pack(side=tk.LEFT, padx=4)
        new_name_entry.bind("<KeyRelease>", lambda _e: _refresh_preview())
        ttk.Label(row_new, text=T("模板来源：")).pack(side=tk.LEFT, padx=(10, 0))
        template_cb = ttk.Combobox(row_new, textvariable=template, values=PROFILE_TEMPLATE_NAMES,
                                   state="readonly", width=12)
        template_cb.pack(side=tk.LEFT, padx=4)
        template_cb.bind("<<ComboboxSelected>>", lambda _e: _refresh_preview())
        pf_hint = ttk.Label(pf, text=T("说明：新建的 Profile 拥有独立的 node_modules 与配置目录，与 web/desktop 互不干扰。"),
                            style="Sub.TLabel", justify=tk.LEFT)
        pf_hint.pack(anchor=tk.W, fill=tk.X, pady=(4, 0))
        bind_wraplength(pf_hint, pf, pad=8)

        def _toggle_profile() -> None:
            state_existing = tk.NORMAL if mode.get() == "existing" else tk.DISABLED
            state_new = tk.NORMAL if mode.get() == "new" else tk.DISABLED
            for w in row_existing.winfo_children():
                try:
                    w.configure(state=state_existing)
                except Exception:  # noqa: BLE001
                    pass
            for w in row_new.winfo_children():
                try:
                    w.configure(state=state_new)
                except Exception:  # noqa: BLE001
                    pass
            try:
                _refresh_preview()
            except NameError:
                pass

        # ---- 起始配置层 ----
        ttk.Label(dlg, text=T("起始配置层（详见下方说明）：")).pack(anchor=tk.W, padx=12, pady=(12, 2))
        layer_vars = {k: layer_display(k) for k in LAYER_KEYS}
        layer_rev = {v: k for k, v in layer_vars.items()}
        layer = tk.StringVar(value=layer_vars.get(preset.base_layer, layer_vars["patch"]))
        layer_cb = ttk.Combobox(dlg, textvariable=layer, values=[layer_vars[k] for k in LAYER_KEYS],
                                state="readonly", width=30)
        layer_cb.pack(fill=tk.X, padx=12)
        layer_cb.bind("<<ComboboxSelected>>", lambda _e: _refresh_preview())
        p = self._palette
        help_text = tk.Text(dlg, height=4, wrap=tk.WORD, font=("Microsoft YaHei UI", 9),
                            bg=p["CARD"], fg=p["MUTED"], relief=tk.FLAT, highlightthickness=0)
        help_text.pack(fill=tk.X, padx=12, pady=(6, 0))
        help_text.insert("1.0", layer_help())
        help_text.configure(state=tk.DISABLED)

        # ---- patch 开关 + 启动命令预览 ----
        no_patch = tk.BooleanVar(value=False)
        ttk.Checkbutton(dlg, text=T("不使用 patch 启动（命令仅 dsh --profile，不生成配置快照）"),
                        variable=no_patch,
                        command=lambda: _refresh_preview()).pack(anchor=tk.W, padx=12, pady=(6, 0))
        ttk.Label(dlg, text=T("启动命令预览"), style="Section.TLabel").pack(anchor=tk.W, padx=12, pady=(8, 2))
        preview = tk.Text(dlg, height=2, font=("Consolas", 9), wrap=tk.WORD,
                          background=p["PREVIEW_BG"], fg=p["PREVIEW_FG"],
                          insertbackground=p["PREVIEW_FG"],
                          relief=tk.SOLID, borderwidth=1, highlightbackground=p["BORDER"])
        preview.pack(fill=tk.X, padx=12)
        preview.configure(state=tk.DISABLED)

        def _refresh_preview() -> None:
            pv_prof = (new_name.get().strip() if mode.get() == "new" else prof.get()) or "web"
            parts = ["dsh", "--profile", pv_prof]
            if not no_patch.get():
                ly = layer_rev.get(layer.get(), "patch")
                safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", name.get().strip() or T("新预设"))
                order = LAYER_KEYS[:LAYER_KEYS.index(ly) + 1]
                for lk in order:
                    parts += ["--patch", os.path.join("configs", safe + "_" + lk + ".yml")]
            try:
                preview.configure(state=tk.NORMAL)
                preview.delete("1.0", tk.END)
                preview.insert("1.0", " ".join(parts))
                preview.configure(state=tk.DISABLED)
            except tk.TclError:
                pass

        def save() -> None:
            n = name.get().strip()
            if not n:
                messagebox.showwarning(APP_TITLE, T("请填写名称。"), parent=dlg)
                return
            # Profile 解析
            if mode.get() == "new":
                ok, err = create_isolated_profile(new_name.get().strip(), template.get())
                if not ok:
                    messagebox.showerror(APP_TITLE, err, parent=dlg)
                    return
                preset.profile = new_name.get().strip()
                messagebox.showinfo(APP_TITLE,
                                    f"{T('已创建独立 Profile：')}{preset.profile}", parent=dlg)
                self.profiles = discover_profiles()
            else:
                preset.profile = prof.get()
            preset.name, preset.description = n, desc.get().strip()
            new_layer = layer_rev.get(layer.get(), "patch")
            preset.base_layer = new_layer
            if no_patch.get():
                # 用户明确要求“只 dsh --profile，不挂 patch”：不生成快照、清空叠加层。
                preset.patches = []
            else:
                # 真正按 dsh 四层机制：按起始层生成 bundle/profile/home/patch
                # 各层独立快照，并以多个 --patch 依次叠加（argv 顺序=优先级递增）。
                try:
                    snaps = save_layer_snapshots(n, preset.profile, new_layer)
                except Exception as exc:  # noqa: BLE001
                    messagebox.showerror(APP_TITLE, f"{T('生成配置快照失败：\n')}{exc}", parent=dlg)
                    return
                preset.patches = snaps + [p for p in preset.patches if p not in snaps]
            self.presets.append(preset)
            save_presets(self.presets)
            dlg.destroy()
            self._populate_list()
            for i, p in enumerate(self.presets):
                if p.name == n:
                    self.preset_listbox.selection_clear(0, tk.END)
                    self.preset_listbox.selection_set(i)
                    break
            self._on_select()

        btnbar = ttk.Frame(dlg)
        btnbar.pack(fill=tk.X, pady=(10, 14))
        ttk.Button(btnbar, text=T("取消"), command=dlg.destroy).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(btnbar, text=T("确定"), command=save).pack(side=tk.RIGHT, padx=(0, 12))
        _toggle_profile()
        dlg.after(80, _refresh_preview)

    # ---- 配置整理 Tab ----
    def _config_refs(self, rel: str) -> List[str]:
        """返回引用该配置文件的预设名。"""
        try:
            target = os.path.normcase(os.path.abspath(os.path.join(HERE, rel)))
        except Exception:  # noqa: BLE001
            return []
        refs: List[str] = []
        for p in self.presets:
            for raw in p.patches:
                try:
                    rp = os.path.normcase(os.path.abspath(resolve_patch(raw) or raw))
                except Exception:  # noqa: BLE001
                    rp = ""
                if rp == target or os.path.normcase(raw.replace("/", "\\")) == os.path.normcase(rel.replace("/", "\\")):
                    refs.append(p.name)
                    break
        return refs

    def _refresh_organizer(self) -> None:
        if not hasattr(self, "organizer_tree"):
            return
        for row in self.organizer_tree.get_children():
            self.organizer_tree.delete(row)
        try:
            files = [f for f in os.listdir(PATCH_DIR)
                     if f.lower().endswith(".yml") and os.path.isfile(os.path.join(PATCH_DIR, f))]
        except Exception:  # noqa: BLE001
            files = []
        for fn in sorted(files):
            rel = os.path.join("configs", fn)
            abspath = os.path.join(PATCH_DIR, fn)
            layer = config_layer_of(abspath)
            src = ""
            try:
                with open(abspath, "r", encoding="utf-8") as fh:
                    head = "".join(fh.readline() for _ in range(8))
                m = re.search(r"来源\s*Profile[：:]\s*(\S+)", head)
                if m:
                    src = m.group(1)
            except Exception:  # noqa: BLE001
                pass
            refs = self._config_refs(rel)
            self.organizer_tree.insert("", tk.END, values=(
                LAYER_EN.get(layer, layer), fn, src or "-",
                ", ".join(refs) if refs else T("（无）"), rel))
        # 冗余独立 Profile：原生 dsh 的 profile 目录，不放在 configs/ 下，
        # 但确实由本启动器创建/使用；在这里列出以便清理，避免“提示已存在却找不到”。
        try:
            pdirs = sorted(os.listdir(os.path.join(DSH_HOME, "profiles")))
        except Exception:  # noqa: BLE001
            pdirs = []
        for pn in pdirs:
            low = pn.lower()
            if low in SHIPPED_PROFILE_NAMES or low == "rescue":
                continue
            pfull = os.path.join(DSH_HOME, "profiles", pn)
            if not os.path.isdir(pfull) or not os.path.isfile(os.path.join(pfull, "package.json")):
                continue
            marked = os.path.isfile(os.path.join(pfull, "dsh-launcher-created.json"))
            tag = T("本启动器创建") if marked else T("外部创建")
            refs = self._profile_refs(pn)
            self.organizer_tree.insert("", tk.END, values=(
                T("独立 Profile"), pn, tag,
                ", ".join(refs) if refs else T("（无）"), "@profile:" + pn))

    def _organizer_new(self) -> None:
        name = tk.simpledialog.askstring(APP_TITLE, T("新配置名称："), parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        prof = tk.simpledialog.askstring(APP_TITLE, "Profile:", parent=self)
        if not prof or not prof.strip():
            return
        layers = [f"{k}: {LAYER_ZH[k]}" for k in LAYER_KEYS]
        layer = tk.simpledialog.askstring(APP_TITLE,
                                         T("起始层") + " (" + ",".join(layers) + "):",
                                         parent=self)
        if not layer:
            return
        key = layer.split(":")[0].strip()
        if key not in LAYER_KEYS:
            messagebox.showwarning(APP_TITLE, T("起始层无效。"), parent=self)
            return
        try:
            save_layer_snapshot(name, prof.strip(), key)
            self._refresh_organizer()
            messagebox.showinfo(APP_TITLE, T("配置文件已创建。"), parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('生成配置快照失败：\n')}{exc}", parent=self)

    def _organizer_rename(self) -> None:
        sel = self.organizer_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, T("请先选中一个配置文件。"), parent=self)
            return
        rel = str(self.organizer_tree.item(sel[0], "values")[4])
        if rel.startswith("@profile:"):
            messagebox.showinfo(APP_TITLE, T("独立 Profile 不支持在此改名。"), parent=self)
            return
        old = os.path.join(HERE, rel)
        if not os.path.isfile(old):
            messagebox.showwarning(APP_TITLE, T("配置文件不存在。"), parent=self)
            return
        base = os.path.basename(old)
        new_base = tk.simpledialog.askstring(APP_TITLE, T("新配置名称："),
                                             initialvalue=base[:-4], parent=self)
        if not new_base or not new_base.strip():
            return
        new_base = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", new_base.strip()) + ".yml"
        dest = os.path.join(PATCH_DIR, new_base)
        if os.path.abspath(dest) == os.path.abspath(old):
            return
        if os.path.exists(dest):
            messagebox.showwarning(APP_TITLE, T("配置文件已存在。"), parent=self)
            return
        try:
            os.rename(old, dest)
            for p in self.presets:
                p.patches = [("configs\\" + new_base) if (r.replace("/", "\\") == rel.replace("/", "\\"))
                             else r for r in p.patches]
            save_presets(self.presets)
            self._refresh_organizer()
            self._on_select()
            messagebox.showinfo(APP_TITLE, T("配置文件已重命名。"), parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('重命名配置文件失败：\n')}{exc}", parent=self)

    def _profile_refs(self, name: str) -> List[str]:
        """返回引用该 profile 的预设名。"""
        return [p.name for p in self.presets if p.profile == name]

    def _organizer_delete(self) -> None:
        sel = self.organizer_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, T("请先选中一个配置文件。"), parent=self)
            return
        rel = str(self.organizer_tree.item(sel[0], "values")[4])
        if rel.startswith("@profile:"):
            pname = rel.split(":", 1)[1]
            if pname.lower() in SHIPPED_PROFILE_NAMES or pname.lower() == "rescue":
                messagebox.showwarning(APP_TITLE, T("系统内置 profile 不允许删除。"), parent=self)
                return
            refs = self._profile_refs(pname)
            if refs:
                messagebox.showwarning(APP_TITLE,
                                       f"{T('该 Profile 仍被这些预设引用：')}{', '.join(refs)}", parent=self)
                return
            if not messagebox.askyesno(APP_TITLE,
                                       f"{T('确定删除独立 Profile：')}{pname}？", parent=self):
                return
            ok, err = delete_isolated_profile(pname)
            if ok:
                self.profiles = discover_profiles()
                self._refresh_organizer()
                messagebox.showinfo(APP_TITLE, T("独立 Profile 已删除。"), parent=self)
            else:
                messagebox.showerror(APP_TITLE, f"{T('删除独立 Profile 失败：\n')}{err}", parent=self)
            return
        abspath = os.path.join(HERE, rel)
        refs = self._config_refs(rel)
        msg = f"{T('确定删除配置文件')}{os.path.basename(abspath)}？"
        if refs:
            msg += "\n" + T("仍被这些预设引用：") + ", ".join(refs)
        if not messagebox.askyesno(APP_TITLE, msg, parent=self):
            return
        try:
            if os.path.isfile(abspath):
                os.remove(abspath)
            for p in self.presets:
                p.patches = [r for r in p.patches
                             if os.path.normcase(r.replace("/", "\\")) != os.path.normcase(rel.replace("/", "\\"))]
            save_presets(self.presets)
            self._refresh_organizer()
            self._on_select()
            messagebox.showinfo(APP_TITLE, T("配置文件已删除。"), parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('删除配置文件失败：\n')}{exc}", parent=self)

    def _build_organizer_tab(self, parent: ttk.Frame) -> None:
        org_intro = ttk.Label(parent, text=T("按四层维度整理 configs/ 下的配置文件。可新建、重命名、删除、打开。"),
                              style="Sub.TLabel", justify=tk.LEFT)
        org_intro.pack(anchor=tk.W, fill=tk.X, pady=(0, 8))
        bind_wraplength(org_intro, parent, pad=8)
        box = ttk.Frame(parent)
        box.pack(fill=tk.BOTH, expand=True)
        cols = ("layer", "file", "profile", "refs", "path")
        self.organizer_tree = ttk.Treeview(box, columns=cols, show="headings", selectmode="browse")
        for key, label, width in (("layer", T("起始层"), 90), ("file", T("配置名"), 220),
                                  ("profile", T("来源 Profile："), 130),
                                  ("refs", T("被引用的预设"), 180), ("path", T("文件"), 220)):
            self.organizer_tree.heading(key, text=label)
            self.organizer_tree.column(key, width=width, anchor=tk.W)
        self.organizer_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        osb = ttk.Scrollbar(box, orient=tk.VERTICAL, command=self.organizer_tree.yview)
        osb.pack(side=tk.RIGHT, fill=tk.Y)
        self.organizer_tree.configure(yscrollcommand=osb.set)
        bar = ttk.Frame(parent)
        bar.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(bar, text=T("＋ 新建"), command=self._organizer_new).pack(side=tk.LEFT)
        ttk.Button(bar, text=T("重命名"), command=self._organizer_rename).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(bar, text=T("删除"), command=self._organizer_delete).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(bar, text=T("打开文件"), command=lambda: self._organizer_open()).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(bar, text=T("刷新"), command=self._refresh_organizer).pack(side=tk.LEFT, padx=(4, 0))
        self._refresh_organizer()

    def _organizer_open(self) -> None:
        sel = self.organizer_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, T("请先选中一个配置文件。"), parent=self)
            return
        rel = str(self.organizer_tree.item(sel[0], "values")[4])
        if rel.startswith("@profile:"):
            pname = rel.split(":", 1)[1]
            folder = os.path.join(DSH_HOME, "profiles", pname)
            if os.path.isdir(folder):
                self._open_file(folder)
            return
        self._open_file(os.path.join(HERE, rel))

    def _open_presets_file(self) -> None:
        if not os.path.isfile(PRESETS_FILE):
            save_presets(self.presets)
        self._open_file(PRESETS_FILE)

    # ---- 系统打开 ----
    def _open_file(self, path: str) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                subprocess.run(["xdg-open", path], check=False)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('无法打开文件：\n')}{exc}")

    def _open_url(self, url: str) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(url)  # type: ignore[attr-defined]
            else:
                import webbrowser
                webbrowser.open(url)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"{T('无法打开链接：\n')}{exc}")

    # ---- 启动 ----
    def launch(self, silent: bool = False) -> None:
        preset = self._current_preset()
        if not preset:
            return
        dsh_exe, is_electron = find_dsh()
        if not dsh_exe:
            if silent:
                trace_cmd("启动 DSH", T("未在 PATH 中找到 dsh 命令"), "err")
                return
            messagebox.showerror(APP_TITLE, T("未在 PATH 中找到 dsh 命令。\n请确认 DSH CLI 已安装并加入 PATH，或从能运行 dsh 的终端启动本工具。"))
            return
        profile = self.profile_combo.get() or preset.profile
        # 启动前自愈：旧版独立 profile（克隆 bundle 但无 node_modules）会导致
        # 插件全部 skip；自动补一个指向 web 的 junction 共享已装插件。
        ensure_profile_plugin_access(profile)
        patches = self._current_patch_refs()
        port = self._current_port()
        # "auto"：启动时才真正向 OS 要一个空闲端口（避免预览与实际不一致的窗口期）
        if port.lower() == "auto":
            port = str(pick_free_port())
            self.port_var.set(port)
        no_open = self.no_open_var.get() if hasattr(self, "no_open_var") else False
        if is_electron and (port or no_open) and not silent:
            messagebox.showwarning(APP_TITLE,
                T("当前 PATH 中的 dsh 是桌面版包装器，不支持自定义端口 / 不打开浏览器选项。\n")
                 + T("这些设置可能被忽略。建议安装真实的 DSH CLI 并放在 PATH 靠前位置。"))
        cmd = build_command(profile, patches, port, no_open)
        # 端口占用预检：dsh 默认 3080，多个实例争同一端口会静默失败
        effective_port = 3080 if (not port or port.lower() == "auto") else None
        if port and port.isdigit():
            effective_port = int(port)
        if effective_port is not None and port_in_use(effective_port):
            # 端口被占用必须换端口，否则 dsh 会静默失败（点启动没反应）
            if not silent:
                choice = messagebox.askyesno(
                    APP_TITLE,
                    f"{T('端口 ')}{effective_port}{T(' 已被占用（可能已有 dsh 实例在跑）。\n\n')}"
                     + T("是否自动换一个空闲端口启动？\n")
                     + T("· 是(Y)：换端口启动（推荐）\n")
                     + T("· 否(N)：取消本次启动"))
                if not choice:
                    return
            else:
                trace_cmd("启动 DSH", f"{T('端口 ')}{effective_port}{T(' 已占用，自动换空闲端口')}", "warn")
            port = str(pick_free_port())
            self.port_var.set(port)
            no_open = self.no_open_var.get() if hasattr(self, "no_open_var") else False
            cmd = build_command(profile, patches, port, no_open)
        # 把当前端口/no-open 固化回预设并持久化，方便下次复用同一套启动参数
        preset.port, preset.no_open = port, no_open
        save_presets(self.presets)
        # Windows 上 dsh 是 .cmd 文件，CreateProcess 无法按裸名 "dsh" 找到它，
        # 必须用 shutil.which 返回的完整路径（含扩展名）启动。
        cmd[0] = dsh_exe
        missing = [raw for raw in patches if resolve_patch(raw) is None]
        if missing:
            if silent:
                trace_cmd("启动 DSH", T("以下 patch 未找到：") + ", ".join(missing), "warn")
            else:
                ok = messagebox.askyesno(APP_TITLE, T("以下 patch 未找到，仍要继续吗？\n\n") + "\n".join(missing)
                                         + T("\n\n原样传给 dsh 可能导致启动失败。"))
                if not ok:
                    return
        show_console = (False if silent else
                        (self.show_console_var.get() if hasattr(self, "show_console_var") else False))
        # 每次启动写一条分隔标记，便于在「日志核对」页区分多次运行。
        try:
            with open(LOG_RUN, "a", encoding="utf-8") as fh:
                mode_mark = T("PowerShell窗口") if show_console else T("后台运行")
                fh.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} [{mode_mark}] "
                         f"{profile}  端口 {port or '3080'} =====\n")
        except Exception:  # noqa: BLE001
            pass
        # 两种模式都把 dsh 输出同步写入 LOG_RUN，「日志核对」页始终有内容；
        # 区别仅在窗口是否可见。dsh 是 .CMD，用 & 调用；参数逐个单引号包裹。
        # 关键：不能用 Tee-Object——PowerShell 5.1 的它默认写 UTF-16LE（FF FE BOM），
        # 与 Python 分隔标记的 UTF-8 混在一个文件里，读出来全是乱码。改用
        # StreamWriter 显式写 UTF-8（无 BOM），同时 Write-Output 回显到窗口。
        # 以 FileShare.ReadWrite 打开日志：dsh 常驻期间启动器仍能追加写入，避免文件被独占锁死。
        inner = ("Set-Location " + ps_quote(LAUNCH_CWD) + "; "
                 "$host.UI.RawUI.WindowTitle = " + ps_quote("DSH Web - " + profile) + "; "
                 "$fs = [System.IO.File]::Open(" + ps_quote(LOG_RUN)
                 + ", [System.IO.FileMode]::Append, [System.IO.FileAccess]::Write, "
                 + "[System.IO.FileShare]::ReadWrite); "
                 "$sw = New-Object System.IO.StreamWriter($fs, (New-Object System.Text.UTF8Encoding $false)); "
                 "$sw.AutoFlush = $true; "
                 "& " + ps_quote(cmd[0]) + " " + " ".join(ps_quote(a) for a in cmd[1:])
                 + " 2>&1 | ForEach-Object { $sw.WriteLine($_); Write-Output $_ }; "
                 + "$sw.Dispose()")
        try:
            trace_cmd("启动 DSH", " ".join(cmd) + (f"  [{'可见窗口' if show_console else '后台运行'}]"),
                      "info")
            if sys.platform == "win32":
                if show_console:
                    # 可见窗口：-NoExit 让窗口在 dsh 退出后仍保持打开，便于看日志/手动关闭。
                    det = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP
                    if hasattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB"):
                        det |= subprocess.CREATE_BREAKAWAY_FROM_JOB
                    try:
                        subprocess.Popen(["powershell", "-NoProfile", "-NoExit", "-Command", inner],
                                         cwd=LAUNCH_CWD, creationflags=det)
                    except OSError:
                        subprocess.Popen(["powershell", "-NoProfile", "-NoExit", "-Command", inner],
                                         cwd=LAUNCH_CWD, creationflags=subprocess.CREATE_NEW_CONSOLE)
                else:
                    # 隐藏窗口：同样用 PowerShell+StreamWriter 捕获日志，但窗口完全不显示（不闪窗）。
                    # 同时给 STARTUPINFO 设置 SW_HIDE，防止孙进程 cmd/node 分配新控制台窗口。
                    det = NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                    if hasattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB"):
                        det |= subprocess.CREATE_BREAKAWAY_FROM_JOB
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = 0  # SW_HIDE
                    try:
                        subprocess.Popen(["powershell", "-NoProfile", "-Command", inner],
                                         cwd=LAUNCH_CWD, creationflags=det, startupinfo=si)
                    except OSError:
                        subprocess.Popen(["powershell", "-NoProfile", "-Command", inner],
                                         cwd=LAUNCH_CWD, creationflags=NO_WINDOW, startupinfo=si)
            else:
                # 非 Windows：直接启动（无控制台窗口概念）。
                subprocess.Popen(cmd, cwd=LAUNCH_CWD)
            log = os.path.join(HERE, "launch_history.log")
            with open(log, "a", encoding="utf-8") as fh:
                mode = T("PowerShell窗口") if show_console else T("后台运行")
                fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  [{mode}]  {subprocess.list2cmdline(cmd)}\n")
            port_hint = f"{T('，端口 ')}{port}" if port else T("（默认 3080）")
            msg = (T("已在新 PowerShell 窗口启动 DSH Web") if show_console
                   else T("已在后台启动 DSH Web")) + port_hint + T("。")
            trace_cmd("启动 DSH Web", msg, "ok")
            self.after(80, lambda: self._select_tab(self.tab_run))
        except Exception as exc:  # noqa: BLE001
            detail = f"{T('启动失败：\n')}{exc}"
            trace_cmd("启动 DSH Web", detail, "err")
            if not silent:
                messagebox.showerror(APP_TITLE, detail, parent=self)


def run_preset_headless(name: str, port: str = "", no_open: bool = True) -> None:
    """开机启动/服务用的无 GUI 启动：按名字找预设，直接拉起 dsh 并等待。"""
    preset = next((p for p in load_presets() if p.name == name), None)
    if preset is None:
        preset = load_presets()[0] if load_presets() else Preset("web")
    profile = preset.profile
    # 与 GUI 启动一致：开机启动/服务拉起独立 profile 时也自愈 node_modules
    ensure_profile_plugin_access(profile)
    eff_port = port or preset.port
    if eff_port.lower() == "auto":
        eff_port = str(pick_free_port())
    cmd = build_command(profile, preset.patches, eff_port, no_open or preset.no_open)
    dsh_exe, _ = find_dsh()
    if dsh_exe:
        cmd[0] = dsh_exe
    try:
        si = None
        flags = NO_WINDOW
        if sys.platform == "win32":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
        subprocess.run(cmd, cwd=LAUNCH_CWD, creationflags=flags, startupinfo=si)
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    # 让 Windows 任务栏显示太阳图标：进程 AppUserModelID 需与桌面快捷方式一致
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "DSH.WebLauncher.Sun.2026"
            )
        except Exception:
            pass
    argv = sys.argv[1:]
    if "--tray-autostart" in argv:
        cfg_path = ""
        if "--autostart-config" in argv:
            i = argv.index("--autostart-config")
            cfg_path = argv[i + 1] if i + 1 < len(argv) else ""
        cfg = {}
        try:
            with open(cfg_path, "r", encoding="utf-8-sig") as fh:
                cfg = json.load(fh)
        except Exception:  # noqa: BLE001
            pass
        app = LauncherApp(tray_only=True)
        if app.tray.available:
            app.tray.ensure()
        app.start_tray_autostart(cfg)
        app.mainloop()
        return
    if "--autostart-config" in argv:
        idx = argv.index("--autostart-config")
        cfg_path = argv[idx + 1] if idx + 1 < len(argv) else ""
        cfg = {}
        try:
            with open(cfg_path, "r", encoding="utf-8-sig") as fh:
                cfg = json.load(fh)
        except Exception:  # noqa: BLE001
            pass
        run_preset_headless(cfg.get("preset", ""), cfg.get("port", ""),
                            cfg.get("no_open", True))
        return
    if "--run-preset" in argv:
        idx = argv.index("--run-preset")
        name = argv[idx + 1] if idx + 1 < len(argv) else ""
        port = ""
        no_open = True
        if "--port" in argv:
            pi = argv.index("--port")
            if pi + 1 < len(argv):
                port = argv[pi + 1]
        if "--no-open" in argv:
            no_open = True
        run_preset_headless(name, port, no_open)
        return
    LauncherApp().mainloop()


if __name__ == "__main__":
    main()
