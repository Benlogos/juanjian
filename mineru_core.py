# -*- coding: utf-8 -*-
"""
MinerU 控制核心
==============
把「查状态 / 启动 / 停止 / 重启」的逻辑集中在这里，
供 GUI 面板与命令行脚本共用，避免维护多份实现。

对外主要接口：
    state()           -> dict      当前状态快照
    start(log)        -> bool      启动并等待引擎就绪
    stop(log)         -> bool      停止并清理残留
    restart(log)      -> bool      先停再启
"""

import os
import queue
import re
import subprocess
import threading
import time

# 【2026-12 便携化：根目录不再写死 <仓库目录>】
# 这个工具箱要能被压缩发给别人 / 换机运行，所以根目录必须**运行时推导**：
#   1) 环境变量 MINERU_ROOT 优先（安装脚本、进阶用户可以用它指到别处）
#   2) 否则取本文件所在的目录（即 env/、home/、models/ 的同级）
# 原来写死成 <仓库目录>，换台机器就只剩一句"找不到 mineru.exe"。
import paths

_HERE = os.path.dirname(os.path.abspath(__file__))
MINERU_ROOT = paths.root_dir()
MINERU_HOME = paths.home_dir()
MINERU_ENV = os.path.join(MINERU_ROOT, "env")
LOG_DIR = os.path.join(MINERU_HOME, "logs")
PORT = 15980


def _first_file(*paths):
    for p in paths:
        if p and os.path.isfile(p):
            return p
    return None


# 两种运行时布局都要支持：
#   A) venv（pip 安装出来的开发布局）:  env/Scripts/python.exe + env/Scripts/mineru.exe
#   B) 便携版（离线安装包）:              env/python.exe
#
# 为什么便携版没有 env/Scripts/mineru.exe：pip 生成的 console 脚本 exe 把
# 「创建时的解释器绝对路径」写死在 exe 里，一搬家就失效。离线包不预生成
# 这种 exe，统一用 `python -m mineru.cli.main` 调用，搬到哪里都能跑。
MINERU_PY = _first_file(
    os.path.join(MINERU_ENV, "Scripts", "python.exe"),
    os.path.join(MINERU_ENV, "python.exe"),
)
MINERU_EXE = _first_file(os.path.join(MINERU_ENV, "Scripts", "mineru.exe"))


def mineru_ready():
    """MinerU 运行时是否可用（console exe 或 python 解释器任一在）。"""
    return bool(MINERU_EXE or MINERU_PY)


def _mineru_argv(*args):
    """mineru CLI 的调用参数。有 console exe 用 exe，没有就用 python -m。"""
    if MINERU_EXE:
        return [MINERU_EXE, *args]
    if MINERU_PY:
        return [MINERU_PY, "-m", "mineru.cli.main", *args]
    return [os.path.join(MINERU_ENV, "Scripts", "mineru.exe"), *args]


def ensure_home_config():
    """保证 home/config.yaml 的 model.base_dir 指向本机路径。

    为什么需要：离线安装包解压/复制到别的盘、换机器后，旧 config.yaml 里的
    base_dir 还是上一台的绝对路径（比如 D:\\MinerU\\home\\models），MinerU
    会找不到模型。这里在启动前悄悄校正回来，用户不用手改配置。

    返回 True 表示做过修正（或新建）。
    """
    cfg = os.path.join(MINERU_HOME, "config.yaml")
    want = os.path.join(MINERU_HOME, "models")
    want_s = want.replace("\\", "/")
    try:
        if not os.path.isdir(MINERU_HOME):
            os.makedirs(MINERU_HOME, exist_ok=True)
        if not os.path.isfile(cfg):
            with open(cfg, "w", encoding="utf-8") as f:
                f.write("model:\n  base_dir: %s\n  onnx_device: gpu\n" % want_s)
            return True
        with open(cfg, encoding="utf-8", errors="replace") as f:
            t = f.read()
        m = re.search(r"(?m)^\s*base_dir\s*:\s*(.*?)\s*$", t)
        if m:
            cur = m.group(1).strip().strip('"').strip("'")
            if cur and os.path.normcase(cur) == os.path.normcase(want):
                return False
            t = re.sub(r"(?m)^\s*base_dir\s*:.*$", "  base_dir: " + want_s, t)
        elif re.search(r"(?m)^model\s*:\s*$", t):
            t = re.sub(r"(?m)^(model\s*:\s*)$",
                       lambda mm: mm.group(1) + "\n  base_dir: " + want_s, t, count=1)
        else:
            t = t.rstrip("\n") + "\nmodel:\n  base_dir: %s\n" % want_s
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(t)
        return True
    except OSError:  # 兜底：失败时走默认分支（返回/继续）
        return False


# 模块一加载就把 base_dir 校正一次（便宜：读一个几百字节的 yaml）
try:
    ensure_home_config()
except Exception:  # 兜底：非关键失败忽略
    pass

# 引擎进程的启动特征。**只认本安装目录里的进程**：命令行里必须同时出现
# 引擎模块/llama 标记 **且** exe 或命令行指向本安装（MINERU_ROOT/MINERU_ENV），
# 否则本机同时跑的其他 MinerU / LM Studio / llama.cpp 会被误杀或误判成引擎。
#: 常驻型模块标记：出现即算引擎本体
ROOT_MARKERS = (
    "mineru.doclib.app",
    "mineru.parser.api_server",
    "mineru.parse_worker",
    "llama-server",
    "llama_server",
)
#: 本安装 CLI（mineru.cli.main）里的一次性子命令：跑完就退，不是引擎进程。
#: 第二轮审查 P2-6：GUI 每轮 detail 探测会起 `server status`，用户同时点解析
#: 时 state() 因此短暂报「引擎在跑」→ parse_file 跳过 start() → parse 报未运行。
_CLI_ONESHOT_TOKENS = (
    "parse", "status", "stop", "config", "show", "list", "ls",
    "info", "version", "--version", "-h", "--help",
)
_CLI_DAEMON_TOKENS = ("server", "serve")


def _is_engine_cmd(cmd):
    """命令行是否像「本安装的常驻引擎」（供 engine_processes 判根进程）。"""
    text = cmd or ""
    if any(m in text for m in ROOT_MARKERS):
        return True
    if "mineru.cli.main" not in text:
        return False
    tail = text.split("mineru.cli.main", 1)[1]
    tokens = [t.strip("'\"").lower() for t in tail.split() if t.strip("'\"")]
    if not tokens:
        return False
    if "server" in tokens and "start" in tokens:
        return True
    if any(t in _CLI_ONESHOT_TOKENS for t in tokens):
        return False
    # serve 系或未知子命令：保守认作常驻（只要不带一次性标记）
    return any(t in _CLI_DAEMON_TOKENS for t in tokens)


def _norm_cmd_text(value):
    return (value or "").replace("/", "\\").lower()


_OWN_ROOT_PREFIX = _norm_cmd_text(os.path.abspath(MINERU_ROOT)).rstrip("\\") + "\\"
_OWN_ENV_PREFIX = _norm_cmd_text(os.path.abspath(MINERU_ENV)).rstrip("\\") + "\\"


def _is_own_process(exe_path, cmd):
    """exe 或命令行是否指向本安装目录（防止误伤本机其他 MinerU/llama.cpp）。"""
    blob = _norm_cmd_text((exe_path or "") + " " + (cmd or ""))
    return _OWN_ROOT_PREFIX in blob or _OWN_ENV_PREFIX in blob


def _port_listener_pids():
    """监听本引擎端口（PORT）的进程 PID 集合。"""
    pids = set()
    if psutil is None:
        return pids
    try:
        for conn in psutil.net_connections(kind="inet"):
            try:
                if (conn.laddr and conn.laddr.port == PORT
                        and conn.status == psutil.CONN_LISTEN and conn.pid):
                    pids.add(conn.pid)
            except Exception:  # 兜底：失败时走默认分支（返回/继续）
                continue
    except (psutil.AccessDenied, OSError):
        pass
    return pids

# 最近一次 mineru status 的原始输出。start() 就绪时会写进来，
# GUI 可以据此直接取显卡名，不必再花 3.8 秒重复查询。
_last_status = ""

try:
    import psutil
except ImportError:
    psutil = None


def child_env():
    env = dict(os.environ)
    env["MINERU_HOME"] = MINERU_HOME
    extra = [MINERU_ENV, os.path.join(MINERU_ENV, "Scripts")]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    return env


# ---------------------------------------------------------------- 子进程执行
#
# 面板是用 pythonw.exe 跑的，它本身没有控制台。子进程（mineru.exe / icacls /
# netstat / taskkill）都是控制台程序，Windows 会给每个都分配一个新控制台窗口，
# 于是每探一次状态就闪一个黑框 —— 实测每轮 detail 探测都拉起一对
# mineru.exe + conhost.exe，真是"反反复复弹黑框"的来源。
#
# 这里统一走 _run()，用 CREATE_NO_WINDOW 在创建时就不分配控制台，
# 再叠一个 SW_HIDE 的 STARTUPINFO 双保险（某些系统/场景下只认其中一个）。

_CREATE_NO_WINDOW = 0x08000000


def _startupinfo():
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0        # SW_HIDE
    return si


def _run(args, timeout=60, encoding="utf-8", env=None):
    """跑一个控制台子进程，全程不弹窗口。输出仍正常捕获。"""
    kwargs = dict(
        capture_output=True, text=True, encoding=encoding,
        errors="replace", timeout=timeout,
    )
    if env is not None:
        kwargs["env"] = env
    if os.name == "nt":
        kwargs["creationflags"] = _CREATE_NO_WINDOW
        kwargs["startupinfo"] = _startupinfo()
    return subprocess.run(args, **kwargs)


# ---------------------------------------------------------------- 进程与状态

def engine_processes():
    """本安装拥有的引擎进程 [(pid, 内存MB, 简述)]

    venv 里的 python 只是几 MB 的启动壳，真正吃内存的模型进程挂在
    「系统 Python」名下（约 1 GB），所以要先找到根进程再收整棵子进程树。

    识别口径（B1-2）：
      · 根进程必须**属于本安装**（exe 或命令行落在 MINERU_ROOT/MINERU_ENV 内），
        且命令行含 MinerU/llama-server 标记；或监听本引擎端口的自有进程；
      · 不再凭通用 `llama-server`/`llama_server` 字样就认领其他安装或
        LM Studio 等无关进程，停止引擎只终止这里列出的自有进程树。
    """
    if psutil is None:
        return []
    me = os.getpid()
    listener_pids = _port_listener_pids()
    roots = {}
    for p in psutil.process_iter(["pid", "name"]):
        try:
            if p.info["pid"] == me:
                continue
            nm = (p.info.get("name") or "").lower()
            if not ("python" in nm or "llama" in nm or "mineru" in nm):
                continue
            cmd = " ".join(p.cmdline())
            try:
                exe = p.exe()
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                exe = ""
            if not _is_own_process(exe, cmd):
                continue
            marker = _is_engine_cmd(cmd)
            if marker or p.info["pid"] in listener_pids:
                roots[p.info["pid"]] = p
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    procs = {}
    for root in roots.values():
        group = [root]
        try:
            group += root.children(recursive=True)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        for p in group:
            if p.pid == me:
                continue
            try:
                procs[p.pid] = p
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    found = []
    for pid, p in procs.items():
        try:
            cmd = " ".join(p.cmdline())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            cmd = ""
        if "api_server" in cmd:
            kind = "解析引擎"
        elif "llama" in cmd:
            kind = "VLM 引擎"
        elif "doclib" in cmd:
            kind = "主服务"
        else:
            kind = "模型进程"
        try:
            mem = round(p.memory_info().rss / 1024 / 1024)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            mem = 0
        found.append((pid, mem, kind))
    found.sort(key=lambda x: -x[1])
    return found


def port_in_use():
    if psutil is not None:
        try:
            for c in psutil.net_connections(kind="inet"):
                if c.laddr and c.laddr.port == PORT and c.status == psutil.CONN_LISTEN:
                    return True
            return False
        except (psutil.AccessDenied, OSError):
            pass
    try:
        r = _run(["netstat", "-ano"], encoding="mbcs")
        for line in (r.stdout or "").splitlines():
            if str(PORT) in line and "LISTENING" in line:
                return True
        return False
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return False


def status_text(timeout=60):
    global _last_status
    try:
        r = _run(_mineru_argv("server", "status"), timeout=timeout,
                 env=child_env())
        out = (r.stdout or "") + (r.stderr or "")
        if out:
            _last_status = out
        return out
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return ""


def gpu_name(text):
    """从 status 输出里提取显卡型号。

    不能取第一条匹配：status 是 rich 画的表格，长显卡名会被列宽截断，
    第一个 name='... 往往只到 'NVIDIA        │'（实测踩过，界面显示成
    「NVIDIA」带个竖线）。同一条信息在输出里会出现 3-4 次，所以收集全部
    候选、取最长的那个才是完整的。
    """
    best = ""
    for ln in text.splitlines():
        if "name='" not in ln:
            continue
        if not ("NVIDIA" in ln or "Radeon" in ln or "Arc" in ln):
            continue
        try:
            cand = ln.split("name='")[1].split("'")[0]
        except IndexError:
            continue
        # 表格边框/换行截断会残留框线和填充空格
        cand = cand.strip().strip("│|").strip()
        if len(cand) > len(best):
            best = cand
    return best


def known_gpu_name():
    """用最近一次 status 输出拿显卡名，不再额外调 CLI。

    start() 就绪时已经解析过一次，GUI 可以直接取，省掉 3.8 秒的重复查询。
    """
    return gpu_name(_last_status)


def state(detail=True):
    """当前状态快照

    detail=False 走快路径：只看进程和端口（几十毫秒），不调 status 命令，
    用于高频刷新。detail=True 会额外调 mineru status（约 3-4 秒）拿显卡信息。
    """
    procs = engine_processes()
    mem = sum(p[1] for p in procs)
    busy = port_in_use()
    # 只把自有进程视为"引擎在运行"；若端口被别的程序占着（procs 为空），
    # 不谎报引擎已运行（真实解析时会报端口/服务错误）。没有 psutil 的旧环境
    # 才退回"端口在监听即运行"的保守判断。
    running = bool(procs) or (busy and psutil is None)

    if not detail:
        return {
            "running": running,
            "port": busy,
            "processes": procs,
            "mem_mb": mem,
            "gpu_ready": None,      # 未知，不改变界面已有显示
            "gpu_name": "",
            "raw": "",
        }

    out = status_text(timeout=45)
    if ("未在运行" in out) or ("未运行" in out):
        running = False
    gpu_ready = "DmlExecutionProvider" in out
    return {
        "running": running,
        "port": busy,
        "processes": procs,
        "mem_mb": mem,
        "gpu_ready": gpu_ready,
        "gpu_name": gpu_name(out) if gpu_ready else "",
        "raw": out,
    }


# ---------------------------------------------------------------- 权限自检

#: 可以写 home 的可信主体（其余主体拿到写权限就视为不安全）
_TRUSTED_PRINCIPALS = ("NT AUTHORITY\\SYSTEM", "BUILTIN\\Administrators",
                       "SYSTEM", "Administrators")


def _principal_trusted(name):
    nm = (name or "").strip().strip('"').upper()
    if not nm:
        return False
    ud = "%s\\%s" % (os.environ.get("USERDOMAIN", ""),
                     os.environ.get("USERNAME", ""))
    if nm in (ud.upper(), os.environ.get("USERNAME", "").upper()):
        return True
    for t in _TRUSTED_PRINCIPALS:
        if nm == t.upper() or nm.endswith("\\" + t.upper()):
            return True
    return False


def _acl_untrusted_writers():
    """列出 home 目录 ACL 里「不可信且有写权限」的主体名（icacls 解析）。"""
    bad = []
    try:
        r = _run(["icacls", MINERU_HOME], encoding="mbcs")
        for line in (r.stdout or "").splitlines():
            s = line.strip()
            if ":" not in s or "(" not in s:
                continue
            # icacls 第一行是「路径 + 第一条 ACE」连在一起，先把路径前缀剥掉
            if s.lower().startswith(MINERU_HOME.lower()):
                s = s[len(MINERU_HOME):].lstrip()
            name, _, rest = s.partition(":")
            name = name.strip()
            if not name:
                continue
            up = rest.upper()
            if "(DENY)" in up:
                continue
            if any(t in up for t in ("(F)", "(M)", "(W)", "(WD)", "(AD)")):
                if not _principal_trusted(name):
                    bad.append(name)
    except Exception:  # 兜底：保存/写入失败不阻断主流程
        pass
    return bad


def acl_is_safe():
    """检查 home 目录是否只让「本人 / SYSTEM / Administrators」可写。

    为什么不用白名单组名：C:\\Users\\...\\AppData 这类目录会继承一些
    名字奇怪的 capability SID（S-1-15-3-1024-...），组名白名单认不出来，
    结果 acl 检查放行、MinerU 启动时却报
    "Credential configuration directory must not be writable by other users"。
    所以改成：**凡是非可信主体拿到写权限就算不安全**。
    """
    if not os.path.isdir(MINERU_HOME):
        return True
    return not _acl_untrusted_writers()


def fix_acl(log=print):
    """断开继承，只留 本人 / SYSTEM / Administrators

    MinerU 保护凭据文件，要求配置目录不能被其他用户写入；
    非系统盘根目录默认带 Authenticated Users 可修改，继承下来就会启动失败。
    注意不能用 icacls /T /reset —— 那会把刚设好的显式规则一并清掉。
    """
    user = "{}\\{}".format(os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", ""))
    log("检测到权限过宽，正在修复（仅本人、SYSTEM、管理员可访问）")
    try:
        _run(["icacls", MINERU_HOME, "/inheritance:r"], encoding="mbcs")
        _run(
            ["icacls", MINERU_HOME, "/grant:r",
             user + ":(OI)(CI)F",
             "NT AUTHORITY\\SYSTEM:(OI)(CI)F",
             "BUILTIN\\Administrators:(OI)(CI)F"],
            encoding="mbcs",
        )
        # 继承来的额度没了，但原来「显式」给出去（例如装过一次宽权限）的还在，
        # 逐个摘掉，直到只剩可信主体
        for nm in _acl_untrusted_writers():
            _run(["icacls", MINERU_HOME, "/remove:g", nm], encoding="mbcs")
        ok = acl_is_safe()
        log("权限已修复" if ok else "权限修复后仍不达标，可能被安全软件拦截")
        return ok
    except Exception as exc:
        log("修复权限失败: " + repr(exc))
        return False


def clear_logs():
    """截断旧日志（不删除文件，避免沙箱 safe-delete 拦截）；含轮转备份 .log.N 与 tools/ 子目录"""
    if not os.path.isdir(LOG_DIR):
        return
    for folder in (LOG_DIR, os.path.join(LOG_DIR, "tools")):
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            if ".log" not in name:
                continue
            try:
                with open(os.path.join(folder, name), "w", encoding="utf-8"):
                    pass
            except OSError:  # 兜底：非关键失败忽略
                pass


# ---------------------------------------------------------------- 动作

def _ensure_managed_mode(log=None):
    """把 parse_server.local.mode 设成 managed（幂等）。

    【为什么必须】**全新的 home 里 doclib.db 是空的**，这一项默认 "disabled"，
    managed 的解析子进程根本不会启动，status 里永远不会出现 DmlExecutionProvider
    —— 界面就一直卡在「加载中」。老机器能跑是因为之前手工设过。
    设置需要服务在运行，所以放在 server start 之后调用；改完健康检查循环
    会热加载并拉起解析子进程，不用重启服务。
    """
    try:
        r = _run(_mineru_argv("config", "set", "parse_server.local.mode", "managed"),
                 timeout=60, env=child_env())
        ok = (r.returncode == 0)
        if not ok and log:
            txt = ((r.stdout or "") + (r.stderr or "")).strip()
            log("设置本地解析模式失败：" + txt.splitlines()[-1][:160])
        return ok
    except Exception as exc:
        if log:
            log("设置本地解析模式异常：%r" % (exc,))
        return False


def _tail_lines(path, n=6):
    """取日志文件最后 n 行（非空）。读不到返回空列表。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [x.rstrip() for x in f if x.strip()]
        return [x[:300] for x in lines[-n:]]
    except OSError:  # 兜底：失败时走默认分支（返回/继续）
        return []


def start(log=print, wait=90):
    """启动引擎并等待就绪。返回是否成功（已就绪）。"""
    if not mineru_ready():
        log("找不到 MinerU 运行时: " + (MINERU_EXE or MINERU_PY or MINERU_ENV))
        return False

    if not acl_is_safe():
        fix_acl(log)

    st = state()
    if st["running"]:
        log("服务已在运行，跳过启动")
    else:
        log("正在启动服务 ...")
        clear_logs()
        try:
            r = _run(_mineru_argv("server", "start"), timeout=180,
                     env=child_env())
            msg = ((r.stdout or "") + (r.stderr or "")).strip()
            lines = [x.strip() for x in (msg or "").splitlines() if x.strip()]
            if lines:
                # 失败时把全部输出都打出来 —— 真正的原因（权限/端口/缺模块）
                # 往往在最后一行，只打第一行等于把线索藏起来。
                for x in (lines if r.returncode != 0 else lines[:1]):
                    log(x[:300])
            if r.returncode != 0:
                # server start 内部只给 30 秒，冷启动常需 35-40 秒，
                # 这里不放弃，交给下面的轮询判断真实结果。
                log("启动命令未在 30 秒内确认完成，继续等待引擎加载 ...")
                # 权限类错误（home 目录被别的账户可写）：当场收紧再重试一次，
                # 别让用户干等 90 秒。
                tail_txt = "\n".join(
                    _tail_lines(os.path.join(LOG_DIR, "doclib.stderr.log"), 20))
                if ("Credential configuration" in tail_txt
                        or "must not be writable" in tail_txt):
                    log("检测到 home 目录权限过宽，正在收紧并重试启动 ...")
                    fix_acl(log)
                    try:
                        r2 = _run(_mineru_argv("server", "start"),
                                  timeout=180, env=child_env())
                        m2 = ((r2.stdout or "") + (r2.stderr or "")).strip()
                        if m2:
                            log(m2.splitlines()[-1][:300])
                    except Exception:  # 兜底：非关键失败忽略
                        pass
        except subprocess.TimeoutExpired:
            log("启动命令超时，继续等待引擎加载 ...")

    # 新装的 home 里配置是空的 → 解析子进程不会起来（见函数注释）。
    # 服务刚起可能还没接上，失败的话下面等待循环里再补几次。
    managed_ok = _ensure_managed_mode(log)

    log("等待引擎加载模型（首次约 20 至 40 秒）...")
    waited = 0
    while waited < wait:
        if not managed_ok and waited >= 6:
            managed_ok = _ensure_managed_mode(log)
        out = status_text()
        if "DmlExecutionProvider" in out:
            name = gpu_name(out)
            log(f"引擎已就绪（GPU 加速）{name}".rstrip())
            return True
        if "CPUExecutionProvider" in out:
            log("引擎已就绪（CPU 模式）")
            return True
        time.sleep(3)
        waited += 3
        log(f"已等待 {waited} 秒 ...")
    log(f"[警告] 等待 {wait} 秒仍未就绪，日志目录：" + LOG_DIR)
    # 把引擎日志的最后几行直接贴到界面上，省得用户不知道该翻哪个文件
    for _name in ("doclib.stderr.log", "doclib.log"):
        for _ln in _tail_lines(os.path.join(LOG_DIR, _name), 6):
            log("  [%s] %s" % (_name, _ln))
    return False


def _kill(pid):
    """先温和终止，超时强杀（含子进程）"""
    if psutil is not None:
        try:
            p = psutil.Process(pid)
            for c in p.children(recursive=True):
                try:
                    c.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            p.terminate()
            try:
                p.wait(timeout=8)
                return True
            except psutil.TimeoutExpired:
                p.kill()
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    try:
        r = _run(["taskkill", "/PID", str(pid), "/T", "/F"], encoding="mbcs")
        return r.returncode == 0
    except Exception:  # 兜底：失败时走默认分支（返回/继续）
        return False


def stop(log=print):
    """停止引擎并清理残留。返回是否已彻底停止。"""
    if not mineru_ready():
        log("找不到 MinerU 运行时: " + (MINERU_EXE or MINERU_PY or MINERU_ENV))
        return False

    st = state()
    if st["mem_mb"]:
        log(f"引擎当前占用内存约 {st['mem_mb']} MB")

    if st["running"]:
        log("正在停止服务 ...")
        try:
            r = _run(_mineru_argv("server", "stop"), timeout=180,
                     env=child_env())
            msg = ((r.stdout or "") + (r.stderr or "")).strip()
            if msg:
                log(msg.splitlines()[0])
        except subprocess.TimeoutExpired:
            log("停止命令超时，继续检查实际状态 ...")
        waited = 0
        while waited < 30 and port_in_use():
            time.sleep(2)
            waited += 2
    else:
        log("服务未在运行")

    time.sleep(2)
    leftovers = engine_processes()
    if leftovers:
        for pid, mem, kind in leftovers:
            if _kill(pid):
                log(f"已清理残留 {kind} (PID {pid}, {mem} MB)")
            else:
                log(f"无法结束 {kind} (PID {pid})，可能需要管理员权限")
        time.sleep(2)
        leftovers = engine_processes()
    else:
        log("无残留进程")

    busy = port_in_use()
    final = engine_processes()
    freed = max(0, st["mem_mb"] - sum(p[1] for p in final))
    if not busy and not final:
        log("引擎已完全停止" + (f"，释放内存约 {freed} MB" if freed else ""))
        return True
    log("端口仍被占用，停止可能未完成" if busy else "端口已释放，但仍有进程存活")
    return False


def restart(log=print):
    """先停再启"""
    log("--- 重启：先停止 ---")
    stop(log)
    log("--- 重启：再启动 ---")
    return start(log)


# ---------------------------------------------------------------- 文档解析
#
# 引擎（tier basic/standard）依赖已启动的本地服务，parse 自己不会拉起它。
# 实测：引擎停着直接 parse 会报「本地 mineru 服务未运行」。所以解析前必须先确保
# 引擎就绪，这一步由 parse_batch() 统一处理。

OUTPUT_DIR = os.path.join(MINERU_ROOT, "output")   # 旧的全局输出目录（兜底/兼容）
#: 用户指定的固定输出目录（一行文本；空 = 没设置，跟随原文件）
_OUT_FILE = os.path.join(MINERU_HOME, "output_dir.txt")
_LAST_OUT_DIR = ""      # 本次会话最近一次实际用到的输出目录（「打开输出目录」用）

# 常见的可 OCR 输入
SUPPORTED_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".bmp",
                 ".tif", ".tiff", ".webp")


def custom_output_dir():
    """用户设置的固定输出目录；没设置返回 ""。"""
    try:
        with open(_OUT_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:  # 兜底：失败时走默认分支（返回/继续）
        return ""


def set_custom_output_dir(path):
    """设置/清除固定输出目录（空字符串 = 恢复默认：原文件旁的 output\\）。"""
    try:
        os.makedirs(MINERU_HOME, exist_ok=True)
        p = (path or "").strip()
        if p:
            p = os.path.abspath(p)
            os.makedirs(p, exist_ok=True)
        with open(_OUT_FILE, "w", encoding="utf-8") as f:
            f.write(p)
        return True
    except OSError:  # 兜底：失败时走默认分支（返回/继续）
        return False


def output_dir_for(src):
    """给某个源文件算输出目录：
      · 设了固定输出目录 → 用它（解析/脱敏/打码统一）
      · 没设 → 源文件所在目录下新建的 output\\
    顺手记住本次用到的目录（供「打开输出目录」用）。
    """
    global _LAST_OUT_DIR
    c = custom_output_dir()
    if c:
        try:
            os.makedirs(c, exist_ok=True)
        except OSError:
            pass
        _LAST_OUT_DIR = c
        return c
    d = os.path.join(os.path.dirname(os.path.abspath(src)), "output")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    _LAST_OUT_DIR = d
    return d


def remember_output_dir(d):
    """记录最近一次输出目录（调用方自己算好目录时用）。"""
    global _LAST_OUT_DIR
    if d:
        _LAST_OUT_DIR = d


def last_output_dir():
    """当前该打开的输出目录：最近用到的 → 固定目录 → 旧的全局 output。"""
    if _LAST_OUT_DIR and os.path.isdir(_LAST_OUT_DIR):
        return _LAST_OUT_DIR
    c = custom_output_dir()
    if c:
        return c
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    return OUTPUT_DIR


def ensure_output_dir():
    """兼容老调用：返回当前应该用的输出目录（会建目录）。"""
    d = last_output_dir()
    os.makedirs(d, exist_ok=True)
    return d


def default_out_path(src):
    """默认输出：<源文件目录>\\output\\<原文件名>.md（设了固定目录则在其下）。"""
    stem = os.path.splitext(os.path.basename(src))[0]
    return os.path.join(output_dir_for(src), stem + ".md")


def open_path(path):
    """用系统默认程序打开文件或文件夹（不弹黑框）"""
    try:
        if not os.path.exists(path):
            return False
        os.startfile(path)
        return True
    except OSError:  # 兜底：失败时走默认分支（返回/继续）
        return False


def _popen_stream(args, timeout=60, env=None):
    """启动子进程并流式读取输出，全程不弹窗口"""
    kwargs = dict(
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        env=env if env is not None else child_env(),
    )
    if os.name == "nt":
        kwargs["creationflags"] = _CREATE_NO_WINDOW
        kwargs["startupinfo"] = _startupinfo()
    return subprocess.Popen(args, **kwargs)


# ---------------------------------------------------------------- 解析进度
#
# 为什么不能读 CLI 的 stdout：`mineru parse` 在非 tty 环境下只吐
# 「解析已排队」和一堆「解析状态: parsing」，没有任何页码。
# 页码只在**解析引擎自己的 stderr 日志**里，也就是
#   home\logs\doclib.parse-server.stderr.log（相对项目根目录）
# 里面有几类有用信息：
#
#   Hybrid processing window 1/2: pages 1-64/100 (64 pages)   窗口划分
#   Layout Predict:  67%|██████▋   | 2/3 [00:00<00:00, 6.02it/s]   逐页（分母=页数）
#   OCR-det:         45%|████▌     | 352/781 [00:06<00:07, 55it/s]  文字区域
#   OCR-rec Predict: 83%|████████▎ | 1182/1430 [00:04<00:01, 139it/s] 文字内容
#   Table-wireless Predict / OCR-seal                               表格 / 印章
#   model_list infer finished, pages=60, cost=...                   推理结束
#
# 只有 Layout 那一条的分母是**页数**，OCR 那些是元素/文本框数量。
# 所以「已解析多少页」只能从 Layout 得到；而 Layout 往往只占全程 1/3，
# 剩下 2/3 是 OCR —— 实测 60 页文档 Layout 8 秒就到 60/60，全程 29 秒。
# 如果只报页数，进度会在 60/60 卡住 20 秒，看着比没进度还糟。
#
# 因此做两层：
#   页数层  done/total      —— 准确的「已解析 x/y 页」，界面主文案
#   粗进度层 percent        —— 按阶段加权，让进度条在整个过程中都在动
#
# 注意 tqdm 用 \r 覆盖同一行，一次读到的一整块里可能挤着几十个片段，
# 必须先按 [\r\n] 拆开再逐段匹配，否则只能看到最后一段。

PARSE_LOG = os.path.join(LOG_DIR, "doclib.parse-server.stderr.log")

_RE_PLAN = re.compile(r"page_count=(\d+),\s*window_size=(\d+)")
_RE_WINDOW = re.compile(
    r"Hybrid processing window (\d+)/(\d+):\s*pages (\d+)-(\d+)/(\d+)")
_RE_FINISHED = re.compile(r"model_list infer finished")

# 一个 tqdm 片段：任务名 + 分子/分母
_RE_TQDM = re.compile(
    r"(Layout Predict|OCR-det|OCR-rec Predict|Table-wireless Predict|"
    r"Table orientation det|OCR-seal):\s*\d+%\|[^|]*\|\s*(\d+)/(\d+)")

# 阶段名 -> (粗进度起点, 终点)。比例取自实测。
#
# 顺序必须按**引擎真实执行顺序**排，否则会出大问题：
# 若把「表格识别」的区间放得比「文字检测/识别」高，表格一跑完就把
# percent 顶到 88%，后面十几秒的 OCR 全被「只前进不后退」压住不动，
# 看起来就是卡在 88% —— 实测踩过（表格在 OCR 之前跑）。
# 实测顺序：版面分析 → 表格识别 → 文字检测 → 文字识别 → 印章 → 生成 Markdown
_STAGE_PCT = {
    "版面分析": (0, 25),
    "表格识别": (25, 40),
    "文字检测": (40, 60),
    "文字识别": (60, 88),
    "印章识别": (88, 94),
    "生成 Markdown": (94, 100),
}


class ProgressTail(threading.Thread):
    """盯解析引擎的日志，翻译成「已解析多少页 + 粗进度百分比」。

    on_progress(info) 收到一个 dict：
        done / total    已解析页数 / 总页数（未知时都是 0）
        percent         0-100 的粗进度
        phase           当前阶段名，如 "文字识别"
        sub_done/sub_total  当前阶段内部的计数（如 1182/1430）
        elapsed         已用秒数

    即使日志一动不动也按 interval 回调（心跳），
    界面上秒数还在跳就说明没卡死——这是要进度的人最关心的。
    """

    def __init__(self, on_progress, path=None, interval=0.4):
        super().__init__(daemon=True)
        self.on_progress = on_progress
        self.path = path or PARSE_LOG
        self.interval = interval
        # 注意别叫 _stop：会遮住 threading.Thread._stop()，join() 时炸 TypeError
        self._stop_evt = threading.Event()

        self.total = 0          # 总页数
        self.done = 0           # 已处理页
        self.win_start = 1      # 当前窗口起始页（1 基）
        self.phase = "排队"
        self.sub_done = 0
        self.sub_total = 0
        self._sub_best = 0      # 本阶段内见过的最大分子（防跨窗口重置倒退）
        self._pct = 0.0
        self._offset = 0
        self._buf = ""
        self._t0 = time.time()

    # ---- 对外
    def stop(self):
        self._stop_evt.set()

    def snapshot(self):
        return {
            "done": self.done,
            "total": self.total,
            "percent": int(round(self._pct)),
            "phase": self.phase,
            "sub_done": self.sub_done,
            "sub_total": self.sub_total,
            "elapsed": time.time() - self._t0,
        }

    # ---- 内部
    def _read_new(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return ""
        if size < self._offset:     # 日志被截断或轮转，从头来
            self._offset = 0
            self._buf = ""
        if size <= self._offset:
            return ""
        try:
            with open(self.path, "rb") as f:
                f.seek(self._offset)
                chunk = f.read(size - self._offset)
                self._offset = f.tell()
        except OSError:
            return ""
        return chunk.decode("utf-8", "replace")

    def _set_stage(self, name):
        if name != self.phase:
            self.phase = name
            self._sub_best = 0      # 换阶段了，阶段内计数重新算

    def _bump_pct(self, value):
        # 只前进不后退。多窗口时 tqdm 会重置，倒着走比不动更让人慌。
        if value > self._pct:
            self._pct = min(value, 99.0)

    def _feed(self, text):
        """把新文本按 \r/\n 切成片段，逐段提取进度"""
        self._buf += text
        pieces = re.split(r"[\r\n]", self._buf)
        self._buf = pieces.pop() or ""      # 最后一段可能没写完，留着
        for seg in pieces:
            seg = seg.strip()
            if not seg:
                continue

            if _RE_PLAN.search(seg):
                m = _RE_PLAN.search(seg)
                self.total = int(m.group(1))
                continue

            m = _RE_WINDOW.search(seg)
            if m:
                self.win_start = int(m.group(3))
                self.total = int(m.group(5))
                self._set_stage("版面分析")
                continue

            if _RE_FINISHED.search(seg):
                self._set_stage("生成 Markdown")
                self._bump_pct(_STAGE_PCT["生成 Markdown"][0])
                continue

            m = _RE_TQDM.search(seg)
            if m:
                task, k, n = m.group(1), int(m.group(2)), int(m.group(3))
                if task == "Layout Predict":
                    # 唯一分母是页数的一条：换算成全局页号
                    self._set_stage("版面分析")
                    if n > 0:
                        new = self.win_start - 1 + k
                        if new > self.done:
                            self.done = new
                    self.sub_done, self.sub_total = self.done, self.total
                else:
                    name = {"OCR-det": "文字检测",
                            "OCR-rec Predict": "文字识别",
                            "Table-wireless Predict": "表格识别",
                            "Table orientation det": "表格识别",
                            "OCR-seal": "印章识别"}.get(task, "文字识别")
                    self._set_stage(name)
                    if n > 0 and k > self._sub_best:
                        self._sub_best = k
                    self.sub_done, self.sub_total = self._sub_best, n

                lo, hi = _STAGE_PCT.get(self.phase, (0, 25))
                if self.sub_total > 0:
                    frac = min(self.sub_done / self.sub_total, 1.0)
                    self._bump_pct(lo + (hi - lo) * frac)

    def run(self):
        # 从当前末尾开始读，不要把上一轮解析的历史算进来
        try:
            self._offset = os.path.getsize(self.path)
        except OSError:
            self._offset = 0

        last_emit = 0.0
        while not self._stop_evt.is_set():
            self._feed(self._read_new())

            now = time.time()
            if now - last_emit >= self.interval:
                last_emit = now
                try:
                    self.on_progress(self.snapshot())
                except Exception:  # 兜底：非关键失败忽略
                    pass
            self._stop_evt.wait(0.1)


TIER_LABELS = {"basic": "基础（快）", "standard": "精细（慢）"}


def tier_label(tier) -> str:
    """解析档位的中文显示名：日志/界面统一说人话，不直接露 basic/standard。"""
    key = str(tier or "").strip().lower()
    return TIER_LABELS.get(key, str(tier))


def parse_file(src, out_md=None, tier="basic", log=print,
               cancel=None, wait=1800, progress=None, force=False):
    """解析单个文件为 Markdown，日志实时回传。

    返回 (ok, 说明)。cancel 是一个 threading.Event，置位则中断。

    B1-2 强化：
      · 独立看门狗轮询取消/超时（子进程无输出时也能及时掐断），
        终止整棵自有进程树并等待退出，不再只 kill 直接子进程；
      · 结果必须满足「退出码 == 0」且「本次新产物存在」才算成功——
        旧 out_md 还在也不会把失败当成功；新产物先写唯一临时文件，
        成功后再原子替换到 out_md，失败/取消/超时不会留下半截稿。
    """
    if not os.path.exists(src):
        log("文件不存在：" + src)
        return False, "文件不存在"
    if not mineru_ready():
        log("找不到 MinerU 运行时：" + (MINERU_EXE or MINERU_PY or MINERU_ENV))
        return False, "找不到 MinerU 运行时"

    out_md = out_md or default_out_path(src)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(out_md)), exist_ok=True)
    except OSError:
        pass

    # 引擎必须已就绪：parse 不会自己拉起服务（实测会直接报「服务未运行」）
    if not state(detail=False)["running"]:
        log("引擎未运行，先启动 ...")
        if not start(log):
            return False, "引擎启动失败，无法解析"

    base_md, ext_md = os.path.splitext(out_md)
    tmp_out = "%s.parsing-%d-%d%s" % (base_md, os.getpid(),
                                      int(time.time() * 1000), ext_md or ".md")

    def _drop_tmp():
        try:
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
        except OSError:
            pass

    args = _mineru_argv("parse", src, "--tier", tier)
    # --pages 只对 PDF 有效。图片传了会直接报
    # 「Page range is only supported for PDF files」然后什么都不输出。
    if src.lower().endswith(".pdf"):
        args += ["--pages", "all"]
    args += ["-o", tmp_out, "--wait", str(wait)]
    if force:
        args.append("--force")      # 忽略缓存重跑（换档位对比结果时用）
    log(f"开始解析：{os.path.basename(src)}（档位 {tier_label(tier)}）")

    t0 = time.time()
    proc = None
    tail = []          # 保留最近几行原始输出，失败时好排查
    watcher = None
    # 进度监视器放在引擎就绪之后再起，这样它的计时就是纯解析耗时，
    # 不会把前面 9 秒的引擎启动算进去。
    if progress is not None:
        watcher = ProgressTail(progress)
        watcher.start()
    stop_reason = ""
    try:
        proc = _popen_stream(args)
        lines_q: "queue.Queue" = queue.Queue()

        def _pump(stream, sink=lines_q):
            try:
                for raw_line in iter(stream.readline, ""):
                    sink.put(raw_line)
            except Exception:  # 兜底：非关键失败忽略
                pass
            finally:
                sink.put(None)

        threading.Thread(target=_pump, args=(proc.stdout,), daemon=True).start()
        deadline = t0 + wait + 120        # 给 CLI 自己 wait 之外再留余量
        while True:
            # 看门狗：即使子进程长时间没有任何输出，取消/超时也立即生效
            if cancel is not None and cancel.is_set():
                stop_reason = "已取消"
                log("已请求取消，正在终止 ...")
                _kill(proc.pid)
                break
            if time.time() > deadline:
                stop_reason = "解析超时"
                log("解析超时，正在终止 ...")
                _kill(proc.pid)
                break
            try:
                raw = lines_q.get(timeout=0.2)
            except queue.Empty:
                if proc.poll() is not None:
                    try:
                        raw = lines_q.get(timeout=0.5)
                    except queue.Empty:
                        break
                else:
                    continue
            if raw is None:
                break
            line = raw.rstrip()
            if not line:
                continue
            tail.append(line)
            if len(tail) > 12:
                tail.pop(0)
            # 进度类输出才转发，避免把乱码框线塞满面板
            if any(k in line for k in ("已写入", "错误", "Error", "error",
                                       "失败", "warning", "警告", "解析")):
                log(line.strip())
        if stop_reason:
            try:
                proc.wait(timeout=10)
            except Exception:  # 兜底：异常降级，继续后续流程
                try:
                    _kill(proc.pid)
                except Exception:  # 兜底：非关键失败忽略
                    pass
            _drop_tmp()
            return False, stop_reason
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            log("解析进程未在预期内退出，正在终止 ...")
            _kill(proc.pid)
            try:
                proc.wait(timeout=10)
            except Exception:  # 兜底：非关键失败忽略
                pass
            _drop_tmp()
            return False, "解析超时"
    except Exception as exc:
        log("解析异常：" + repr(exc))
        if proc is not None:
            try:
                _kill(proc.pid)
                proc.wait(timeout=10)
            except Exception:  # 兜底：非关键失败忽略
                pass
        _drop_tmp()
        return False, "解析异常"
    finally:
        if watcher is not None:
            try:
                watcher.stop()
            except Exception:  # 兜底：非关键失败忽略
                pass
        if proc is not None and proc.stdout:
            try:
                proc.stdout.close()
            except Exception:  # 兜底：非关键失败忽略
                pass

    cost = time.time() - t0
    # 成功判定只看本次进程与本次产物：退出码必须为 0，且唯一临时输出存在
    if proc.returncode != 0:
        detail = next((ln for ln in reversed(tail)
                       if "错误" in ln or "Error" in ln or "error" in ln), "")
        if detail:
            log("原因：" + detail.strip())
        log(f"解析失败（退出码 {proc.returncode}）")
        _drop_tmp()
        return False, "解析失败"
    if not os.path.isfile(tmp_out):
        log("解析结束但没找到输出文件")
        _drop_tmp()
        return False, "无输出"
    try:
        os.replace(tmp_out, out_md)
    except OSError as exc:
        log("解析产物写入失败：%r" % (exc,))
        _drop_tmp()
        return False, "写入失败"

    try:
        size = os.path.getsize(out_md)
        chars = 0
        with open(out_md, "r", encoding="utf-8", errors="replace") as f:
            chars = len(f.read())
        log(f"完成：{os.path.basename(out_md)}"
            f"（{chars} 字 / {size//1024 or 1} KB，耗时 {cost:.1f} 秒）")
    except OSError:
        pass
    return True, f"{cost:.1f}s"
