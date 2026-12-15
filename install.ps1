<#
.SYNOPSIS
    MinerU 工具箱一键安装脚本（Windows / PowerShell）

.DESCRIPTION
    把「clone 下来只有代码」的仓库补齐成能跑的状态：
      1. 检查 Python 3.11
      2. 建两个 venv：env/（MinerU 主环境）、pii-env/（DeTars 模型环境）
      3. pip 装依赖（requirements-env.txt / requirements-pii.txt）
      4. 下载模型（MinerU 2GB + DeTars 954MB）到 home/models 与 models/detars-pii
      5. 写 home/config.yaml（修正 base_dir 为本机路径）
      6. 建桌面快捷方式「MinerU 工具箱」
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

# ---------------------------------------------------------------- 1. Python 3.11
Say "检查 Python 3.11 ..."
$py = $null
$pyExe = $null
$pyPre = @()
foreach ($cand in @("py -3.11", "python", "py")) {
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
    Die "没找到 Python 3.11。请安装 python.org 的 Python 3.11.x（勾选 Add to PATH），再重跑本脚本。"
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

Say "升级 pip ..."
& $envPy -m pip install --upgrade pip -q
& $piiPy -m pip install --upgrade pip -q

Say "安装 env 依赖（约 5-10 分钟，含 mineru）..."
& $envPy -m pip install -r (Join-Path $ROOT "requirements-env.txt")
if ($LASTEXITCODE -ne 0) { Die "env 依赖安装失败" }

Say "安装 pii-env 依赖（约 2 分钟）..."
& $piiPy -m pip install -r (Join-Path $ROOT "requirements-pii.txt")
if ($LASTEXITCODE -ne 0) { Die "pii-env 依赖安装失败" }

# ---------------------------------------------------------------- 4. 模型
$mineruHome = Join-Path $ROOT "home"
$mineruModels = Join-Path $mineruHome "models"
$detarsModel = Join-Path $ROOT "models\detars-pii"
New-Item -ItemType Directory -Force -Path $mineruModels | Out-Null
New-Item -ItemType Directory -Force -Path $detarsModel | Out-Null

# 4a. MinerU 模型（约 2GB）
if ($SkipModels -or (Test-Path (Join-Path $mineruModels "MinerU-4_models_onnx\.mineru_files.json"))) {
    Say "MinerU 模型已存在，跳过下载"
} else {
    Say "下载 MinerU 模型（约 2GB，首次较久）..."
    $dl = Join-Path $ROOT "env\Scripts\mineru-models-download.exe"
    $env:MINERU_HOME = $mineruHome
    & $dl --tier basic --source $Source
    if ($LASTEXITCODE -ne 0) {
        Die "MinerU 模型下载失败。可重试，或手动运行：`"$dl --tier basic --source huggingface`""
    }
}

# 4b. DeTars-PII 模型（约 954MB）
if ($SkipModels -or (Test-Path (Join-Path $detarsModel "encoder.onnx.data"))) {
    Say "DeTars 模型已存在，跳过下载"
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
if ($LASTEXITCODE -ne 0) { Say "快捷方式创建失败（不影响使用，可手动双击 MinerU工具箱.bat）" }

# ---------------------------------------------------------------- 7. 自检
Say "运行自检 ..."
& $envPy (Join-Path $ROOT "selfcheck.py")
if ($LASTEXITCODE -ne 0) {
    Write-Host "[install] 自检未全绿 —— 请看上面 ❌ 项" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "[install] 完成。双击桌面「MinerU 工具箱」即可启动。" -ForegroundColor Green
