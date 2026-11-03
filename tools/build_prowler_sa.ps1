$ErrorActionPreference = 'Stop'
$src = 'D:\Tools\MHGUmod\_plugin_sa'
$dst = 'C:\Users\qingl\AppData\Local\mhgu-prowler-sa-build'
if (Test-Path -LiteralPath $dst) { Remove-Item -LiteralPath $dst -Recurse -Force }
New-Item -ItemType Directory -Path $dst | Out-Null
Copy-Item -Path (Join-Path $src '*') -Destination $dst -Recurse -Force -Exclude 'target'
$env:PATH = 'C:\Users\qingl\.cargo\bin;C:\Users\qingl\AppData\Local\mhgu-toolchain\mingw64\bin;' + $env:PATH
$env:RUSTUP_TOOLCHAIN = 'nightly-x86_64-pc-windows-gnu'
Push-Location $dst
try { cargo forge build --release; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }
finally { Pop-Location }
