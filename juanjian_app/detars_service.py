# -*- coding: utf-8 -*-
"""DeTars-PII 模型辅助候选（Qt-free）：状态读取 + 独立子进程生成。

- 模型只装在 ``pii-env`` / 主环境 DirectML 组合里；GUI 进程不直接 import 模型，
  通过 ``detars_bridge.start`` 同类方式拉起 ``detars_cli.py`` 子进程（隐藏控制台）；
- 子进程每行输出 JSON（``{"t":"p"|"log"|"ok"|"err"}``）或普通日志，读线程转成
  事件放进调用方给的 ``queue.Queue``，主线程按事件更新界面（不跨线程碰控件）。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from typing import Any, Dict, List, Optional, Tuple

import paths
import secure_store

CLI_NAME = "detars_cli.py"


def bridge_module() -> Any:
    """延迟导入 detars_bridge；失败返回 None。"""
    try:
        import detars_bridge  # type: ignore
        return detars_bridge
    except ImportError:  # 兜底：失败时走默认分支（返回/继续）
        return None


def env_status(bridge_obj: Any = None) -> Tuple[bool, str]:
    b = bridge_obj or bridge_module()
    if b is None:
        return False, "模型桥接模块未加载（detars_bridge.py 缺失）"
    try:
        ok, why = b.env_status()
        return bool(ok), str(why or "")
    except Exception as exc:  # 兜底：失败时走默认分支（返回/继续）
        return False, "模型环境检查失败：%r" % (exc,)


def candidate_info(md_path: str, bridge_obj: Any = None) -> Dict[str, Any]:
    """某份 md 的模型候选状态（不抛异常；缺文件/缺模块都返回可读状态）。"""
    b = bridge_obj or bridge_module()
    out: Dict[str, Any] = {
        "has_bridge": b is not None, "env_ok": False, "env_msg": "",
        "has_candidates": False, "auto_n": 0, "review_n": 0,
        "pct": 0, "progress_pct": 0, "candidate_path": "",
    }
    if b is None:
        out["env_msg"] = "模型桥接模块未加载（detars_bridge.py 缺失）"
        return out
    ok, why = env_status(b)
    out["env_ok"], out["env_msg"] = ok, why
    if not md_path:
        return out
    try:
        out["candidate_path"] = str(b.candidate_path(md_path))
    except Exception:  # 兜底：异常降级，继续后续流程
        out["candidate_path"] = ""
    try:
        cand = b.load_for(md_path)
    except Exception:  # 兜底：异常降级，继续后续流程
        cand = None
    if cand:
        try:
            auto = list(b.auto_only(cand))
        except Exception:  # 兜底：异常降级，继续后续流程
            auto = []
        review = list(cand.get("review") or []) if isinstance(cand, dict) else []
        out["has_candidates"] = True
        out["auto_n"] = len(auto)
        out["review_n"] = len(review)
        out["pct"] = 100
        out["progress_pct"] = 100
    else:
        try:
            part = out["candidate_path"] + ".progress"
            if part and os.path.isfile(part):
                raw = (secure_store.read_text(part, "") or "").strip()
                pct = 0
                if raw.startswith("{"):
                    # 新版断点是 JSON（md 哈希/段数/已完成段数/part 行数）
                    obj = json.loads(raw)
                    if isinstance(obj, dict):
                        pct = int(obj.get("done") or 0)
                elif raw:
                    pct = int(raw)          # 旧版纯数字断点（只读兼容）
                out["progress_pct"] = pct
        except (OSError, ValueError, TypeError):  # 兜底：异常降级，继续后续流程
            out["progress_pct"] = 0
    return out


def model_candidates(md_path: str, bridge_obj: Any = None) -> List[Dict[str, Any]]:
    """取自动档人名/地址候选；没候选/失败返回空列表。"""
    if not md_path:
        return []
    b = bridge_obj or bridge_module()
    if b is None:
        return []
    try:
        cand = b.load_for(md_path)
        return list(b.auto_only(cand)) if cand else []
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return []


def build_generate_command(md_path: str, bridge_obj: Any = None) -> Tuple[List[str], str]:
    """组装生成命令；环境/目标不满足时返回 ([], 原因)。"""
    b = bridge_obj or bridge_module()
    if b is None:
        return [], "模型桥接模块未加载（detars_bridge.py 缺失）"
    ok, why = env_status(b)
    if not ok:
        return [], why or "模型运行环境未就绪"
    try:
        py = b.runtime_python()
    except Exception:  # 兜底：异常降级，继续后续流程
        py = None
    if not py:
        return [], "没找到模型运行环境（%s）" % getattr(b, "PII_ENV", "pii-env")
    if not md_path or not os.path.isfile(md_path):
        return [], "先在列表里选中一个 md 文件，再生成模型候选"
    try:
        out = b.candidate_path(md_path)
    except Exception as exc:  # 兜底：失败时走默认分支（返回/继续）
        return [], "无法确定候选文件路径：%r" % (exc,)
    cli = os.path.join(paths.root_dir(), CLI_NAME)
    if not os.path.isfile(cli):
        return [], "缺少模型订阅脚本：%s" % cli
    cmd = [py, "-u", cli, md_path, "--out", out]
    if os.path.isfile(out + ".progress"):
        cmd.append("--resume")
    return cmd, ""


def parse_event_line(line: str) -> Tuple[str, Any]:
    """子进程一行输出 → (kind, payload)；kind ∈ log/progress/ok/err。"""
    raw = (line or "").strip()
    if not raw:
        return "log", ""
    if not raw.startswith("{"):
        return "log", raw
    try:
        obj = json.loads(raw)
    except ValueError:  # 兜底：失败时走默认分支（返回/继续）
        return "log", raw
    # raw 以 "{" 开头且 json.loads 成功 ⇒ 必为 JSON 对象（dict），不需要再判类型
    t = obj.get("t")
    if t == "p":
        return "progress", obj
    if t == "ok":
        return "ok", obj
    if t == "err":
        return "err", str(obj.get("msg") or "模型生成失败")
    if t == "log":
        return "log", str(obj.get("msg") or "")
    return "log", raw


def start_generation(md_path: str, out_q: Any, *,
                     bridge_obj: Any = None,
                     popen: Any = None,
                     cwd: Optional[str] = None) -> Tuple[Any, str]:
    """拉起模型生成子进程；读线程把事件放进 out_q。

    事件：("model_progress", obj) / ("model_line", str) / ("model_ok", obj)
          / ("model_err", str) / ("model_exit", int)
    返回 (proc, 错误信息)；失败时 proc 为 None。
    """
    cmd, err = build_generate_command(md_path, bridge_obj)
    if not cmd:
        return None, err
    runner = popen or subprocess.Popen
    kw: Dict[str, Any] = {
        "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
        "universal_newlines": True, "encoding": "utf-8", "errors": "replace",
        "bufsize": 1, "cwd": cwd or paths.root_dir(),
    }
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        proc = runner(cmd, **kw)
    except Exception as exc:  # 兜底：失败时走默认分支（返回/继续）
        return None, "启动模型进程失败：%r" % (exc,)

    def reader() -> None:
        try:
            stream = getattr(proc, "stdout", None)
            if stream is not None:
                for line in stream:
                    kind, payload = parse_event_line(line)
                    if kind == "log":
                        if payload:
                            out_q.put(("model_line", payload))
                    elif kind == "progress":
                        out_q.put(("model_progress", payload))
                    elif kind == "ok":
                        out_q.put(("model_ok", payload))
                    elif kind == "err":
                        out_q.put(("model_err", payload))
        except Exception as exc:  # 兜底：异常降级，继续后续流程
            out_q.put(("model_line", "读取进程输出失败：%r" % (exc,)))
        finally:
            try:
                rc = proc.wait()
            except Exception:  # 兜底：异常降级，继续后续流程
                rc = -1
            out_q.put(("model_exit", rc))

    threading.Thread(target=reader, daemon=True).start()
    return proc, ""


def stop_process(proc: Any) -> bool:
    if proc is None:
        return False
    try:
        if proc.poll() is not None:
            return False
        proc.terminate()
        return True
    except Exception:  # 兜底：关闭/清理失败不阻断主流程
        return False
