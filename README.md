# Frontend API Change Analyzer — Complete MS Research Prototype (Python)

Development-time assistant for **dynamic REST/JSON API schema changes in React JavaScript/JSX frontends**.

The research framework itself is Python. The target frontend is JavaScript/JSX. The assistant stays active during development, keeps a static API-to-code dependency graph current, observes successful GET+JSON API responses at runtime, detects response-schema changes, packages only affected frontend code for an LLM, validates the generated adaptation in an isolated candidate copy, performs hybrid frontend regression evaluation, optionally refines failed patches, and finally presents the patch and evidence to the developer for **Accept / Decline / Manual Review**.

> Important wording: the **frontend application code** calls `fetch(...)`, `axios.get(...)`, a service method, hook, etc. The running browser executes that JavaScript and sends the HTTP request. The Python assistant observes the response as it returns to the development browser through a local development proxy.

## Research workflow implemented

```text
Developer writes/runs React JS frontend
                │
                ├──────────── Static side ──────────────┐
                │                                       │
                │  Python watches .js/.jsx source       │
                │  Tree-sitter AST analysis             │
                │  endpoint → service → hook/state      │
                │  → component/props → JSX field        │
                │                                       │
                └──────────── Runtime side ──────────────┤
                                                        │
frontend JS executes GET request                        │
        ↓                                               │
browser sends request through development proxy         │
        ↓                                               │
GET+JSON response observed                              │
        ↓                                               │
JSON schema extracted + versioned                       │
        ↓                                               │
schema changed? ───────── no → idle                     │
        │ yes                                           │
        ↓                                               │
schema diff (add/remove/rename/move/type/etc.)           │
        ↓                                               │
static + runtime evidence joined ◄───────────────────────┘
        ↓
affected-code localization
        ↓
LLM package:
  old schema + new schema
  old/new payload samples
  schema diff
  endpoint + runtime route
  dependency paths / field usage
  affected snippets + affected file contents
  constraints
        ↓
LLM focused adaptation
        ↓
temporary candidate copy (developer source untouched)
        ↓
static validation
  JS/JSX parse + ESLint + tests + build
        ↓
validation failure? → limited LLM refinement loop
        ↓
HYBRID FRONTEND REGRESSION
  stable baseline vs adapted candidate
  ├─ DOM structure
  ├─ data binding
  ├─ loading state
  ├─ success state
  ├─ empty state
  ├─ error state
  ├─ screenshot/visual diff
  ├─ browser console + page errors
  └─ axe-core accessibility
        ↓
regression detected?
  yes → evidence + supporting LLM reasoning
        → limited LLM refinement
        → validate again
        → regress again
        ↓
final review bundle
        ↓
Developer
   ├─ ACCEPT  → safely copy reviewed candidate files to working tree
   ├─ DECLINE → source stays unchanged
   └─ MANUAL REVIEW
```

The LLM is **not** the regression oracle. DOM/data/state/visual/runtime/accessibility checks generate deterministic evidence. LLM reasoning only summarizes that evidence and suggests a repair during a limited refinement cycle.

## Modules

```text
src/frontend_analyzer/
├── agent.py                    persistent background coordinator
├── cli.py
├── config.py
├── models.py
├── monitor/
│   ├── mitm_addon.py           GET+JSON runtime response capture
│   ├── proxy.py
│   └── processor.py            schema registry/change trigger
├── schema/
│   ├── extractor.py
│   └── diff.py
├── analysis/                   JS/JSX AST static analyzer
├── graph/                      API-to-code dependency graph
├── localization/               changed field → affected code
├── llm/
│   ├── base.py                 model-independent interface
│   ├── providers.py            command/OpenAI/mock providers
│   ├── prompt_builder.py
│   └── parser.py
├── patching/
│   ├── worktree.py             isolated candidate copy + safe accept
│   └── diff.py
├── validation/
│   └── runner.py               JS parse/lint/tests/build
├── regression/
│   ├── server.py               isolated frontend dev servers
│   ├── fixtures.py             controlled success/empty/error mocks
│   ├── snapshot.py             Playwright DOM/screenshots/errors/axe
│   ├── compare.py              hybrid regression evidence
│   └── runner.py
├── workflow/
│   └── orchestrator.py         complete adaptation/refinement pipeline
├── review/
│   └── manager.py              accept / decline
├── desktop/
│   └── app.py                  optional PySide6 tray/reviewer UI
└── storage/
    └── database.py             schema history + run states/decisions
```

## What the UI regression module checks

The regression module is deliberately the largest safety stage. It compares the previous stable UI behavior against the adapted frontend under controlled browser responses.

### 1. DOM comparison

Captures semantic/important elements (headings, buttons, links, inputs, tables, roles, `data-testid`, labels). It flags newly missing critical elements and important elements that become blank.

### 2. Data-binding validation

For changed fields, the evaluator uses the old/new payload and schema mapping. If a value was visibly rendered from an old field in the stable UI and the schema change maps it to a new field/path, the semantic new value must still be present after adaptation. It also flags visible `undefined`, `null`, `NaN`, and `[object Object]` output.

Example:

```text
old API: customerName = "Ali"
new API: fullName = "Ali"

baseline DOM contains "Ali"
adapted DOM must still contain "Ali"
```

### 3. State validation

Browser tests run four controlled states for the affected route/API:

- loading
- success
- empty
- error

Scenario-specific fixtures can be placed in `.fda/fixtures`; otherwise generic payloads are generated.

### 4. Visual regression

Full-page baseline/candidate screenshots are compared with a configurable changed-pixel threshold. A diff image is stored as evidence.

### 5. Runtime monitoring

Playwright records new browser `console.error` messages, page exceptions, rendering/navigation failures, and whether the expected API request was actually observed in the browser test.

### 6. Accessibility

`axe-core` runs inside the rendered page. New accessibility violations are compared against the stable baseline; new serious/critical violations fail the check.

### 7. Supporting LLM reasoning + refinement

When deterministic regression checks fail, their JSON evidence is sent back to the LLM as **feedback**, not as an invitation to judge the UI itself. The LLM can produce a refined focused patch, which goes through validation and all regression checks again. Refinement is capped by configuration.

## Run artifacts

A schema-change run becomes a reproducible research record:

```text
.fda/runs/run-.../
├── runtime_event.json
├── old_schema.json
├── new_schema.json
├── old_payload.json
├── new_payload.json
├── schema_diff.json
├── dependency_graph.json
├── affected_code_package.json
├── llm/
│   └── attempt-N/
│       ├── request.txt
│       ├── raw_response.txt
│       └── response.json
├── validation/
│   └── attempt-N.json
├── regression/
│   └── attempt-N/
│       ├── baseline/
│       │   ├── success/
│       │   ├── loading/
│       │   ├── empty/
│       │   └── error/
│       ├── candidate/
│       ├── diff/
│       └── report.json
├── patch.diff
├── review_bundle.json
└── developer_decision.json     created after Accept/Decline
```

## Monitoring architecture

A normal background Python process cannot read arbitrary HTTPS response bodies from another browser process by magic. The prototype uses **mitmproxy/mitmdump as a local development-only proxy**.

Only successful `GET` responses with JSON content are captured. Configure `allowed_api_hosts` so unrelated browser traffic is ignored. Common secret/token/password fields are redacted before payload samples are persisted.

Use this only for your own development/test applications and traffic.

## Windows prerequisites for this research prototype

This repository is now documented **Windows 10/11 + PowerShell first**. The Python framework is cross-platform, but the commands below are the recommended way to run the MS prototype on Windows.

### A. Machine/software prerequisites

Required for the complete workflow:

| Requirement | Why it is needed | Check after install |
|---|---|---|
| **Windows 10/11 64-bit** | Development machine for the desktop/background assistant | `winver` |
| **Python 3.10+** from python.org | Analyzer, schema monitor, graph, LLM orchestration, Playwright regression, desktop app | `py --version` |
| **Node.js current LTS + npm** | Runs/validates the React JavaScript target project | `node --version`, `npm --version` |
| **mitmproxy Windows installer** | `mitmdump` observes GET+JSON responses from the running frontend browser | `mitmdump --version` |
| **Playwright Chromium** | Controlled baseline/candidate browser regression | `python -m playwright install chromium` |
| **A React JavaScript/JSX target app** | The application being analyzed/adapted | `npm run dev` |
| **axe-core in the target frontend** | Accessibility regression evidence | `npm ls axe-core` |
| **A code-capable LLM provider** | Focused code adaptation and optional regression explanation | configured provider |

Recommended for the research/evaluation work:

- **Git + GitHub** for scenario versioning, experiment tracking, ground truth, prompts, and reproducibility.
- **Visual Studio Code** or another editor/IDE.
- A **dedicated Edge/Chrome development profile** for proxied API monitoring.
- Internet access for first-time package/browser installation and for a remote LLM provider.

The hardware assumptions in the approved proposal are a Core i5/i7 or equivalent, **16 GB RAM minimum (32 GB preferred)**, and SSD storage because the prototype may run local dev servers, browser regression sessions, screenshots, and code analysis together.

### B. Target-application prerequisites

The current controlled prototype expects the application under study to satisfy these conditions:

1. React frontend source is primarily `.js`, `.jsx`, `.mjs`, or `.cjs`.
2. API communication uses REST/JSON. The live monitor currently triggers on successful **GET responses with JSON content**.
3. Common API patterns such as `fetch(...)`, `axios.get(...)`, or a configured Axios/client `.get(...)` wrapper are used.
4. The project can be started locally. The default regression command is:

```text
npm run dev -- --host 127.0.0.1 --port {port}
```

5. For the default static-validation stage, the target `package.json` should expose:

```text
npm run lint
npm run test
npm run build
```

If your project uses different commands, edit `.fda/config.json` after initialization.

6. The UI page that caused the API call should be reproducible locally so the regression evaluator can render both the stable frontend and the LLM-adapted candidate.
7. For strong research results, prepare controlled **success, loading, empty, and error** API states. Scenario-specific files can be placed in `.fda/fixtures`.

### C. Experimental/research prerequisites

To evaluate the thesis rather than only demonstrate the software, prepare:

- A controlled React JavaScript/JSX case-study application with several API-driven screens.
- Versioned old/new JSON API responses.
- Schema-change scenarios such as field rename, field removal, type change, nesting/path change, optionality change, and array/list restructuring.
- Ground-truth affected files and UI fields for each scenario.
- Stable semantic test values so a schema representation can change without accidentally changing the intended visible content.
- Seeded/known UI regression cases for evaluating regression-detection rate.
- Baseline approaches: keyword/IDE search, direct LLM prompting, manual/reference handling, and the graph-guided method.
- Experiment logs, prompt/model configuration, timing, validation output, screenshots, and developer decisions.
- Synthetic/mock data rather than private production data.

The proposal's regression design requires evidence from DOM, data binding, loading/success/empty/error states, visual comparison, runtime errors, and accessibility; this implementation retains those evidence categories.

---

## Windows installation — PowerShell

### 1. Install Python

Install an official Windows build of Python from python.org. **Do not rely on the Microsoft Store Python for this project if you plan to use the PySide6 desktop UI.** During normal Python installation, make sure the Python launcher is available.

Open a **new PowerShell** window and verify:

```powershell
py --version
python --version
```

The project requires Python 3.10 or newer.

### 2. Install Node.js

Install the current **LTS** release of Node.js, then open a new PowerShell window:

```powershell
node --version
npm --version
```

### 3. Install mitmproxy for Windows

Use the official **Windows installer** from mitmproxy. It installs `mitmproxy`, `mitmweb`, and `mitmdump` and adds them to PATH. Open a **new PowerShell** after installation and verify:

```powershell
mitmdump --version
```

Do not use the old macOS command `brew install --cask mitmproxy` on Windows.

### 4. Extract the research project

For example, if the ZIP is in Downloads:

```powershell
cd $HOME\Downloads
Expand-Archive .\frontend_api_change_analyzer_complete_windows.zip -DestinationPath .\fda-research
cd .\fda-research\frontend_api_change_analyzer_complete
```

If Windows already extracted the ZIP for you, simply `cd` into the folder containing `pyproject.toml`.

### 5. Create and activate a Python virtual environment

From the repository root:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell says script execution is disabled, run this once for your Windows user:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

Then activate again:

```powershell
.\.venv\Scripts\Activate.ps1
```

**Command Prompt alternative:**

```bat
.venv\Scripts\activate.bat
```

### 6. Install the complete Python framework

```powershell
python -m pip install --upgrade pip
pip install -e ".[all]"
```

`.[all]` installs the analyzer dependencies plus Playwright/Pillow, the optional LLM SDK integration, and PySide6 for the desktop/tray interface.

### 7. Install the Playwright browser used for regression

```powershell
python -m playwright install chromium
```

Playwright's Python package and its browser binary are separate installations, so this step is required after installing/updating Playwright.

### 8. Verify the CLI exists

```powershell
fda --help
```

If `fda` is not found, confirm that the virtual environment is activated, then try:

```powershell
python -m frontend_analyzer.cli --help
```

---

## First Windows test — use the included demo before your real project

The included demo is the safest way to verify the complete research pipeline.

### Terminal 1 — start the mock API

Open PowerShell in the repository root:

```powershell
cd .\examples\react_demo_app
npm install
python .\mock_api.py
```

Expected message:

```text
Mock API on http://127.0.0.1:8000; edit api_version.txt from v1 to v2 to trigger the schema change.
```

Leave this terminal running.

### Terminal 2 — start the React/Vite frontend

```powershell
cd C:\path\to\frontend_api_change_analyzer_complete\examples\react_demo_app
npm run dev -- --host 127.0.0.1 --port 5173
```

Leave this terminal running.

### Terminal 3 — initialize and verify the analyzer

Activate the repository virtual environment first:

```powershell
cd C:\path\to\frontend_api_change_analyzer_complete
.\.venv\Scripts\Activate.ps1
```

Initialize the included demo with the **mock LLM provider** for the first plumbing test:

```powershell
fda init --project ".\examples\react_demo_app" --api-host 127.0.0.1 --proxy-port 8080 --llm-provider mock
```

Build the static dependency graph:

```powershell
fda index --config ".\examples\react_demo_app\.fda\config.json"
```

Run the prerequisite doctor:

```powershell
fda doctor --config ".\examples\react_demo_app\.fda\config.json"
```

You want the important checks to show `PASS`, especially:

```text
project
mitmdump
node
npm
tree-sitter
playwright-python
axe-core
llm-provider
```

Then start the assistant. **Preferred path (no CLI Accept/Decline):** use the desktop UI, which owns monitoring and lets you click **Accept fix** / **Reject fix**:

```powershell
fda desktop --config ".\examples\react_demo_app\.fda\config.json"
```

In the window, click **Start watching**. Do **not** also run `fda monitor` in another terminal while the desktop app is watching.

Alternative (CLI-only monitoring, no review buttons):

```powershell
fda monitor --config ".\examples\react_demo_app\.fda\config.json"
```

Expected monitor startup (in the desktop activity log, or in the CLI terminal) is similar to:

```text
[Analyzer] Indexed ...
[Monitor] Proxy listening at 127.0.0.1:8080
```

### Terminal 4 / development browser — route the browser through the analyzer proxy

For a normal remote API, you can configure a dedicated browser profile to use HTTP/HTTPS proxy `127.0.0.1:8080`.

For the included demo, both the API and frontend are on loopback (`127.0.0.1`). Chromium-based browsers normally have special loopback handling, so the most reproducible Windows demo is to launch the helper script (or a dedicated Edge profile) and force loopback through the proxy:

```powershell
.\examples\react_demo_app\start_proxied_edge.ps1
```

Or manually:

```powershell
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
if (!(Test-Path $edge)) { $edge = "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe" }
Start-Process $edge -ArgumentList "--user-data-dir=$env:TEMP\fda-edge-profile","--proxy-server=http://127.0.0.1:8080","--proxy-bypass-list=<-loopback>","http://127.0.0.1:5173"
```

The frontend's JavaScript calls `GET http://127.0.0.1:8000/api/profile`; the browser executes that call through the development proxy, and the Python assistant records the first JSON response as the baseline schema.

You should see something similar in the desktop activity log (or monitor terminal):

```text
[Schema] Baseline stored: GET /api/profile
```

### Trigger a schema change

In the proxied browser, click **Edit Profile** on the demo page (preferred). That flips `api_version.txt` between `v1` and `v2` and reloads the profile.

You can also edit the file manually:

```text
examples\react_demo_app\api_version.txt
```

Change `v1` to `v2`, save, then refresh the React page in the proxied browser.

The API changes from approximately:

```json
{
  "customerName": "Ali",
  "email": "ali@example.com"
}
```

to:

```json
{
  "fullName": "Ali",
  "email": "ali@example.com"
}
```

The assistant should detect the schema change and, with `auto_pipeline` enabled, run adaptation/validation/regression. When the desktop UI shows **Needs your decision**, click **Accept fix** or **Reject fix** — no `fda accept` / `fda decline` commands required.

With the mock provider this is only a **pipeline test**. Do not use mock-provider results in the thesis experiments.

---

## HTTPS API monitoring on Windows

For a real HTTPS development API, mitmproxy needs its local development CA certificate trusted by the dedicated development browser/Windows certificate store.

1. Start `fda monitor` so `mitmdump` is listening.
2. Configure the dedicated development browser to use proxy `127.0.0.1:8080`.
3. In that proxied browser, visit:

```text
http://mitm.it
```

4. Follow the Windows certificate installation instructions shown there.
5. Use this only for development/test traffic you are authorized to inspect.
6. Always configure `--api-host` / `allowed_api_hosts` so unrelated traffic is ignored.

For the included HTTP localhost demo, certificate installation is not required.

---

## Run it on your real React JavaScript project

Assume your project is:

```text
C:\Users\YourName\Projects\my-react-app
```

### 1. Install target-project dependencies

```powershell
cd "C:\Users\YourName\Projects\my-react-app"
npm install
npm install -D axe-core
```

Confirm the target project itself works before involving the analyzer:

```powershell
npm run lint
npm run test -- --run
npm run build
npm run dev
```

If your scripts differ, that is fine; edit the generated `.fda\config.json` commands later.

### 2. Initialize the analyzer

From the analyzer repository with the Python venv active:

```powershell
fda init --project "C:\Users\YourName\Projects\my-react-app" --api-host api.example.com --proxy-port 8080 --llm-provider mock
```

Use the actual hostname from the frontend request. For local APIs, for example:

```powershell
fda init --project "C:\Users\YourName\Projects\my-react-app" --api-host 127.0.0.1 --proxy-port 8080 --llm-provider mock
```

You can repeat `--api-host` for multiple development API hosts.

This creates:

```text
C:\Users\YourName\Projects\my-react-app\.fda\config.json
```

### 3. Inspect/edit the generated configuration

Important settings include:

```json
{
  "allowed_api_hosts": ["api.example.com"],
  "proxy_port": 8080,
  "llm_provider": "mock",
  "regression_enabled": true,
  "validation_commands": [
    {"name": "lint", "command": ["npm", "run", "lint"]},
    {"name": "test", "command": ["npm", "run", "test", "--", "--run"]},
    {"name": "build", "command": ["npm", "run", "build"]}
  ],
  "dev_server_command": ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", "{port}"]
}
```

If your app uses Create React App, Next.js, a custom Vite command, Yarn, pnpm, or a different test command, change these commands to match the case-study application before running experiments.

### 4. Verify prerequisites for that project

```powershell
fda doctor --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json"
```

Fix any required `FAIL` before trusting an experiment run.

### 5. Build the initial dependency graph

```powershell
fda index --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json"
```

The graph is written under:

```text
my-react-app\.fda\dependency_graph.json
```

### 6. Start active monitoring

```powershell
fda monitor --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json"
```

Now run/use the React app normally in the **proxied development browser**. The frontend JavaScript issues the API GET request, the browser executes it, and the Python assistant observes the successful JSON response.

First observation stores a baseline schema. A later changed response for the same normalized endpoint triggers:

```text
schema diff
→ dependency-graph lookup
→ affected-code package
→ LLM adaptation
→ isolated candidate
→ lint/test/build
→ hybrid UI regression
→ optional limited refinement
→ developer review
```

---

## Configure a real LLM after the plumbing test

The framework is model-independent. Keep `mock` only for checking that the software pipeline works.

### Option A — configured remote provider

If using the included OpenAI provider example in the current PowerShell session:

```powershell
$env:OPENAI_API_KEY = "YOUR_KEY"
```

Then initialize/configure the project with an explicit code-capable model name supported by your account:

```powershell
fda init --project "C:\Users\YourName\Projects\my-react-app" --api-host api.example.com --llm-provider openai --llm-model "YOUR_MODEL"
```

Do not commit API keys into `.fda\config.json`, source code, experiment artifacts, screenshots, or the thesis repository.

### Option B — local/other model through a command wrapper

The `command` provider sends the LLM prompt on stdin and expects the required adaptation JSON on stdout. On Windows, quote paths containing spaces:

```powershell
fda init --project "C:\Users\YourName\Projects\my-react-app" --api-host api.example.com --llm-provider command --llm-command '"C:\Tools\My LLM\wrapper.exe" --model code-model'
```

For controlled experiments, record the provider/model/version/configuration used for every run.

---

## Desktop/tray mode on Windows

This is the **recommended** way to Accept / Reject fixes without CLI commands.

Do **not** run `fda monitor` separately if you want the desktop UI to own the monitoring process.

Install desktop extras if needed (`pip install -e ".[desktop]"` or `".[all]"`), then run:

```powershell
fda desktop --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json"
```

Demo project:

```powershell
fda desktop --config ".\examples\react_demo_app\.fda\config.json"
```

In the window:

1. Click **Start watching**.
2. Use your proxied browser against the running frontend.
3. When a schema change is adapted, the list shows **Needs your decision** and a tray toast appears.
4. Read the plain-language summary and proposed code diff.
5. Click **Accept fix** or **Reject fix** (with confirmation).

The window also:

- stays available in the Windows system tray (closing the window hides it; use tray **Quit** to exit and stop watching);
- shows validation / regression Pass–Fail summaries;
- disables Accept/Reject while a run is still processing or already decided.

The developer's source remains unchanged until **Accept fix**.

---

## Manual pipeline/review commands

Use these when you are not using the desktop UI, if `auto_pipeline` is disabled, or if you deliberately want to run stages manually:

```powershell
fda runs --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json"
```

Run a detected schema-change pipeline:

```powershell
fda run-pipeline --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json" --run-id run-...
```

Review:

```powershell
fda review --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json" --run-id run-...
```

Accept:

```powershell
fda accept --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json" --run-id run-...
```

Decline:

```powershell
fda decline --config "C:\Users\YourName\Projects\my-react-app\.fda\config.json" --run-id run-...
```

Accept checks the original affected-file hashes first and refuses to overwrite developer edits made after the candidate was created unless the developer explicitly uses the force option after manual review.

---

## What a successful Windows research run should produce

A detected schema change should create a record similar to:

```text
<target-project>\.fda\runs\run-...\
├── runtime_event.json
├── old_schema.json
├── new_schema.json
├── old_payload.json
├── new_payload.json
├── schema_diff.json
├── dependency_graph.json
├── affected_code_package.json
├── llm\
├── validation\
├── regression\
│   ├── baseline\
│   ├── candidate\
│   └── diff\
├── patch.diff
└── review_bundle.json
```

The final review should report the proposal's main evidence categories:

```text
Static validation
  JavaScript/JSX syntax
  lint
  tests
  build

Hybrid frontend regression
  DOM
  data binding
  loading state
  success state
  empty state
  error state
  visual/layout
  runtime console/page errors
  accessibility

Final action
  ACCEPT / DECLINE / MANUAL REVIEW
```

---

## Windows troubleshooting

### `Activate.ps1 cannot be loaded because running scripts is disabled`

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

Close/reopen PowerShell and activate the venv again.

### `fda` is not recognized

Activate `.venv` and reinstall editable package:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -e ".[all]"
```

Then:

```powershell
fda --help
```

### `mitmdump` is not recognized

Install mitmproxy with its official Windows installer, then **open a new PowerShell** so PATH is refreshed:

```powershell
mitmdump --version
```

### The monitor does not see localhost API calls

Chromium/Edge may treat loopback specially. For the localhost demo use the dedicated-browser launch command shown above with:

```text
--proxy-bypass-list=<-loopback>
```

Also confirm that the actual API hostname appears in `allowed_api_hosts`.

### HTTPS pages show certificate errors

With the proxy active, open `http://mitm.it` in the proxied development browser and install/trust the Windows mitmproxy development certificate. Do this only for your authorized development traffic.

### `playwright` is installed but Chromium is missing

```powershell
python -m playwright install chromium
```

### `axe-core` check fails

Inside the target frontend:

```powershell
npm install -D axe-core
```

### Regression candidate fails because `node_modules` is missing

Version 0.2.1 includes a Windows fallback that creates a directory junction to the target project's existing `node_modules` when normal symlink creation is not available. Make sure you have already run:

```powershell
npm install
```

in the original target project.

### Ports 41730 / 41731 are already in use

Edit these values in `.fda\config.json`:

```json
{
  "baseline_port": 41730,
  "candidate_port": 41731
}
```

Use two unused local ports.

### Windows Firewall prompt appears

For local development servers, allow Python/Node only on the network profile appropriate for your development environment (normally Private). Do not expose the research test servers publicly.

---

## Controlled-pattern boundary

This is an MS-level research prototype, not a complete JavaScript semantic interpreter. The static analyzer is intentionally scoped around common React JavaScript/JSX patterns including:

```js
fetch('/api/profile')
axios.get('/api/profile')
api.get('/api/profile')
```

plus relative ES-module imports, service functions, custom hooks, `useState`, function calls, component rendering, props, and property/JSX field access. Dynamic metaprogramming, GraphQL, WebSockets and arbitrary indirect data flow remain future extensions unless explicitly added to the experiment scope.

The regression evaluator performs **frontend/UI-level regression evaluation**, not full human-centered UX/usability testing. It measures observable degradation in DOM/data/state/visual-layout/runtime/accessibility behavior so a compiling LLM patch is not automatically treated as correct.
