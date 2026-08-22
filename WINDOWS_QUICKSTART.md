# Windows Quick Start

Use **PowerShell**.

## Required software

1. Python 3.10+ from python.org
2. Node.js current LTS + npm
3. mitmproxy Windows installer (`mitmdump --version` must work)
4. Edge/Chrome development browser

## Install framework

```powershell
cd C:\path\to\frontend_api_change_analyzer_complete
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[all]"
python -m playwright install chromium
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

## Verify included demo

Terminal 1:

```powershell
cd .\examples\react_demo_app
npm install
python .\mock_api.py
```

Terminal 2:

```powershell
cd C:\path\to\frontend_api_change_analyzer_complete\examples\react_demo_app
npm run dev -- --host 127.0.0.1 --port 5173
```

Terminal 3:

```powershell
cd C:\path\to\frontend_api_change_analyzer_complete
.\.venv\Scripts\Activate.ps1
fda init --project ".\examples\react_demo_app" --api-host 127.0.0.1 --proxy-port 8080 --llm-provider mock
fda doctor --config ".\examples\react_demo_app\.fda\config.json"
fda index --config ".\examples\react_demo_app\.fda\config.json"
fda monitor --config ".\examples\react_demo_app\.fda\config.json"
```

Launch a dedicated Edge profile through the analyzer proxy:

```powershell
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
if (!(Test-Path $edge)) { $edge = "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe" }
Start-Process $edge -ArgumentList "--user-data-dir=$env:TEMP\fda-edge-profile","--proxy-server=http://127.0.0.1:8080","--proxy-bypass-list=<-loopback>"
```

Open `http://127.0.0.1:5173`. First load stores the v1 API baseline. Change `examples\react_demo_app\api_version.txt` from `v1` to `v2` and refresh. The analyzer should detect `customerName -> fullName` and start the pipeline.

For full explanation, real-project setup, LLM configuration, HTTPS certificate setup, and troubleshooting, read `README.md`.
