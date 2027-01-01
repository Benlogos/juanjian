# -*- coding: utf-8 -*-
"""引擎状态探测控制器（Qt-free / 无 Tk）。

MinerU 引擎的探测是异步的：快路径只扫进程/端口（约 30ms），detail 探测要调
`mineru status`（约 3-4 秒，拿显卡型号）。本控制器只负责：
  - 探测节流与标志位（避免线程堆积；detail 请求不丢，合并到下一轮）；
  - 状态合并（gpu 信息在快路径为空时沿用上次已知；停了就作废）；
  - 产出与界面无关的状态描述给展示层（旧 Tk 壳 / 后续 Qt 壳自行映射颜色文案）。

不导入 tkinter / PySide6。
"""
from __future__ import annotations

import threading
from typing import Any, Callable, Dict, Optional


class EngineController:
    def __init__(self, probe_fn: Callable[[bool], Dict[str, Any]],
                 state_q: Any) -> None:
        self._probe_fn = probe_fn
        self.state_q = state_q
        self.probing = False
        self.want_detail = False
        self.tick = 0
        self.running = False
        self.gpu_ready: Optional[bool] = None
        self.gpu_name = ""

    # ------------------------------------------------------------ 探测
    def refresh(self, busy: bool) -> bool:
        """每轮刷新调用：按节流规则决定是否发起探测。返回是否真的发起。"""
        self.tick += 1
        want_detail = (self.tick == 1) or (self.running and self.gpu_ready is None)
        if busy:
            return False
        return self.spawn_probe(want_detail)

    def spawn_probe(self, detail: bool = False) -> bool:
        """起一个后台探测线程；detail 请求在当前探测结束后补一次，不丢弃。"""
        if detail:
            self.want_detail = True
        if self.probing:
            return False
        d = self.want_detail
        self.want_detail = False
        self.probing = True
        threading.Thread(target=self._probe, args=(d,), daemon=True).start()
        return True

    def _probe(self, detail: bool = False) -> None:
        try:
            self.state_q.put(self._probe_fn(detail))
        except Exception as exc:  # 探测异常不能把界面线程带崩
            self.state_q.put({"error": repr(exc)})
        finally:
            self.probing = False

    # ------------------------------------------------------------ 状态合并
    def apply_state(self, st: Dict[str, Any], busy: bool = False) -> Optional[Dict[str, Any]]:
        """消费一条探测结果；busy 时忽略（保持操作期间的即时反馈）。

        返回给展示层的状态字典：
          {"error": bool, "running": bool, "gpu_ready": bool|None,
           "gpu_name": str, "mem_mb": int, "status_key": str,
           "gpu_text": str}
        或 None（busy 忽略 / 队列空由调用方处理）。
        """
        if busy:
            return None
        if "error" in st:
            return {"error": True}
        if st.get("gpu_ready") is not None:
            self.gpu_ready = st.get("gpu_ready")
            name = str(st.get("gpu_name") or "")
            if name:
                self.gpu_name = name
        self.running = bool(st.get("running"))
        if not self.running:
            self.gpu_ready = None
            self.gpu_name = ""
        if self.running:
            if self.gpu_ready:
                status_key = "running_gpu"
            elif self.gpu_ready is False:
                status_key = "running_loading"
            else:
                status_key = "running_checking"
            gpu_text = self.gpu_name or ("DirectML" if self.gpu_ready else "—")
        else:
            status_key = "stopped"
            gpu_text = "—"
        try:
            mem_mb = int(st.get("mem_mb") or 0)
        except (TypeError, ValueError):
            mem_mb = 0
        return {
            "error": False,
            "running": self.running,
            "gpu_ready": self.gpu_ready,
            "gpu_name": self.gpu_name,
            "mem_mb": mem_mb,
            "status_key": status_key,
            "gpu_text": gpu_text,
        }

    # ------------------------------------------------------------ 动作反馈
    def mark_stopped(self) -> None:
        self.running = False
        self.gpu_ready = None
        self.gpu_name = ""

    def note_gpu(self, name: str) -> None:
        if name:
            self.gpu_name = str(name)
            self.gpu_ready = True

    def subtitle_parts(self, short_gpu_fn: Callable[[str], str]) -> list:
        """副标题模型/加速信息片段（旧 Tk 壳按自身格式拼接）。"""
        parts = []
        if self.gpu_name:
            parts.append(short_gpu_fn(self.gpu_name))
        if self.gpu_ready:
            parts.append("DirectML 加速")
        return parts
