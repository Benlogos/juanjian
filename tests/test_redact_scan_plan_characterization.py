# -*- coding: utf-8 -*-
"""scan_plan 特征测试（P2 拆函数前锁行为）：合成 PDF + 注入行数据 / 假瓦片 OCR，
把 12 个场景的 (pages, meta, spans, 调用轨迹) 序列化成快照逐字锁定。

拆函数只允许「行为逐字等价」；若有意改行为，须同步更新本快照并在报告里说明。
快照由未改动的原实现生成（见 docs/2026-12-31-p2-scan-plan-split.md）。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image

from ocr_layout import LayoutBlock, LayoutDocument, PageLayout


def _opts(*terms):
    return {"mode": "manual", "manual": [{"term": t, "action": "mask"} for t in terms]}


def _pdf(tmp, name, n_pages=1):
    path = os.path.join(tmp, name)
    imgs = [Image.new("RGB", (200, 100), "white") for _ in range(n_pages)]
    imgs[0].save(path, "PDF", save_all=True, append_images=imgs[1:], resolution=72.0)
    return path


def _text(index, text, bbox=(0.1, 0.2, 0.9, 0.3)):
    return LayoutBlock(index=index, kind="text", bbox=bbox, text=text)


def _table(index, html, bbox=(0.1, 0.4, 0.9, 0.6)):
    return LayoutBlock(index=index, kind="table", bbox=bbox, text=html)


def _doc(pages, is_full=True):
    layout = {pno: PageLayout(pno, 200, 100, blocks) for pno, blocks in pages.items()}
    return LayoutDocument(layout, is_full_document=is_full)


def _round(obj):
    if isinstance(obj, float):
        return round(obj, 3)
    if isinstance(obj, dict):
        return {k: _round(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round(v) for v in obj]
    return obj


def _scan(S, pdf, layout, opts, **kwargs):
    res, pages, lines, meta = S.scan_plan(pdf, opts, layout=layout, **kwargs)
    return {
        "pages": _round(pages),
        "meta": _round(meta),
        "spans": _round([list(sp) for sp in res.spans]),
        "lines": _round([[ln.page, list(ln.bbox), ln.text] for ln in lines]),
    }


class _FakeCrop:
    def __init__(self, hi):
        self.hi = hi
        self.size = 1


def _fake_cache_cls(log):
    class _FakeCache:
        def __init__(self, src, scale=2.0, hi_factor=2.0):
            self.src = src
            self.scale = scale
            self.hi_factor = hi_factor

        def crop(self, page, bbox, hi_factor=None):
            hi = hi_factor if hi_factor is not None else self.hi_factor
            log.append(["crop", page, _round(list(bbox)), hi])
            return _FakeCrop(hi)

        def close(self):
            log.append(["close"])

    return _FakeCache


TABLE_LS = "<table><tr><td>姓名</td><td>金额</td></tr><tr><td>李四</td><td>100元</td></tr></table>"


def run_scenarios(S):
    """对给定模块 S（原实现或拆分后）跑全部场景，返回可 JSON 化的结果字典。"""
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        # 1) 文本块：行级命中落框 + 备注
        pdf = _pdf(tmp, "s1.pdf")
        layout = _doc({1: [_text(0, "原告张三，男，1980年生")]})
        out["s1_text_line_hit"] = _scan(
            S, pdf, layout, _opts("张三"),
            lines=[S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男，"),
                   S.ScanLine(1, (0.1, 0.25, 0.6, 0.29), "1980年生")],
            page_px={1: (400, 200)}, tile_retry=False)

        # 2) 表格块：首次未对上 → 注入 tile_ocr 重识别后命中
        pdf = _pdf(tmp, "s2.pdf")
        layout = _doc({1: [_table(0, TABLE_LS)]})
        calls = []

        def tile_ok(page, bbox):
            calls.append([page, _round(list(bbox))])
            return [S.ScanLine(1, (0.3, 0.45, 0.5, 0.50), "李四")]

        res2 = _scan(S, pdf, layout, _opts("李四"), lines=[], page_px={1: (400, 200)},
                     tile_ocr=tile_ok, tile_retry=True)
        res2["tile_calls"] = calls
        out["s2_table_tile_ocr_retry"] = res2

        # 3) tile_ocr 重识别仍对不上 → 整块兜底 + 备注 + fallback_blocks
        pdf = _pdf(tmp, "s3.pdf")
        layout = _doc({1: [_table(0, TABLE_LS)]})
        out["s3_tile_ocr_unmatched_fallback"] = _scan(
            S, pdf, layout, _opts("李四"), lines=[], page_px={1: (400, 200)},
            tile_ocr=lambda page, bbox: [], tile_retry=True)

        # 4) tile_retry=False：不重识别，直接整块兜底
        pdf = _pdf(tmp, "s4.pdf")
        layout = _doc({1: [_table(0, TABLE_LS)]})
        out["s4_tile_retry_disabled"] = _scan(
            S, pdf, layout, _opts("李四"), lines=[], page_px={1: (400, 200)},
            tile_ocr=lambda page, bbox: [], tile_retry=False)

        # 5) 瓦片 OCR 方向投票 + 二次读法（2.0 倍读不出 → 2.6 倍读出）
        pdf = _pdf(tmp, "s5.pdf")
        layout = _doc({1: [
            _text(0, "原告张三，男，1980年生", (0.1, 0.2, 0.9, 0.3)),
            _table(1, TABLE_LS, (0.1, 0.4, 0.9, 0.6)),
        ]})
        log5 = []

        def tiles5(engine, crop, rot, bbox, page, tile_px=960):
            log5.append(["ocr", round(bbox[1], 2), rot, crop.hi])
            if bbox[1] < 0.3:
                if rot == "CW":
                    return [S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男，")]
                return []
            if crop.hi >= 2.6:
                return [S.ScanLine(1, (0.3, 0.45, 0.5, 0.50), "李四")]
            return []

        with patch.object(S, "_get_engine", return_value=object()), \
                patch.object(S, "_PageCropCache", _fake_cache_cls(log5)), \
                patch.object(S, "_lines_from_rotated_tiles", side_effect=tiles5):
            res5 = _scan(S, pdf, layout, _opts("张三", "李四"), lines=[],
                         page_px={1: (400, 200)}, tile_retry=True)
        res5["log"] = log5
        out["s5_rotated_votes_and_second_read"] = res5

        # 6) 二次读法也救不回 → second_read_tried=1 / helped=0 + 整块兜底
        pdf = _pdf(tmp, "s6.pdf")
        layout = _doc({1: [_table(0, TABLE_LS)]})
        log6 = []

        def tiles6(engine, crop, rot, bbox, page, tile_px=960):
            log6.append(["ocr", rot, crop.hi])
            if crop.hi >= 2.6:
                return [S.ScanLine(1, (0.1, 0.45, 0.4, 0.50), "完全无关内容")]
            return []

        with patch.object(S, "_get_engine", return_value=object()), \
                patch.object(S, "_PageCropCache", _fake_cache_cls(log6)), \
                patch.object(S, "_lines_from_rotated_tiles", side_effect=tiles6):
            res6 = _scan(S, pdf, layout, _opts("李四"), lines=[],
                         page_px={1: (400, 200)}, tile_retry=True)
        res6["log"] = log6
        out["s6_second_read_not_helped"] = res6

        # 7) 多页覆盖缺口：第 2 页缺解析（missing_layout）、第 3 页无可用块（no_usable_blocks）
        pdf = _pdf(tmp, "s7.pdf", n_pages=3)
        layout = _doc({
            1: [_text(0, "原告张三，男")],
            3: [LayoutBlock(index=0, kind="text", bbox=None, text="   ")],
        })
        out["s7_coverage_gaps_multipage"] = _scan(
            S, pdf, layout, _opts("张三"),
            lines=[S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男")],
            page_px={1: (400, 200), 2: (400, 200), 3: (400, 200)}, tile_retry=False)

        # 8) 抽页解析（is_full_document=False）：全部页整页涂黑 + partial_layout
        pdf = _pdf(tmp, "s8.pdf", n_pages=2)
        layout = _doc({1: [_text(0, "原告张三，男")], 2: [_text(0, "被告李四，女")]},
                      is_full=False)
        out["s8_partial_layout_blackout"] = _scan(
            S, pdf, layout, _opts("张三", "李四"),
            lines=[S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男"),
                   S.ScanLine(2, (0.1, 0.20, 0.6, 0.24), "被告李四，女")],
            page_px={1: (400, 200), 2: (400, 200)}, tile_retry=False)

        # 9) 页尺寸未知（0×0）+ 无可用块：gap 记 blackout=False，不落任何框
        pdf = _pdf(tmp, "s9.pdf")
        layout = _doc({1: []})
        out["s9_zero_page_size_gap"] = _scan(
            S, pdf, layout, _opts("张三"), lines=[], page_px={1: (0, 0)}, tile_retry=False)

        # 10) 注入命中：页不在解析里 / 块序号缺失 / 块 bbox 为 None → 整页涂黑 + 告警
        pdf = _pdf(tmp, "s10.pdf", n_pages=2)
        layout = _doc({1: [LayoutBlock(index=0, kind="text", bbox=None, text="被告李四")]})

        class _Res:
            spans = []

        hits = {
            (1, 0): [(0, 2, "C9", "姓名", "李四")],
            (1, 5): [(0, 2, "C8", "姓名", "张三")],
            (2, 0): [(0, 2, "C7", "姓名", "王五")],
        }
        with patch.object(S, "_detect", return_value=(_Res(), hits)):
            out["s10_unknown_page_and_block_blackout"] = _scan(
                S, pdf, layout, _opts("张三"), lines=[],
                page_px={1: (400, 200), 2: (400, 200)}, tile_retry=False)

        # 11) 同页同 (code, raw) 重复命中：notes 去重，rects 各自落框
        pdf = _pdf(tmp, "s11.pdf")
        layout = _doc({1: [
            _text(0, "原告张三，男", (0.1, 0.2, 0.9, 0.3)),
            _text(1, "被告张三，女", (0.1, 0.5, 0.9, 0.6)),
        ]})
        out["s11_duplicate_notes_dedup"] = _scan(
            S, pdf, layout, _opts("张三"),
            lines=[S.ScanLine(1, (0.1, 0.20, 0.6, 0.24), "原告张三，男"),
                   S.ScanLine(1, (0.1, 0.50, 0.6, 0.54), "被告张三，女")],
            page_px={1: (400, 200)}, tile_retry=False)

        # 12) 行框被裁空 → 计入 clipped_rects 并交回残差；tile_ocr 仍救不回 → 整块兜底（残差不重复计）
        pdf = _pdf(tmp, "s12.pdf")
        layout = _doc({1: [_text(0, "原告张三，男", (0.9, 0.2, 1.5, 0.3))]})
        out["s12_clipped_rect_merge_and_fallback"] = _scan(
            S, pdf, layout, _opts("张三"),
            lines=[S.ScanLine(1, (1.2, 0.20, 1.3, 0.30), "原告张三，男")],
            page_px={1: (400, 200)}, tile_ocr=lambda page, bbox: [], tile_retry=True)
    return out


_SNAPSHOT_JSON = r"""{
 "s10_unknown_page_and_block_blackout": {
  "lines": [],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [
    {
     "blackout": true,
     "page": 1,
     "reason": "no_usable_blocks"
    },
    {
     "blackout": true,
     "page": 2,
     "reason": "missing_layout"
    }
   ],
   "fallback_blocks": [
    {
     "block": 0,
     "count": 1,
     "kind": "text",
     "page": 1
    },
    {
     "block": 5,
     "count": 1,
     "kind": "unknown",
     "page": 1
    },
    {
     "block": 0,
     "count": 1,
     "kind": "unknown",
     "page": 2
    }
   ],
   "hit_blocks": 0,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "C9",
      "label": "姓名",
      "raw": "李四"
     },
     {
      "code": "C8",
      "label": "姓名",
      "raw": "张三"
     }
    ],
    "rects": [
     [
      0.0,
      0.0,
      400.0,
      200.0
     ]
    ]
   },
   {
    "index": 1,
    "notes": [
     {
      "code": "C7",
      "label": "姓名",
      "raw": "王五"
     }
    ],
    "rects": [
     [
      0.0,
      0.0,
      400.0,
      200.0
     ]
    ]
   }
  ],
  "spans": []
 },
 "s11_duplicate_notes_dedup": {
  "lines": [
   [
    1,
    [
     0.1,
     0.2,
     0.6,
     0.24
    ],
    "原告张三，男"
   ],
   [
    1,
    [
     0.1,
     0.5,
     0.6,
     0.54
    ],
    "被告张三，女"
   ]
  ],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [],
   "fallback_blocks": [],
   "hit_blocks": 2,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "张三"
     }
    ],
    "rects": [
     [
      104.667,
      39.0,
      175.333,
      49.0
     ],
     [
      104.667,
      99.0,
      175.333,
      109.0
     ]
    ]
   }
  ],
  "spans": [
   [
    2,
    4,
    "词条甲",
    "自定义词条",
    "张三"
   ],
   [
    9,
    11,
    "词条甲",
    "自定义词条",
    "张三"
   ]
  ]
 },
 "s12_clipped_rect_merge_and_fallback": {
  "lines": [
   [
    1,
    [
     1.2,
     0.2,
     1.3,
     0.3
    ],
    "原告张三，男"
   ]
  ],
  "meta": {
   "clipped_rects": 1,
   "coverage_gaps": [],
   "fallback_blocks": [
    {
     "block": 0,
     "count": 1,
     "kind": "text",
     "page": 1
    }
   ],
   "hit_blocks": 1,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "张三"
     }
    ],
    "rects": [
     [
      358.0,
      38.0,
      400.0,
      62.0
     ]
    ]
   }
  ],
  "spans": [
   [
    2,
    4,
    "词条甲",
    "自定义词条",
    "张三"
   ]
  ]
 },
 "s1_text_line_hit": {
  "lines": [
   [
    1,
    [
     0.1,
     0.2,
     0.6,
     0.24
    ],
    "原告张三，男，"
   ],
   [
    1,
    [
     0.1,
     0.25,
     0.6,
     0.29
    ],
    "1980年生"
   ]
  ],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [],
   "fallback_blocks": [],
   "hit_blocks": 1,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "张三"
     }
    ],
    "rects": [
     [
      95.143,
      39.0,
      156.286,
      49.0
     ]
    ]
   }
  ],
  "spans": [
   [
    2,
    4,
    "词条甲",
    "自定义词条",
    "张三"
   ]
  ]
 },
 "s2_table_tile_ocr_retry": {
  "lines": [],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [],
   "fallback_blocks": [],
   "hit_blocks": 1,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "李四"
     }
    ],
    "rects": [
     [
      118.0,
      89.0,
      202.0,
      101.0
     ]
    ]
   }
  ],
  "spans": [
   [
    46,
    48,
    "词条甲",
    "自定义词条",
    "李四"
   ]
  ],
  "tile_calls": [
   [
    1,
    [
     0.1,
     0.4,
     0.9,
     0.6
    ]
   ]
  ]
 },
 "s3_tile_ocr_unmatched_fallback": {
  "lines": [],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [],
   "fallback_blocks": [
    {
     "block": 0,
     "count": 1,
     "kind": "table",
     "page": 1
    }
   ],
   "hit_blocks": 1,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "李四"
     }
    ],
    "rects": [
     [
      38.0,
      78.0,
      362.0,
      122.0
     ]
    ]
   }
  ],
  "spans": [
   [
    46,
    48,
    "词条甲",
    "自定义词条",
    "李四"
   ]
  ]
 },
 "s4_tile_retry_disabled": {
  "lines": [],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [],
   "fallback_blocks": [
    {
     "block": 0,
     "count": 1,
     "kind": "table",
     "page": 1
    }
   ],
   "hit_blocks": 1,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "李四"
     }
    ],
    "rects": [
     [
      38.0,
      78.0,
      362.0,
      122.0
     ]
    ]
   }
  ],
  "spans": [
   [
    46,
    48,
    "词条甲",
    "自定义词条",
    "李四"
   ]
  ]
 },
 "s5_rotated_votes_and_second_read": {
  "lines": [],
  "log": [
   [
    "crop",
    1,
    [
     0.1,
     0.2,
     0.9,
     0.3
    ],
    2.0
   ],
   [
    "ocr",
    0.2,
    "0",
    2.0
   ],
   [
    "ocr",
    0.2,
    "CW",
    2.0
   ],
   [
    "crop",
    1,
    [
     0.1,
     0.4,
     0.9,
     0.6
    ],
    2.0
   ],
   [
    "ocr",
    0.4,
    "CW",
    2.0
   ],
   [
    "ocr",
    0.4,
    "0",
    2.0
   ],
   [
    "ocr",
    0.4,
    "CCW",
    2.0
   ],
   [
    "crop",
    1,
    [
     0.1,
     0.4,
     0.9,
     0.6
    ],
    2.6
   ],
   [
    "ocr",
    0.4,
    "CW",
    2.6
   ],
   [
    "close"
   ]
  ],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [],
   "fallback_blocks": [],
   "hit_blocks": 2,
   "page_dirs": {
    "1": "CW"
   },
   "second_read_helped": 1,
   "second_read_tried": 1
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "张三"
     },
     {
      "code": "词条乙",
      "label": "自定义词条",
      "raw": "李四"
     }
    ],
    "rects": [
     [
      95.143,
      39.0,
      156.286,
      49.0
     ],
     [
      118.0,
      89.0,
      202.0,
      101.0
     ]
    ]
   }
  ],
  "spans": [
   [
    2,
    4,
    "词条甲",
    "自定义词条",
    "张三"
   ],
   [
    60,
    62,
    "词条乙",
    "自定义词条",
    "李四"
   ]
  ]
 },
 "s6_second_read_not_helped": {
  "lines": [],
  "log": [
   [
    "crop",
    1,
    [
     0.1,
     0.4,
     0.9,
     0.6
    ],
    2.0
   ],
   [
    "ocr",
    "0",
    2.0
   ],
   [
    "ocr",
    "CW",
    2.0
   ],
   [
    "ocr",
    "CCW",
    2.0
   ],
   [
    "crop",
    1,
    [
     0.1,
     0.4,
     0.9,
     0.6
    ],
    2.6
   ],
   [
    "ocr",
    "0",
    2.6
   ],
   [
    "close"
   ]
  ],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [],
   "fallback_blocks": [
    {
     "block": 0,
     "count": 1,
     "kind": "table",
     "page": 1
    }
   ],
   "hit_blocks": 1,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 1
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "李四"
     }
    ],
    "rects": [
     [
      38.0,
      78.0,
      362.0,
      122.0
     ]
    ]
   }
  ],
  "spans": [
   [
    46,
    48,
    "词条甲",
    "自定义词条",
    "李四"
   ]
  ]
 },
 "s7_coverage_gaps_multipage": {
  "lines": [
   [
    1,
    [
     0.1,
     0.2,
     0.6,
     0.24
    ],
    "原告张三，男"
   ]
  ],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [
    {
     "blackout": true,
     "page": 2,
     "reason": "missing_layout"
    },
    {
     "blackout": true,
     "page": 3,
     "reason": "no_usable_blocks"
    }
   ],
   "fallback_blocks": [],
   "hit_blocks": 1,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [
     {
      "code": "词条甲",
      "label": "自定义词条",
      "raw": "张三"
     }
    ],
    "rects": [
     [
      104.667,
      39.0,
      175.333,
      49.0
     ]
    ]
   },
   {
    "index": 1,
    "notes": [],
    "rects": [
     [
      0.0,
      0.0,
      400.0,
      200.0
     ]
    ]
   },
   {
    "index": 2,
    "notes": [],
    "rects": [
     [
      0.0,
      0.0,
      400.0,
      200.0
     ]
    ]
   }
  ],
  "spans": [
   [
    2,
    4,
    "词条甲",
    "自定义词条",
    "张三"
   ]
  ]
 },
 "s8_partial_layout_blackout": {
  "lines": [
   [
    1,
    [
     0.1,
     0.2,
     0.6,
     0.24
    ],
    "原告张三，男"
   ],
   [
    2,
    [
     0.1,
     0.2,
     0.6,
     0.24
    ],
    "被告李四，女"
   ]
  ],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [
    {
     "blackout": true,
     "page": 1,
     "reason": "partial_layout"
    },
    {
     "blackout": true,
     "page": 2,
     "reason": "partial_layout"
    }
   ],
   "fallback_blocks": [],
   "hit_blocks": 0,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [],
    "rects": [
     [
      0.0,
      0.0,
      400.0,
      200.0
     ]
    ]
   },
   {
    "index": 1,
    "notes": [],
    "rects": [
     [
      0.0,
      0.0,
      400.0,
      200.0
     ]
    ]
   }
  ],
  "spans": []
 },
 "s9_zero_page_size_gap": {
  "lines": [],
  "meta": {
   "clipped_rects": 0,
   "coverage_gaps": [
    {
     "blackout": false,
     "page": 1,
     "reason": "no_usable_blocks"
    }
   ],
   "fallback_blocks": [],
   "hit_blocks": 0,
   "page_dirs": {},
   "second_read_helped": 0,
   "second_read_tried": 0
  },
  "pages": [
   {
    "index": 0,
    "notes": [],
    "rects": []
   }
  ],
  "spans": []
 }
}"""


class ScanPlanCharacterizationTests(unittest.TestCase):
    def test_scan_plan_snapshot_locked(self):
        import redact_scan as S
        got = json.loads(json.dumps(_round(run_scenarios(S)), ensure_ascii=False))
        expected = json.loads(_SNAPSHOT_JSON)
        self.assertEqual(sorted(got), sorted(expected))
        for name in expected:
            self.assertEqual(got[name], expected[name], name)


if __name__ == "__main__":
    import redact_scan as _S
    print(json.dumps(_round(run_scenarios(_S)), ensure_ascii=False, indent=1, sort_keys=True))
