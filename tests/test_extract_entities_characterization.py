# -*- coding: utf-8 -*-
"""extract_entities 特征测试（P2 拆函数的行为锁）。

拆 ``desensitize_core.extract_entities``（426 行）之前，用 18 条代表性用例把
「文本 → 实体快照（raw / kind / role / source / page / fixed / aliases + 顺序）」锁死：
覆盖 12 条抽取通道（冒号锚点 / 表格姓名字段 / md 表列 / HTML 表列 / 无冒号锚点 /
后置称谓 / 水印横幅 / 裁判机构 / 机关 / 普通单位 / 个体户 / 地址锚点）、
自定义词典（as / keep / hide）、并列传递、模型候选、合伙后缀别名、跨页页码。

拆完子函数后本文件必须**一字不改地继续通过**（行为等价）；
新增通道或改抽取行为请同步更新快照并在报告里说明。
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import desensitize_core as core

CASES = [('anchor_colon_person', '申请人：张某某，男，汉族，身份证号 110101199001011234。', {}),
 ('anchor_colon_org', '原告：广州例一科技有限公司，住所地广州市天河区体育西路1号。', {}),
 ('table_name_field', '姓名 赵某某 性别 女\n姓名 李某甲 性别 男', {}),
 ('table_md_cols',
  '| 序号 | 客户名称 | 证件类型 |\n| --- | --- | --- |\n| 1 | 钱某某 | 居民身份证 |\n| 2 | 许某某 | 居民身份证 |\n',
  {}),
 ('table_html_addr',
  '<table><tr><td>序号</td><td>通讯地址</td><td>证件类型</td></tr><tr><td>1</td><td>广东省广州市天河区体育西路1号</td><td>x</td></tr></table>',
  {}),
 ('anchor_nc', '被告人王某甲犯诈骗罪。王某甲供述，王某甲曾多次收款。', {}),
 ('suffix_lawyer', '张某律师代理本案。', {}),
 ('wm_banner', '李某14401202110999999', {}),
 ('court_org', '广州市天河区人民法院开庭。', {'mask_judicial': True}),
 ('gov_org', '广州市公安局天河区分局立案。', {'mask_gov': True}),
 ('civil_org', '广州例一科技有限公司', {}),
 ('biz_org', '福鼎市例辛茶叶店', {}),
 ('addr_anchor', '住址：广州市天河区体育西路1号。', {}),
 ('manual_dict',
  '茶山的维护者和王五都提到李四。',
  {'manual': [{'term': '茶山', 'action': 'as', 'repl': '某地'},
              {'term': '维护者', 'action': 'keep'},
              {'term': '王五', 'action': 'hide'}]}),
 ('coord_names', '被告人郑某某供述：上家是李某某、王某某。李某某、王某某负责运输，李某某、王某某各收一万元。', {}),
 ('model_candidates', '老板是何某某，住在某处。', {'model_candidates': [{'raw': '何某某', 'kind': 'person'}]}),
 ('partner_tail', '例癸律师事务所（普通合伙）', {}),
 ('pages', '<!-- page 1 of 2 -->\n申请人：陈某甲，男。\n<!-- page 2 of 2 -->\n申请人：林某乙，女。', {})]

EXPECTED = {'anchor_colon_person': [{'raw': '张某某',
                          'kind': 'person',
                          'role': '申请人',
                          'source': 'anchor',
                          'page': 1,
                          'fixed': '',
                          'aliases': []}],
 'anchor_colon_org': [{'raw': '广州例一科技有限公司',
                       'kind': 'org',
                       'role': '原告',
                       'source': 'anchor',
                       'page': 1,
                       'fixed': '',
                       'aliases': []},
                      {'raw': '广州市天河区体育西路1号',
                       'kind': 'addr',
                       'role': '地址',
                       'source': 'anchor',
                       'page': 1,
                       'fixed': '',
                       'aliases': []}],
 'table_name_field': [{'raw': '赵某某',
                       'kind': 'person',
                       'role': '姓名',
                       'source': 'table',
                       'page': 1,
                       'fixed': '',
                       'aliases': []},
                      {'raw': '李某甲',
                       'kind': 'person',
                       'role': '姓名',
                       'source': 'table',
                       'page': 1,
                       'fixed': '',
                       'aliases': []}],
 'table_md_cols': [{'raw': '钱某某',
                    'kind': 'person',
                    'role': '姓名',
                    'source': 'tablecol',
                    'page': 1,
                    'fixed': '',
                    'aliases': []},
                   {'raw': '许某某',
                    'kind': 'person',
                    'role': '姓名',
                    'source': 'tablecol',
                    'page': 1,
                    'fixed': '',
                    'aliases': []}],
 'table_html_addr': [{'raw': '广东省广州市天河区体育西路1号',
                      'kind': 'addr',
                      'role': '地址',
                      'source': 'tablecol',
                      'page': 1,
                      'fixed': '',
                      'aliases': []}],
 'anchor_nc': [{'raw': '王某甲',
                'kind': 'person',
                'role': '被告人',
                'source': 'anchor',
                'page': 1,
                'fixed': '',
                'aliases': []}],
 'suffix_lawyer': [{'raw': '张某',
                    'kind': 'person',
                    'role': '律师',
                    'source': 'suffix',
                    'page': 1,
                    'fixed': '',
                    'aliases': []}],
 'wm_banner': [{'raw': '李某',
                'kind': 'person',
                'role': '律师',
                'source': 'watermark',
                'page': 1,
                'fixed': '',
                'aliases': []}],
 'court_org': [{'raw': '广州市天河区人民法院',
                'kind': 'judicial',
                'role': '裁判机构',
                'source': 'orgscan',
                'page': 1,
                'fixed': '',
                'aliases': []}],
 'gov_org': [{'raw': '广州市公安局',
              'kind': 'gov',
              'role': '机关',
              'source': 'orgscan',
              'page': 1,
              'fixed': '',
              'aliases': []}],
 'civil_org': [{'raw': '广州例一科技有限公司',
                'kind': 'org',
                'role': '单位',
                'source': 'orgscan',
                'page': 1,
                'fixed': '',
                'aliases': []}],
 'biz_org': [{'raw': '福鼎市例辛茶叶店',
              'kind': 'org',
              'role': '单位',
              'source': 'bizscan',
              'page': 1,
              'fixed': '',
              'aliases': []}],
 'addr_anchor': [{'raw': '广州市天河区体育西路1号',
                  'kind': 'addr',
                  'role': '地址',
                  'source': 'anchor',
                  'page': 1,
                  'fixed': '',
                  'aliases': []}],
 'manual_dict': [{'raw': '茶山',
                  'kind': 'custom',
                  'role': '',
                  'source': 'dict',
                  'page': 1,
                  'fixed': '某地',
                  'aliases': []},
                 {'raw': '王五',
                  'kind': 'custom',
                  'role': '',
                  'source': 'dict',
                  'page': 1,
                  'fixed': '██',
                  'aliases': []}],
 'coord_names': [{'raw': '李某某',
                  'kind': 'person',
                  'role': '姓名',
                  'source': 'coord',
                  'page': 1,
                  'fixed': '',
                  'aliases': []},
                 {'raw': '王某某',
                  'kind': 'person',
                  'role': '姓名',
                  'source': 'coord',
                  'page': 1,
                  'fixed': '',
                  'aliases': []}],
 'model_candidates': [{'raw': '何某某',
                       'kind': 'person',
                       'role': '姓名',
                       'source': 'model',
                       'page': 1,
                       'fixed': '',
                       'aliases': []}],
 'partner_tail': [{'raw': '例癸律师事务所',
                   'kind': 'org',
                   'role': '单位',
                   'source': 'orgscan',
                   'page': 1,
                   'fixed': '',
                   'aliases': ['例癸律师事务所（普通合伙）']}],
 'pages': [{'raw': '陈某甲',
            'kind': 'person',
            'role': '申请人',
            'source': 'anchor',
            'page': 1,
            'fixed': '',
            'aliases': []},
           {'raw': '林某乙',
            'kind': 'person',
            'role': '申请人',
            'source': 'anchor',
            'page': 2,
            'fixed': '',
            'aliases': []}]}


def _snapshot(ents):
    return [{"raw": e.raw, "kind": e.kind, "role": e.role, "source": e.source,
             "page": e.page, "fixed": e.fixed, "aliases": sorted(e.aliases)}
            for e in ents]


class ExtractEntitiesCharacterizationTests(unittest.TestCase):
    def test_golden_snapshots(self):
        for name, text, kw in CASES:
            with self.subTest(case=name):
                got = _snapshot(core.extract_entities(text, **kw))
                self.assertEqual(got, EXPECTED[name], name)

    def test_every_case_has_snapshot_and_order_is_first_occurrence(self):
        self.assertEqual([{c[0] for c in CASES}], [set(EXPECTED)])
        # 顺序按首次出现（代号按出现顺序分配）：跨页两条按页码先后
        pages = EXPECTED["pages"]
        self.assertEqual([e["raw"] for e in pages], ["陈某甲", "林某乙"])
        self.assertEqual([e["page"] for e in pages], [1, 2])


if __name__ == "__main__":
    unittest.main()
