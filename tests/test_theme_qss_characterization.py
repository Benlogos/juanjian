# -*- coding: utf-8 -*-
"""theme.build_qss 特征测试（P2 拆函数前锁行为）。

`build_qss` 是 QSS 大模板：按 sections（/* ========== xxx ========== */）分段。
本测试锁：主题名归一化后的全文（len + sha256，UTF-8）+ 段落标题顺序 + 默认参数，
拆分前后必须逐字节一致；若有意改 QSS，须同步更新快照并在报告里说明。

缺 PySide6 时整文件跳过（CI 静态 job 不装 Qt，同 test_qt_ui）。
"""
import hashlib
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    import PySide6  # noqa: F401
    HAS_QT = True
except Exception:
    HAS_QT = False

import paths  # noqa: E402,F401  （与其它 Qt 测试一致，先确保仓库根在 sys.path）

_CASES = [
    ("default", ()),
    ("light", ("light",)),
    ("dark", ("dark",)),
    ("DARK", ("DARK",)),
    ("unknown", ("unknown",)),
    ("empty", ("",)),
]


def _snapshot(theme):
    out = {}
    for name, args in _CASES:
        qss = theme.build_qss(*args)
        data = qss.encode("utf-8")
        out[name] = {"len": len(qss), "bytes": len(data),
                     "sha256": hashlib.sha256(data).hexdigest()}
    qss_light = theme.build_qss("light")
    out["__headers__"] = [ln.strip() for ln in qss_light.splitlines()
                          if ln.startswith("/* ===")]
    return out


_SNAPSHOT_JSON = r"""{
 "DARK": {
  "bytes": 9296,
  "len": 9296,
  "sha256": "5a815c04b601a4aa35314a3d1af394b0c2db860cde5d9d004dc656f87c3c750c"
 },
 "__headers__": [
  "/* ========== base ========== */",
  "/* ========== buttons ========== */",
  "/* ========== inputs ========== */",
  "/* ========== cards / containers ========== */",
  "/* ========== chips / pills ========== */",
  "/* ========== progress ========== */",
  "/* ========== table ========== */",
  "/* ========== scrollbars ========== */",
  "/* ========== menus / tooltip / dialogs ========== */"
 ],
 "dark": {
  "bytes": 9296,
  "len": 9296,
  "sha256": "5a815c04b601a4aa35314a3d1af394b0c2db860cde5d9d004dc656f87c3c750c"
 },
 "default": {
  "bytes": 9296,
  "len": 9296,
  "sha256": "07d639ffa2aab5850f66f5c140142c687ecaba89a1782a82976a757fb0a5cb03"
 },
 "empty": {
  "bytes": 9296,
  "len": 9296,
  "sha256": "07d639ffa2aab5850f66f5c140142c687ecaba89a1782a82976a757fb0a5cb03"
 },
 "light": {
  "bytes": 9296,
  "len": 9296,
  "sha256": "07d639ffa2aab5850f66f5c140142c687ecaba89a1782a82976a757fb0a5cb03"
 },
 "unknown": {
  "bytes": 9296,
  "len": 9296,
  "sha256": "07d639ffa2aab5850f66f5c140142c687ecaba89a1782a82976a757fb0a5cb03"
 }
}"""


@unittest.skipUnless(HAS_QT, "未安装 PySide6（CI 静态任务不跑 Qt 测试）")
class ThemeQssCharacterizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ui_qt import app as qt_app
        cls.app = qt_app.create_application([sys.argv[0]], enable_exception_hook=False)

    def test_build_qss_snapshot_locked(self):
        from ui_qt import theme
        got = _snapshot(theme)
        self.assertEqual(got, json.loads(_SNAPSHOT_JSON))


if __name__ == "__main__":
    from ui_qt import app as qt_app
    from ui_qt import theme
    qt_app.create_application([sys.argv[0]], enable_exception_hook=False)
    print(json.dumps(_snapshot(theme), ensure_ascii=False, indent=1, sort_keys=True))
