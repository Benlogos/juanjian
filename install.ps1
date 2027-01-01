<#
.SYNOPSIS
    卷见一键安装脚本（Windows / PowerShell）

.DESCRIPTION
    把「clone 下来只有代码」的仓库补齐成能跑的状态：
      1. 检查 Python 3.11
      2. 建两个 venv：env/（MinerU 主环境）、pii-env/（DeTars 模型环境）
      3. pip 装依赖（requirements-env.txt / requirements-pii.txt）
      4. 下载模型（MinerU 2GB + DeTars 954MB）到 home/models 与 models/detars-pii
      5. 写 home/config.yaml（修正 base_dir 为本机路径）
      6. 建桌面快捷方式「卷见」
      7. 跑 selfcheck.py 自检

.PARAMETER SkipModels
    跳过模型下载（已下过 / 离线环境）

.PARAMETER Source
    模型来源：auto / huggingface / modelscope（传给 mineru-models-download）

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File install.ps1
#>
param(
    [switch]$SkipModels,
    [string]$Source = "auto"
)

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ROOT

function Say($msg) { Write-Host "[install] $msg" }
function Die($msg) { Write-Host "[install][错误] $msg" -ForegroundColor Red; exit 1 }

Say "安装目录: $ROOT"
# 中文/非 ASCII 路径：DeTars 的 SentencePiece 层打不开模型文件（已做运行时
# 复制兜底，但最稳的是装到纯 ASCII 目录）。给出明确提示，不阻断安装。
$hasNonAscii = $false
foreach ($ch in $ROOT.ToCharArray()) { if ([int]$ch -ge 128) { $hasNonAscii = $true; break } }
if ($hasNonAscii) {
    Write-Host "[install][提示] 安装路径含中文/非 ASCII 字符：" -ForegroundColor Yellow
    Write-Host "               $ROOT" -ForegroundColor Yellow
    Write-Host "               推荐改用纯 ASCII 目录（如 C:\MinerU 或 C:\juanjian），" -ForegroundColor Yellow
    Write-Host "               否则脱敏「模型辅助」会在加载时自动把模型复制到 %LOCALAPPDATA%\mineru-detars-model 才能用。" -ForegroundColor Yellow
}

# ---------------------------------------------------------------- 1. Python 3.11
Say "检查 Python 3.11 ..."
$pyExe = $null
$pyPre = @()
$pyCands = @("py -3.11", "python3.11", "python", "py")
# 也查常见安装位置（PATH 没加、或装了多个版本时 py 指向别的版本）
$pyPathCands = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
    (Join-Path $env:ProgramFiles "Python311\python.exe"),
    (Join-Path $env:ProgramFiles "Python311-64\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311-64\python.exe")
)
foreach ($p in $pyPathCands) { if ($p -and (Test-Path $p)) { $pyCands += $p } }
foreach ($cand in $pyCands) {
    $parts = $cand -split " "
    $exe = $parts[0]
    $pre = @()
    if ($parts.Length -gt 1) { $pre = @($parts[1..($parts.Length - 1)]) }
    try {
        $out = & $exe @pre -c "import sys; print(sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and ("$out" -match "3, 11")) { $pyExe = $exe; $pyPre = $pre; break }
    } catch { }
}
if (-not $pyExe) {
    Die "没找到 Python 3.11。安装后再重跑本脚本：`n          - winget install -e --id Python.Python.3.11   （推荐）`n          - 或 python.org 下 3.11.x（勾 Add to PATH）`n          - 或 uv python install 3.11 后把该 python.exe 目录加进 PATH"
}
Say "使用 $pyExe $pyPre"

# ---------------------------------------------------------------- 2. 两个 venv
foreach ($venv in @("env", "pii-env")) {
    $vpy = Join-Path $ROOT "$venv\Scripts\python.exe"
    if (Test-Path $vpy) {
        Say "$venv 已存在，跳过创建"
    } else {
        Say "创建 $venv ..."
        & $pyExe @pyPre -m venv (Join-Path $ROOT $venv)
        if ($LASTEXITCODE -ne 0) { Die "创建 $venv 失败" }
    }
}

# ---------------------------------------------------------------- 3. 依赖
$envPy = Join-Path $ROOT "env\Scripts\python.exe"
$piiPy = Join-Path $ROOT "pii-env\Scripts\python.exe"

# 不再无约束 `pip install --upgrade pip`：venv 自带 pip 足够装本清单；避免升级拉入未验证版本
# （在线安装用 requirements-*.txt 列出的直接依赖，走下面多镜像重试；完整传递依赖 + hash 见
#  requirements-*.lock.txt，复现安装用 `pip install --require-hashes -r requirements-*-lock.txt`，
#  见 docs/dependency-policy.md）
Say "使用 venv 自带 pip（不做无约束升级）"
& $envPy -m pip --version | Out-Host

# pip 装依赖是整个安装里最看网络的一段：
#   · 默认源（pypi.org）在国内常常慢到超时；
#   · jieba 这类只有源码包（sdist）的依赖还要现场构建 wheel，构建隔离会再临时
#     去下 setuptools —— 网络一抖就报 "Failed to build installable wheels ... jieba"。
# 所以：同一份清单按「默认源 → 清华镜像 → 阿里云镜像」依次重试；
# 已装好的包 pip 会自动跳过（幂等），重跑不会白下。
$PipSources = @(
    @{ name = "默认源";   args = @() },
    @{ name = "清华镜像"; args = @("-i", "https://pypi.tuna.tsinghua.edu.cn/simple") },
    @{ name = "阿里云镜像"; args = @("-i", "https://mirrors.aliyun.com/pypi/simple/") }
)

function Install-Reqs($py, $reqFile, $label) {
    $n = 0
    foreach ($src in $PipSources) {
        $n += 1
        $extra = @("--timeout", "60", "--retries", "3", "--prefer-binary") + $src.args
        Say "[$label] 安装依赖 第 $n/$($PipSources.Count) 次（$($src.name)）..."
        & $py -m pip install -r $reqFile @extra | Out-Host
        if ($LASTEXITCODE -eq 0) { return $true }
        Say "[$label] $($src.name) 失败（退出码 $LASTEXITCODE），换源重试 ..."
    }
    return $false
}

Say "安装 env 依赖（约 5-10 分钟，含 mineru）..."
if (-not (Install-Reqs $envPy (Join-Path $ROOT "requirements-env.txt") "env")) {
    Die "env 依赖安装失败（已换 3 个源各试一次）。多半是网络问题：直接重跑本脚本即可（已装的会跳过）。仍失败时可先设 `$env:PIP_INDEX_URL='https://pypi.tuna.tsinghua.edu.cn/simple' 再重跑。"
}

Say "安装 pii-env 依赖（约 2 分钟）..."
if (-not (Install-Reqs $piiPy (Join-Path $ROOT "requirements-pii.txt") "pii-env")) {
    Die "pii-env 依赖安装失败（已换 3 个源各试一次）。直接重跑本脚本即可。"
}

# ---------------------------------------------------------------- 4. 模型
$mineruHome = Join-Path $ROOT "home"
$mineruModels = Join-Path $mineruHome "models"
$detarsModel = Join-Path $ROOT "models\detars-pii"
New-Item -ItemType Directory -Force -Path $mineruModels | Out-Null
New-Item -ItemType Directory -Force -Path $detarsModel | Out-Null

# home 目录权限：MinerU 的凭据保护要求 home 只能「本人 / SYSTEM / Administrators」可写。
# 装在工作区/共享目录（如某某\default-workspace\...）下时会继承 Authenticated Users 可写，
# 结果 mineru server 一启动就 PermissionError（界面卡在「等待引擎加载模型」）。
# 离线安装器 tools/install_offline.py 一直有这一步，这里补上（运行时启动前还会再兜底一次）。
try {
    $u = "$env:USERDOMAIN\$env:USERNAME"
    & icacls $mineruHome /inheritance:r | Out-Null
    & icacls $mineruHome /grant:r "${u}:(OI)(CI)F" "NT AUTHORITY\SYSTEM:(OI)(CI)F" "BUILTIN\Administrators:(OI)(CI)F" | Out-Null
    Say "已收紧 home 目录权限（仅本人 / SYSTEM / 管理员可写）"
} catch {
    Say "收紧 home 权限失败（继续安装；点启动引擎时还会再自动修一次）"
}

# 缓存目录指到项目内（默认是 %USERPROFILE%\.cache —— 受限账号/沙箱里写不进去，
# 模型下载会报 WinError 5，见测试报告 L2）。
$cacheDir = Join-Path $ROOT "home\cache"
New-Item -ItemType Directory -Force -Path $cacheDir | Out-Null
$env:MODELSCOPE_CACHE = $cacheDir
$env:HF_HOME = $cacheDir
$env:HF_HUB_CACHE = (Join-Path $cacheDir "hub")

# 4a. MinerU 模型（约 2GB）
if ($SkipModels -or (Test-Path (Join-Path $mineruModels "MinerU-4.5_models_onnx\Layout\PP-DocLayoutV4\inference.onnx"))) {
    Say "MinerU 模型已存在，跳过下载"
} else {
    Say "下载 MinerU 模型（约 2GB，首次较久）..."
    $dl = Join-Path $ROOT "env\Scripts\mineru-models-download.exe"
    $env:MINERU_HOME = $mineruHome
    & $dl --tier standard --source $Source
    if ($LASTEXITCODE -ne 0) {
        Die "MinerU 模型下载失败。可重试，或手动运行：`"$dl --tier standard --source huggingface`""
    }
}

# 4b. DeTars-PII 模型（约 954MB）
# 完整性用 _FILES 全量检查（不是只看 encoder.onnx.data —— 下载半途失败后
# 那几个大文件已经在，单看 marker 会误判齐全，见 v0.1 独立测试报告 M1）。
& $piiPy (Join-Path $ROOT "make_pii_model.py") $detarsModel --check | Out-Null
$piiCheckRc = $LASTEXITCODE
if ($SkipModels -or $piiCheckRc -eq 0) {
    if ($piiCheckRc -eq 0) { Say "DeTars 模型已齐全，跳过下载" }
    else { Say "DeTars 模型跳过下载（-SkipModels）" }
} else {
    Say "下载 DeTars-PII 模型（约 954MB）..."
    & $piiPy (Join-Path $ROOT "make_pii_model.py") $detarsModel
    if ($LASTEXITCODE -ne 0) { Die "DeTars 模型下载失败" }
}

# ---------------------------------------------------------------- 5. config.yaml
$cfg = Join-Path $mineruHome "config.yaml"
$modelsPath = $mineruModels -replace '\\', '/'
if (Test-Path $cfg) {
    Say "home/config.yaml 已存在，更新 model.base_dir ..."
} else {
    Say "写 home/config.yaml ..."
}
# token: MinerU 首次 server start 会自动生成并写回; 这里只补 base_dir
$cfgText = "model:`n  base_dir: $modelsPath`n  onnx_device: gpu`n"
if (-not (Test-Path $cfg)) {
    Set-Content -Path $cfg -Value $cfgText -Encoding UTF8
} else {
    $old = Get-Content $cfg -Raw -Encoding UTF8
    if ($old -match "(?m)^\s*base_dir:") {
        $old = $old -replace "(?m)^\s*base_dir:.*$", "  base_dir: $modelsPath"
    } elseif ($old -match "(?m)^model:") {
        $old = $old -replace "(?m)^model:\s*$", "model:`n  base_dir: $modelsPath"
    } else {
        $old = $old.TrimEnd() + "`nmodel:`n  base_dir: $modelsPath`n"
    }
    Set-Content -Path $cfg -Value $old -Encoding UTF8
}

# ---------------------------------------------------------------- 6. 桌面快捷方式
Say "创建桌面快捷方式 ..."
& $envPy (Join-Path $ROOT "make_shortcut.py")
if ($LASTEXITCODE -ne 0) { Say "快捷方式创建失败（不影响使用，可手动双击 卷见.bat）" }

# ---------------------------------------------------------------- 7. 自检
Say "运行自检 ..."
& $envPy (Join-Path $ROOT "selfcheck.py")
$selfRc = $LASTEXITCODE
if ($selfRc -ne 0) {
    Write-Host "[install] 自检未全绿 —— 请看上面 [!!] 项，修完再重跑 selfcheck.py" -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "[install] 完成。双击桌面「卷见」即可启动。" -ForegroundColor Green
