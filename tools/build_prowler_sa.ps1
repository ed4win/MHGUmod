# 编译猎猫插件 NRO。
#
# 用法（在仓库根目录）：
#   pwsh _work/build_prowler_sa.ps1
#
# 可用环境变量覆盖，仓库不再依赖本机绝对路径：
#   MHGU_PLUGIN_SRC    插件源码目录    默认 <repo>/_plugin_sa
#   MHGU_NRO_STAGING   staging 目录    默认 %LOCALAPPDATA%\mhgu-prowler-sa-build
#   MHGU_CARGO_BIN     cargo 所在目录  默认 %USERPROFILE%\.cargo\bin
#   MHGU_MINGW_BIN     mingw64\bin     默认 %LOCALAPPDATA%\mhgu-toolchain\mingw64\bin
#   MHGU_RUST_TOOLCHAIN                默认 nightly-x86_64-pc-windows-gnu
#
# 产物：<staging>/sa_gp.nro
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$src = if ($env:MHGU_PLUGIN_SRC) { $env:MHGU_PLUGIN_SRC } else { Join-Path $repo '_plugin_sa' }
$dst = if ($env:MHGU_NRO_STAGING) { $env:MHGU_NRO_STAGING } else { Join-Path $env:LOCALAPPDATA 'mhgu-prowler-sa-build' }
$cargoBin = if ($env:MHGU_CARGO_BIN) { $env:MHGU_CARGO_BIN } else { Join-Path $env:USERPROFILE '.cargo\bin' }
$mingwBin = if ($env:MHGU_MINGW_BIN) { $env:MHGU_MINGW_BIN } else { Join-Path $env:LOCALAPPDATA 'mhgu-toolchain\mingw64\bin' }
$toolchain = if ($env:MHGU_RUST_TOOLCHAIN) { $env:MHGU_RUST_TOOLCHAIN } else { 'nightly-x86_64-pc-windows-gnu' }

if (-not (Test-Path -LiteralPath (Join-Path $src 'src\lib.rs'))) {
    throw "plugin source not found under $src"
}
if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
New-Item -ItemType Directory -Path $dst | Out-Null
Copy-Item -Path (Join-Path $src '*') -Destination $dst -Recurse -Force -Exclude 'target'

$env:PATH = "$cargoBin;$mingwBin;" + $env:PATH
$env:RUSTUP_TOOLCHAIN = $toolchain
Push-Location $dst
try { cargo forge build --release; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }
finally { Pop-Location }

Get-FileHash (Join-Path $dst 'sa_gp.nro') -Algorithm SHA256 |
    ForEach-Object { "sa_gp.nro sha256=$($_.Hash.ToLower())" }
