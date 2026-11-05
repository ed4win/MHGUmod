# 编译博猫插件（INI 可配版）NRO。
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File _plugin_sa_ini\build_sa_ini.ps1
#
# 可用环境变量覆盖：
#   MHGU_NRO_STAGING   staging 目录   默认 %LOCALAPPDATA%\mhgu-sa-ini-build
#   MHGU_CARGO_BIN     cargo 所在目录 默认 %USERPROFILE%\.cargo\bin
#   MHGU_RUST_TOOLCHAIN              默认 nightly-x86_64-pc-windows-gnu
#
# 产物：<staging>\prowler_sa.nro
$ErrorActionPreference = 'Stop'

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$dst = if ($env:MHGU_NRO_STAGING) { $env:MHGU_NRO_STAGING } else { Join-Path $env:LOCALAPPDATA 'mhgu-sa-ini-build' }
$cargoBin = if ($env:MHGU_CARGO_BIN) { $env:MHGU_CARGO_BIN } else { Join-Path $env:USERPROFILE '.cargo\bin' }
$toolchain = if ($env:MHGU_RUST_TOOLCHAIN) { $env:MHGU_RUST_TOOLCHAIN } else { 'nightly-x86_64-pc-windows-gnu' }

if (-not (Test-Path -LiteralPath (Join-Path $here 'src\lib.rs'))) {
    throw "plugin source not found under $here"
}
if (Test-Path -LiteralPath $dst) {
    foreach ($item in Get-ChildItem -LiteralPath $dst -Force) {
        if ($item.Name -ne 'target') {
            Remove-Item -LiteralPath $item.FullName -Recurse -Force
        }
    }
} else {
    New-Item -ItemType Directory -Path $dst | Out-Null
}
Copy-Item -Path (Join-Path $here '*') -Destination $dst -Recurse -Force -Exclude 'target'

$env:PATH = "$cargoBin;" + $env:PATH
$env:RUSTUP_TOOLCHAIN = $toolchain
Push-Location $dst
try {
    cargo forge build --release
    if ($LASTEXITCODE -ne 0) { throw "cargo forge build failed" }
}
finally { Pop-Location }

$nro = Join-Path $dst 'prowler_sa.nro'
if (-not (Test-Path -LiteralPath $nro)) { throw "NRO not produced: $nro" }
$hash = (Get-FileHash $nro -Algorithm SHA256).Hash.ToLower()
Write-Output ("prowler_sa.nro  {0} B  sha256={1}" -f (Get-Item $nro).Length, $hash)
