# Launch Edge through the FDA mitmproxy so GET /api/profile is captured.
# <-loopback> forces 127.0.0.1 through the proxy (Edge bypasses localhost by default).
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
if (!(Test-Path $edge)) {
  $edge = "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
}
if (!(Test-Path $edge)) {
  Write-Error "Microsoft Edge not found."
  exit 1
}

Start-Process $edge -ArgumentList @(
  "--user-data-dir=$env:TEMP\fda-edge-profile",
  "--proxy-server=http://127.0.0.1:8080",
  "--proxy-bypass-list=<-loopback>",
  "http://127.0.0.1:5173"
)
Write-Host "Opened Edge via proxy 127.0.0.1:8080 -> http://127.0.0.1:5173"
Write-Host "Ignore any MSN/certificate warnings; stay on the Vite page."
Write-Host "If Vite is on 5174 instead, open that URL in this same Edge window."
