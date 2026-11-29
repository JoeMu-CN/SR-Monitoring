param(
    [string[]]$VitestArgs = @()
)

# 前端发布门禁：typecheck + 全量单元测试。
# 镜像构建只负责产出可运行产物（tsc + vite build），测试由本脚本显式执行，
# 避免与改动无关的偶发用例失败阻断镜像构建。

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$frontendRoot = Join-Path $repoRoot "frontend"

Push-Location $frontendRoot
try {
    & npm run typecheck
    if ($LASTEXITCODE -ne 0) { throw "typecheck 失败。" }

    if ($VitestArgs.Count -gt 0) {
        & npm run test:unit -- @VitestArgs
    }
    else {
        & npm run test:unit
    }
    if ($LASTEXITCODE -ne 0) { throw "vitest 失败。" }

    Write-Host "前端门禁通过：typecheck + vitest。" -ForegroundColor Green
}
finally {
    Pop-Location
}
