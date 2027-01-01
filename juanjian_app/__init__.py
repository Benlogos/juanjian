# -*- coding: utf-8 -*-
"""卷见应用服务层（Qt-free / 无 Tk）：业务状态机与纯逻辑。

UI 壳（旧 Tk 主窗 / 后续 PySide6 主窗）只负责把这里的控制器与事件映射到控件。
"""
from .config import (GUI_CONFIG_NAME, SETTINGS_NAME, THEME_NAMES,
                     build_workbench_payload, get_close_action,
                     gui_config_path, load_gui_config, normalize_close_action,
                     read_theme_setting, sanitize_workbench_state,
                     save_gui_config, set_close_action, theme_settings_path,
                     write_theme_setting)
from .desens_service import (build_desens_opts, format_stat_messages,
                             opts_fingerprint, preview_result_decision,
                             run_desens_worker, run_preview_worker,
                             stat_summary, update_file_status)
from .engine_service import EngineController
from .lifecycle import (busy_description, cleanup_for_close, close_action,
                        persist_close_action, request_exit_prompt)
from .parse_service import (ProgressTracker, format_progress, pending_paths,
                            run_parse_batch)
from .selfcheck_service import hidden_process_kwargs, run_selfcheck, selfcheck_command
from .tool_windows import (active_windows, format_elapsed, last_window,
                           log_tail, mark_finished, poll_windows,
                           record_launch, startup_failure_message)

__all__ = [
    "GUI_CONFIG_NAME", "SETTINGS_NAME", "THEME_NAMES",
    "build_workbench_payload", "get_close_action", "gui_config_path",
    "load_gui_config", "normalize_close_action", "read_theme_setting",
    "sanitize_workbench_state", "save_gui_config", "set_close_action",
    "theme_settings_path", "write_theme_setting",
    "build_desens_opts", "format_stat_messages", "opts_fingerprint",
    "preview_result_decision", "run_desens_worker", "run_preview_worker",
    "stat_summary", "update_file_status",
    "EngineController",
    "busy_description", "cleanup_for_close", "close_action",
    "persist_close_action", "request_exit_prompt",
    "ProgressTracker", "format_progress", "pending_paths", "run_parse_batch",
    "hidden_process_kwargs", "run_selfcheck", "selfcheck_command",
    "active_windows", "format_elapsed", "last_window", "log_tail",
    "mark_finished", "poll_windows", "record_launch", "startup_failure_message",
]
