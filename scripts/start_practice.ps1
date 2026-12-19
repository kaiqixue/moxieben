$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
$logs = Join-Path $project 'outputs\practice-workspace-20261203'
$listener = Get-NetTCPConnection -State Listen -LocalPort 5045 -ErrorAction SilentlyContinue
if ($listener) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener[0].OwningProcess)"
    if ($process.CommandLine -notmatch 'scripts[\\/]practice_server.py.*--live') {
        throw '5045 端口被其他服务占用，未停止该进程。请先核对，避免打开模拟版。'
    }
} else {
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
    Start-Process -FilePath $python -ArgumentList @('-u','scripts/practice_server.py','--live','--port','5045') -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'live-server.stdout.log') -RedirectStandardError (Join-Path $logs 'live-server.stderr.log') | Out-Null
}
for ($attempt=0; $attempt -lt 400; $attempt++) {
    try {
        $response = Invoke-WebRequest 'http://127.0.0.1:5045/teacher/login?next=/practice' -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            Start-Process 'http://127.0.0.1:5045/teacher/login?next=/practice'
            exit 0
        }
    } catch {}
    Start-Sleep -Milliseconds 300
}
throw '工作台启动未完成，请检查数据目录及备份磁盘空间，查看 outputs/practice-workspace-20261203/live-server.stderr.log。'
