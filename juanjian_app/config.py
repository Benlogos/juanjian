# -*- coding: utf-8 -*-
"""本地配置与工作现场（Qt-free / 无 Tk）。

这里只做纯读写与数据校验：
  - ``home/gui.json``：窗口记忆、关闭行为（``close_action``）；
  - ``home/界面设置.json``：主题（light / dark）；
  - ``home/workbench_state.json``：工作现场（结构清洗由调用方注入文件存在性检查）。

不导入 ``tkinter`` / ``PySide6``，供旧 Tk 壳、后续 Qt 壳与无头测试共用。
"""
from __future__ import annotations

import io
import json
import os
from typing import Any, Callable, Dict, Iterable, List, Optional

import fsutil
import paths

GUI_CONFIG_NAME = "gui.json"
SETTINGS_NAME = "界面设置.json"
THEME_NAMES = ("light", "dark")
CLOSE_ACTIONS = ("tray", "exit")
WORKBENCH_VIEWS = ("home", "parse", "desens")


# ------------------------------------------------------------------ gui.json
def gui_config_path() -> str:
    """配置文件放在数据目录（MINERU_HOME / <root>/home），不污染代码目录。"""
    return os.path.join(paths.home_dir(), GUI_CONFIG_NAME)


def load_gui_config() -> Dict[str, Any]:
    """读配置。任何异常都当没有配置 —— 界面尺寸读不出来不该阻止程序启动。"""
    try:
        with io.open(gui_config_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):  # 兜底：失败时走默认分支（返回/继续）
        return {}


def save_gui_config(data: Dict[str, Any]) -> None:
    """写配置。失败就静默放弃 —— 记不住尺寸是小事，弹个报错框才是坏事。"""
    try:
        p = gui_config_path()
        with io.open(p, "w", encoding="utf-8") as fh:
            json.dump(dict(data), fh, ensure_ascii=False, indent=2)
    except (OSError, TypeError, ValueError):  # 兜底：保存/写入失败不阻断主流程
        pass


def normalize_close_action(value: Any) -> str:
    return "exit" if str(value or "").strip().lower() == "exit" else "tray"


def get_close_action(cfg: Optional[Dict[str, Any]]) -> str:
    """关闭主窗行为：'tray'（默认，隐藏到系统托盘）或 'exit'（直接退出）。"""
    try:
        value = str((cfg or {}).get("close_action") or "tray")
    except Exception:  # 兜底：关闭/清理失败不阻断主流程
        value = "tray"
    return normalize_close_action(value)


def set_close_action(cfg: Dict[str, Any], action: Any) -> str:
    """把规范化后的关闭行为写入 cfg 并返回。"""
    chosen = normalize_close_action(action)
    cfg["close_action"] = chosen
    return chosen


MODEL_PROMPTS = ("ask", "never")


def normalize_model_prompt(value: Any) -> str:
    """预览前模型辅助询问偏好：'ask'（默认，按文件问一次）或 'never'（以后不再提示）。"""
    return "never" if str(value or "").strip().lower() == "never" else "ask"


def get_model_prompt(cfg: Optional[Dict[str, Any]]) -> str:
    """读「预览前是否询问开启模型辅助」偏好。"""
    try:
        value = str((cfg or {}).get("model_prompt") or "ask")
    except Exception:  # 兜底：异常降级，继续后续流程
        value = "ask"
    return normalize_model_prompt(value)


def set_model_prompt(cfg: Dict[str, Any], value: Any) -> str:
    """把规范化后的模型辅助询问偏好写入 cfg 并返回。"""
    chosen = normalize_model_prompt(value)
    cfg["model_prompt"] = chosen
    return chosen


# ------------------------------------------------------------------ 界面设置.json
def theme_settings_path() -> str:
    return os.path.join(paths.home_dir(), SETTINGS_NAME)


def read_theme_setting(default: str = "light") -> str:
    """读主题选择：环境变量 JUANJIAN_THEME 优先，否则读设置文件。"""
    env = (os.environ.get("JUANJIAN_THEME") or "").strip().lower()
    if env in THEME_NAMES:
        return env
    try:
        path = theme_settings_path()
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            name = str((data or {}).get("theme") or "").strip().lower()
            if name in THEME_NAMES:
                return name
    except (OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    return default


def write_theme_setting(name: str) -> str:
    """保存主题选择到 界面设置.json；未知主题抛 ValueError。"""
    name = str(name or "").strip().lower()
    if name not in THEME_NAMES:
        raise ValueError("未知主题：%s" % name)
    path = theme_settings_path()
    data: Dict[str, Any] = {}
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as fh:
                old = json.load(fh)
            if isinstance(old, dict):
                data = old
    except (OSError, ValueError):  # 兜底：保存/写入失败不阻断主流程
        data = {}
    data["theme"] = name
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fsutil.atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2),
                             encoding="utf-8", newline="")
    return name


# ------------------------------------------------------------------ 工作现场
def build_workbench_payload(*, view: str, files: Iterable[Dict[str, Any]],
                            d_files: Iterable[Dict[str, Any]],
                            last_redact: Any = None, last_tool: Any = None,
                            saved_at: str = "") -> Dict[str, Any]:
    """把主界面当前队列压成 workbench_state.json 的可持久化载荷（最多 60 项）。"""
    return {
        "version": 1,
        "saved_at": saved_at,
        "view": view if view in WORKBENCH_VIEWS else "home",
        "files": [{"path": f.get("path", ""), "status": f.get("status", ""),
                   "out": f.get("out", "")}
                  for f in list(files or [])[:60] if f.get("path")],
        "d_files": [{"path": f.get("path", ""), "status": f.get("status", "")}
                    for f in list(d_files or [])[:60] if f.get("path")],
        "last_redact": last_redact,
        "last_tool": last_tool,
    }


def sanitize_workbench_state(data: Any,
                             isfile: Optional[Callable[[str], bool]] = None) -> Optional[Dict[str, Any]]:
    """清洗从磁盘读回的工作现场：丢掉不存在的文件、把半截状态退回待处理。

    返回 ``None`` 表示数据不可用（非 dict）；否则返回
    ``{"files", "d_files", "last_redact", "last_tool", "view"}``。
    """
    if not isinstance(data, dict):
        return None
    exists = isfile or os.path.isfile
    files: List[Dict[str, str]] = []
    for item in data.get("files") or []:
        if not isinstance(item, dict):
            continue
        p = str(item.get("path") or "")
        if not p or not exists(p):
            continue
        st = str(item.get("status") or "待解析")
        out = str(item.get("out") or "")
        if out and not exists(out):
            out = ""
        if not st.startswith("完成") or not out:
            st, out = "待解析", ""
        files.append({"path": p, "status": st, "out": out})
    d_files: List[Dict[str, str]] = []
    for item in data.get("d_files") or []:
        if not isinstance(item, dict):
            continue
        p = str(item.get("path") or "")
        if not p or not exists(p):
            continue
        st = str(item.get("status") or "待脱敏")
        if not st.startswith("完成"):
            st = "待脱敏"
        d_files.append({"path": p, "status": st})
    last_redact = data.get("last_redact")
    if not (isinstance(last_redact, dict) and last_redact.get("pdf")
            and exists(str(last_redact.get("pdf")))):
        last_redact = None
    last_tool = data.get("last_tool")
    if not (isinstance(last_tool, dict) and last_tool.get("label")):
        last_tool = None
    view = data.get("view")
    if view not in WORKBENCH_VIEWS:
        view = "home"
    return {"files": files, "d_files": d_files,
            "last_redact": last_redact, "last_tool": last_tool, "view": view}
