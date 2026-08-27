# Launch Edge through the FDA mitmproxy so GET /api/profile is captured.
# <-loopback> forces 127.0.0.1 through the proxy (Edge bypasses localhost by default).
#
# Prerequisites:
#   1. Mock API on :8000
#   2. Vite on :5173
#   3. FDA watching on :8080  (fda desktop -> Start watching, or fda monitor)

$ErrorActionPreference = "Stop"
$proxyHost = "127.0.0.1"
$proxyPort = 8080
$appUrl = "http://127.0.0.1:5173"
$maxWaitSeconds = 45

function Test-PortListening([int]$Port) {
  try {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
      Select-Object -First 1
    return $null -ne $conn
  } catch {
    return $false
  }
}

$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
if (!(Test-Path $edge)) {
  $edge = "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
}
if (!(Test-Path $edge)) {
  Write-Error "Microsoft Edge not found."
  exit 1
}

if (-not (Test-PortListening -Port 5173)) {
  Write-Host ""
  Write-Host "Vite is not running on http://127.0.0.1:5173"
  Write-Host "In another terminal:"
  Write-Host '  cd .\examples\react_demo_app'
  Write-Host '  npm run dev -- --host 127.0.0.1 --port 5173'
  Write-Host ""
  exit 1
}

if (-not (Test-PortListening -Port $proxyPort)) {
  Write-Host ""
  Write-Host "FDA proxy is not listening on ${proxyHost}:${proxyPort}."
  Write-Host "That is why Edge shows 'You're not connected' / proxy errors."
  Write-Host ""
  Write-Host "Fix:"
  Write-Host '  1. Run:  fda desktop --config ".\examples\react_demo_app\.fda\config.json"'
  Write-Host "  2. Click Start watching (or wait for auto-start) until status is Watching: On"
  Write-Host "  3. Run this script again"
  Write-Host ""
  Write-Host "Waiting up to $maxWaitSeconds seconds for the proxy..."
  $deadline = (Get-Date).AddSeconds($maxWaitSeconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-PortListening -Port $proxyPort) { break }
    Start-Sleep -Seconds 1
    Write-Host -NoNewline "."
  }
  Write-Host ""
  if (-not (Test-PortListening -Port $proxyPort)) {
    Write-Host "Still no proxy on port $proxyPort. Start watching in the desktop app, then retry."
    exit 1
  }
  Write-Host "Proxy is up."
}

Start-Process $edge -ArgumentList @(
  "--user-data-dir=$env:TEMP\fda-edge-profile",
  "--proxy-server=http://${proxyHost}:${proxyPort}",
  "--proxy-bypass-list=<-loopback>",
  $appUrl
)
Write-Host "Opened Edge via proxy ${proxyHost}:${proxyPort} -> $appUrl"
Write-Host "Ignore any MSN/certificate warnings; stay on the Vite page."
