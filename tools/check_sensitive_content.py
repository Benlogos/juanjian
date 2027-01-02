# -*- coding: utf-8 -*-
"""敏感真实实体 / PII 模式 防回归门禁（静态检查）。

背景：历史版本曾把真实案件的主体（当事人姓名、公司/律所、住址、案号、
证件/银行卡号、执业证号、邮箱）写进注释、测试夹具与文档。2026-12-31 已全仓
清洗并重建 git 历史；本脚本接入 CI，防止这些内容（或新的真实信息）回流。

设计
----
1. 历史实体黑名单只保存 SHA-256 前 16 位摘要（脚本里**不出现明文**，避免
   门禁本身成为泄漏源）。扫描时对每行里的连续中文/字母数字串按 (2, 3, 4, 5, 6, 7, 8)
   做 n-gram 摘要比对；纯数字串按证号/卡号长度做子串比对。
2. 通用 PII 模式：18 位身份证、11 位手机号、邮箱、案号、16~19 位银行卡/证号，
   以及**带标签的 15 位旧式工商注册号**（注册号/执照注号/登记号等 + 15 位数字）。
   仓库里既有的合成测试样例（假号、example.com 邮箱、示例案号、合成注册号）在
   白名单里；任何新的真号码 / 真案号都会被拦下。
3. 只扫描 git 跟踪的文本文件（未跟踪的本地语料如 eval/ 天然排除）。
4. HEAD 提交信息也按同一套规则扫描：GitHub 的 commit 页面 / 对比页会
   原样展示提交信息，同样可能泄密（历史上就曾把旧卡号碎片写进 message）。

用法（仓库根目录）::

    python tools/check_sensitive_content.py            # 扫描当前仓库
    python tools/check_sensitive_content.py --json     # 机器可读输出
    python tools/check_sensitive_content.py --root DIR # 指定目录（无 git 时直接走目录）
    python tools/check_sensitive_content.py --history  # 额外扫描全部 git 历史提交（含 diff 与提交信息）

退出码：0 通过；1 发现问题；2 用法/环境错误。输出 UTF-8（CI 为 cp1252 控制台）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

#: 历史真实实体的 SHA-256 前 16 位摘要（禁止写入明文）
_BLOCK_DIGESTS = frozenset({
    "01d18027188bb06f",
    "029fe53d7ed2a9ab",
    "057b1d21299809dd",
    "0602da9f40126648",
    "07d6419efc5f978e",
    "09c3e19267dd1443",
    "0ac357c50d515157",
    "0c0770f700a04105",
    "0d8f3231cc2e4d15",
    "0dea756f6699f2c8",
    "10c99d9ccc31a343",
    "1208400cc27557e7",
    "1346e1fdcb0fe92a",
    "13508e3578bfefed",
    "136474622e99091b",
    "13c24f64d74ac559",
    "14ccaf05d3af0ed6",
    "19e1b13bc2b987cc",
    "1cf5a58755338adc",
    "1eb9dbc1d2cbce4c",
    "1fa05d9dcff1255a",
    "211fe34bc4cafd2a",
    "22ae904fdd95b2c3",
    "22fbf21d1644a53e",
    "23f28e2663a76554",
    "2481fce9ce8ccac3",
    "248216ce8dd66a34",
    "252be4cb5204a424",
    "25c502b7c6062729",
    "263669b542848708",
    "26a3ab870167e014",
    "276a8bc458036a1a",
    "277eea6a3c746875",
    "27aaa13c2c962fad",
    "27b96803577b1f18",
    "280a4e41eefcfd3e",
    "28b5a30e14fece01",
    "29825dce7f866e4a",
    "2c438250cd086cfd",
    "2d2f6dc346061ba7",
    "35c6968e24922e0b",
    "3672c6755b901763",
    "36b5ba40bf5bf207",
    "3b279d7cb730b682",
    "3b5d56199a133d2e",
    "3bade7277a02afdc",
    "3ebf6c8c28af7e5a",
    "40d7b8d88599f129",
    "4197c51c8b9bceff",
    "44253184ee0504c4",
    "452a1b0896ccb3d6",
    "45fe77a99fbd4ff9",
    "49e6b9616474b80f",
    "4a2269e650761ef0",
    "4afa692ea4447166",
    "4b23061da2d43a63",
    "4bd40f9ff871564f",
    "4d299ce2248a275e",
    "543e0570b77fdfc9",
    "558197c199890a19",
    "5704786c7467b6a6",
    "5707a53b24a578a1",
    "5795238ab02cfc14",
    "58b3ddf537c34e7b",
    "590d3f5c65232be8",
    "5a5d7e84f4324515",
    "5a7c8f2e57aabfc1",
    "5c9ca079225d7bde",
    "5cd63d81c452a88a",
    "5ee9782f9ab73244",
    "5ef6dd6a2f9293ea",
    "5fcf5c198180bc5b",
    "629b86f83493f3b0",
    "6637ceed26018ca1",
    "6713ccdc5f1a24cc",
    "6763d5d185aed382",
    "681935e47ade7eed",
    "6b2d3387d312c1d6",
    "6b582516b486e1d9",
    "6b5c7b562ec4a2d4",
    "6e0b149dc159b6b6",
    "6e5a1af4da95499f",
    "7301db0c04709eb8",
    "737e9d5b08577bd1",
    "7443291ac1a0fcc1",
    "74e0e6f9461ed1bc",
    "769e105023e6b242",
    "7812dd250c67b19d",
    "7a10ac593e107fc8",
    "7abea05f050daecb",
    "7b02a1cb719f386d",
    "7e29aec1d3f555c3",
    "7ee418313a11e121",
    "7f7b893669f22021",
    "849e03497cd617ce",
    "8530423d33d19c1f",
    "85feb02f3de53ba5",
    "89d4baa372aab5f7",
    "8a27c9a71bf1c93e",
    "8aaccd907a8a861a",
    "8b0111249b9f6192",
    "8bf44c47525ad8d9",
    "8cdd0fa395cd6f7a",
    "901daab7d4a1dbad",
    "910fc5e042207e2a",
    "911e466e6733a2b4",
    "933cae9561f61357",
    "93f3f9b094b4edd9",
    "9567a0300b4dfbe6",
    "97df6f8025958a13",
    "999bd99bbd429b0c",
    "9b23fad8b11949d9",
    "9d795c90d76a2d73",
    "9d9515617d522c0b",
    "a0004541bce04c10",
    "a29ee05d2b3d86de",
    "a2c0779a8a044f27",
    "a31cf654174153d7",
    "a36d14486bf19e75",
    "a57c339bbfed1618",
    "a98c9732f05606f3",
    "acf979cc584e1cf9",
    "acfe65fc97af9a55",
    "b072b99859f05e91",
    "b3b6a54f7ef590ed",
    "b3d2384d38d3c847",
    "b7a0fdb094171bab",
    "b88d321e222b475e",
    "bad4ad410e9c178c",
    "bb54d0ce62426cf0",
    "bbe1fde794b1a7b5",
    "bcd34bd124b21f5c",
    "bd6467865e455909",
    "bd695d8d39d2a398",
    "bdbc3e227dfd689f",
    "bfec40ea617ba210",
    "bff271985006b977",
    "c07d78c2ee5667b7",
    "c201c520628192f2",
    "c202163bfe3ccdcc",
    "c542b7257c984da1",
    "c5df344bd0e0b4c4",
    "c5ea2e8a9f071018",
    "c91da1b82633eb9e",
    "ca4ecee2f7a10059",
    "cb4e49e9de311229",
    "cca3e1258c4e807b",
    "cdfc50ae4b2bfa5b",
    "cead154b599ae7a7",
    "cf8122b15c611f1c",
    "d0c34e6509f79037",
    "d0ddc9f82fb33354",
    "d41f0b8cf582c932",
    "d43299ca8dc7f8c1",
    "d756d6d3333f779b",
    "d86dd4bad6dfb51a",
    "dc5ec786c8a5654b",
    "dd75e4ea215023be",
    "e10a9eb27784d187",
    "e28cba990809306f",
    "e61d8a5081582b8e",
    "e9534663c8c96163",
    "e9ef4c0ab858019e",
    "ea629d7ddd831a1c",
    "ea6cf39d923c306f",
    "eb07b514ecf4b774",
    "eb16c332e886ee9b",
    "eb3f29c399ed4798",
    "eb94cdb1767dc322",
    "ebf5948f5d133846",
    "edb96bdba5dacdf3",
    "f3215f52e4f6801b",
    "f4de341e2f09b020",
    "f5686c9499125c1c",
    "f5dffae98b044fd9",
    "f5ef07979222a9f1",
    "f7eda67bcc489bc5",
    "fad55058ad8901ea",
    "fb899250aa45d45c",
    "fc0e0a78e9dc3061",
    "fcb737e69c21de0f",
    "fce78d5eb66167c2",
    "fdd5bff82dffbcce",
    "fe2a36640d5e8e61",
    "ff08d2f1dd2d7591",
    "ff477f837e4481e2",
    "ff4afaccca454508",
})

#: 黑名单词长窗口（只用于含中文的串；纯数字另按 _DIGIT_LENS 滑窗）
_LENS = (2, 3, 4, 5, 6, 7, 8)
_DIGIT_LENS = (11, 15, 16, 17, 18, 19)

#: 合成测试值白名单（故意假号，不是真实信息；新增真值不应加进来）
_ALLOW_ID = {
    "110101199001011234", "11010119900101123X", "440106199001011237",
    "11010519491231002X", "110105194912310037",
}
_ALLOW_PHONE = {
    "13800138000", "13800001234", "13900139000", "13912345678", "13900005678",
    "19900101123", "13800000000",  # 最后一个是 Batch 22 detars_bridge 单测占位号
    "13900000000",  # Batch 25 desens_rules 单测 _norm_phone 占位号（+86/0086/13 位写法归一化）
}
_ALLOW_EMAIL = {"t@example.com", "test@example.com", "zhangsan@example.com", "chenzm@example.com",
                "a@example.com"}  # 最后一个是 Batch 22 detars_bridge 单测占位邮箱
#: 合成银行卡 / 执业证号样例（16–19 位；故意假号）
_ALLOW_CARD = {
    "14401202110999999", "14604202511999999",
    "6222021234567890123", "6228480000000000001", "6222020000000000000",
    "6234567891029384756", "6234567891029384757",
    "6234567891029384000", "6234567891029380000", "6234567891029384",
    # Batch 31-37 单测合成占位（wm_banner 17 位数字 / 长数字二次容错 19 位）
    "12345678901234567", "6234567890123456789",
}
_ALLOW_CASENO = {
    "（2021）示例刑初181号", "（2019）示例仲字第3-5505号",
    "（2025）粤0101民初12345号", "（2024）粤01民终123号", "（2024）粤01民初123号",
    "（2024）示例刑初1号",  # Batch 23 desens_scan 单测合成案号
}
#: 合成 15 位旧式工商注册号样例（故意假号；只在带标签时生效）
_ALLOW_BIZNO = {"440106000000000"}
_EMAIL_FILE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg", ".json",
                   ".md", ".py", ".txt", ".ico", ".html", ".css", ".js")

_ID_RE = re.compile(r"(?<![0-9])[0-9]{17}[0-9Xx](?![0-9])")
_PHONE_RE = re.compile(r"(?<![0-9])1[3-9][0-9]{9}(?![0-9])")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CASENO_RE = re.compile(r"[（(]\s*(?:19|20)[0-9]{2}\s*[）)][^\n，。；、]{2,26}?号")
_CARD_RE = re.compile(r"(?<![0-9A-Za-z])[0-9]{16,19}(?![0-9A-Za-z])")
#: 带标签的 15 位旧式工商注册号（裸 15 位数字容易误伤金额/期限，只在有标签时才认）
_BIZNO_RE = re.compile(
    r"(?:注册号|执照注号|执照号|工商注册号|登记号|注号)[：:\s]{0,6}([0-9]{15})(?![0-9])")

_TEXT_SUFFIX = (".py", ".md", ".json", ".txt", ".yml", ".yaml", ".toml",
                ".bat", ".ps1", ".cfg", ".ini", ".js", ".ts", ".html", ".css")
_SKIP_PREFIX = ("licenses/", "requirements")
_SKIP_DIRS = {".git", "env", "pii-env", "models", "blobs", "home", "output",
              "eval", "_backup", "_rt", "__pycache__", ".pytest_cache", ".mypy_cache"}


def _dig(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _is_candidate(rel: str) -> bool:
    norm = rel.replace("\\", "/")
    if norm.startswith(_SKIP_PREFIX) or "/__pycache__/" in norm:
        return False
    return norm.lower().endswith(_TEXT_SUFFIX)


def _iter_files(root: str):
    """优先 git ls-files（只扫受控文件）；不是 git 仓库时退回目录遍历。"""
    try:
        proc = subprocess.run(["git", "-C", root, "ls-files"],
                              capture_output=True, timeout=60)
        if proc.returncode == 0:
            rels = [x.decode("utf-8", "replace") for x in proc.stdout.splitlines()]
            return [os.path.join(root, r) for r in rels if _is_candidate(r)]
    except (OSError, subprocess.SubprocessError):
        pass
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            if _is_candidate(rel):
                out.append(full)
    return out


def _block_hit(run: str):
    """连续串里是否含黑名单实体；命中返回摘要前 8 位，否则 None。"""
    n = len(run)
    has_cjk = any("\u4e00" <= c <= "\u9fff" for c in run)
    if has_cjk:
        for length in _LENS:
            if length > n:
                continue
            for i in range(n - length + 1):
                d = _dig(run[i:i + length])
                if d in _BLOCK_DIGESTS:
                    return d[:8]
        return None
    if run.isdigit():
        if _dig(run) in _BLOCK_DIGESTS:
            return _dig(run)[:8]
        for length in _DIGIT_LENS:
            if length > n:
                continue
            for i in range(n - length + 1):
                d = _dig(run[i:i + length])
                if d in _BLOCK_DIGESTS:
                    return d[:8]
        return None
    low = run.lower()
    if _dig(low) in _BLOCK_DIGESTS:
        return _dig(low)[:8]
    return None


def _mask(value: str) -> str:
    if len(value) <= 6:
        return value[0] + "*" * (len(value) - 2) + value[-1]
    return value[:4] + "*" * max(2, len(value) - 7) + value[-3:]


def scan_text(text: str, path: str = ""):
    """扫描一段文本，返回问题列表 [{path, line, kind, detail}]。"""
    issues = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for run in re.findall(r"[\u4e00-\u9fff0-9A-Za-z_]{2,}", line):
            hit = _block_hit(run)
            if hit:
                issues.append({"path": path, "line": lineno,
                               "kind": "敏感实体", "detail": "命中历史实体摘要 " + hit})
                break
        for m in _ID_RE.finditer(line):
            if m.group(0) not in _ALLOW_ID:
                issues.append({"path": path, "line": lineno,
                               "kind": "身份证号", "detail": _mask(m.group(0))})
        for m in _PHONE_RE.finditer(line):
            if m.group(0) not in _ALLOW_PHONE:
                issues.append({"path": path, "line": lineno,
                               "kind": "手机号", "detail": _mask(m.group(0))})
        for m in _EMAIL_RE.finditer(line):
            val = m.group(0)
            if val.lower() in _ALLOW_EMAIL or val.lower().endswith(_EMAIL_FILE_EXT):
                continue
            issues.append({"path": path, "line": lineno,
                           "kind": "邮箱", "detail": _mask(val)})
        for m in _CASENO_RE.finditer(line):
            raw = m.group(0)
            norm = re.sub(r"\s+", "", raw)
            if raw in _ALLOW_CASENO or norm in _ALLOW_CASENO:
                continue
            issues.append({"path": path, "line": lineno,
                           "kind": "案号", "detail": _mask(raw)})
        for m in _CARD_RE.finditer(line):
            val = m.group(0)
            if val in _ALLOW_CARD or val in _ALLOW_ID:
                continue
            issues.append({"path": path, "line": lineno,
                           "kind": "银行卡/证号", "detail": _mask(val)})
        for m in _BIZNO_RE.finditer(line):
            val = m.group(1)
            if val in _ALLOW_BIZNO:
                continue
            issues.append({"path": path, "line": lineno,
                           "kind": "15位注册号", "detail": _mask(val)})
    return issues


def _commit_message(root: str):
    """取 HEAD 提交信息（CI 浅克隆也有）；非 git 目录返回 None。"""
    try:
        proc = subprocess.run(["git", "-C", root, "log", "-1", "--format=%B"],
                              capture_output=True, timeout=30)
        if proc.returncode == 0:
            return proc.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _history_text(root: str):
    """取全部历史提交的 patch（含提交信息与所有新增行）；非 git 仓库返回 None。"""
    try:
        proc = subprocess.run(
            ["git", "-C", root, "log", "--all", "-p", "--no-color",
             "--format=commit %H%n%B", "--", ".",
             ":(exclude)licenses/**", ":(exclude)requirements*"],
            capture_output=True, timeout=180)
        if proc.returncode == 0:
            return proc.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def check(root: str, history: bool = False):
    root = os.path.abspath(root)
    files = _iter_files(root)
    issues = []
    for full in files:
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        rel = os.path.relpath(full, root).replace("\\", "/")
        issues.extend(scan_text(text, rel))
    # 提交信息同样是公开可见的（GitHub 页面/对比页），一并过门禁
    msg = _commit_message(root)
    if msg:
        issues.extend(scan_text(msg, "<commit-message>"))
    if history:
        hist = _history_text(root)
        if hist:
            # 去掉 diff 行首的 +/-/空格 标记，避免 diff 前缀与装饰器串成邮箱形状误报
            lines = hist.splitlines()
            cleaned = "\n".join(
                ln[1:] if ln[:1] in "+- " else ln for ln in lines)
            issues.extend(scan_text(cleaned, "<git-history>"))
    return files, issues


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, OSError, ValueError):  # 兜底：非关键失败忽略
        pass
    parser = argparse.ArgumentParser(description="敏感真实实体 / PII 模式防回归门禁")
    parser.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--history", action="store_true",
                        help="额外扫描全部 git 历史提交的 patch 与提交信息")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.root):
        print("根目录不存在: %s" % args.root, file=sys.stderr)
        return 2
    files, issues = check(args.root, history=args.history)
    if args.json:
        print(json.dumps({"files": len(files), "issues": issues}, ensure_ascii=False, indent=1))
    else:
        for it in issues:
            print("%s:%s: [%s] %s" % (it["path"], it["line"], it["kind"], it["detail"]))
        if issues:
            print("check_sensitive_content: 扫描 %d 个文件，发现 %d 项问题" % (len(files), len(issues)))
        else:
            print("check_sensitive_content: 扫描 %d 个文件，通过（0 项问题）" % len(files))
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
