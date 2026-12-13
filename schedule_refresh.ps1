$ErrorActionPreference = 'Stop'
$repo = 'D:\bussiness_labs_consultant'
$python = Join-Path $repo '.venv312\Scripts\python.exe'
$logDir = Join-Path $repo 'logs'
$log = Join-Path $logDir 'task1-refresh.log'

New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$started = Get-Date
Add-Content -LiteralPath $log -Value ("START {0:o} refresh --go --all --max-articles 2000" -f $started)
Push-Location -LiteralPath $repo
try {
    & $python 'bulk_pipeline.py' 'refresh' '--go' '--all' '--max-articles' '2000' *>> $log
    $code = $LASTEXITCODE
    Add-Content -LiteralPath $log -Value ("END {0:o} exit_code={1}" -f (Get-Date), $code)
    exit $code
}
catch {
    Add-Content -LiteralPath $log -Value ("ERROR {0:o} {1}" -f (Get-Date), $_.Exception.Message)
    exit 1
}
finally {
    Pop-Location
}
