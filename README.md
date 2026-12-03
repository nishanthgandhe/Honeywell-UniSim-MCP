# HoneyWell-UniSim-MCP
An MCP design for Honeywell's UniSim software.


An [MCP](https://modelcontextprotocol.io) server, `unisimconnect-mcp`, that lets an AI assistant
drive UniSim Design (open cases, inspect streams, solve) through Honeywell's
**UniSim Connect** Python SDK (`unisimconnect`).

It is built as a separate package that depends on `unisimconnect`, so it can ship in the
UniSim Connect SDK alongside the existing wheel without changing it.

## Repository layout

```
Honeywell-UniSim-MCP/
├── README.md
├── pyproject.toml         ← package definition for unisimconnect-mcp
├── .mcp.json              ← registers the server with Claude Code for this project
├── .gitignore             ← virtual environments, logs, and large Honeywell binaries
├── .venv/                 ← local Python env (not committed)
├── src/unisimconnect_mcp/ ← the MCP server
│   ├── __main__.py                  entry point (`unisimconnect-mcp` / `python -m unisimconnect_mcp`)
│   ├── server.py                    MCP tool definitions
│   ├── session.py                   owns the UniSim instance; runs SDK calls on one worker thread
│   ├── cases.py                     finds .usc case files in the configured case folders
│   ├── config.py                    settings from UNISIM_MCP_* environment variables
│   └── _private_api.py              the few undocumented SDK calls we rely on (candidates for official API)
├── tests/
│   ├── test_config.py, test_server.py   run anywhere (fake UniSim)
│   └── test_live.py                     drives real UniSim Design (opt-in)
└── unisim_sdk/            ← UniSim Connect SDK, release 2.3.54 (vendored; setup paths adapted for this repo)
    ├── README.html                  Honeywell setup notes + API quick start
    ├── README_unitops.html          unit-op classes available from Python
    ├── UniSimConnect.html           link into doc/index.htm
    ├── wheel_install_check.py       smoke test: launches and quits UniSim Design
    ├── appsettings.json             .NET logging config (must be in the working dir of scripts)
    ├── unisimconnect-2.3.54-...whl  the Python package          (not committed)
    ├── SignalRCore.zip              compat DLLs for UniSim R49x only (not committed)
    ├── usdavdes.exe / usdavrun.exe  AltView Designer / Runner    (not committed)
    ├── doc/                         HTML docs (SDK, AltView, API reference)
    ├── samples/                     demo scripts + sample .usc cases
    └── simserver/                   remote model server installer (not committed)
```

### Where to look in the SDK

- **`unisim_sdk/samples/`** — the most useful reference. Each `demo_usdapi_*.py` shows one feature:
  `_steady` (read/modify streams and solve), `_dyn` / `_dyn2` (dynamics), `_monikers` (raw variable
  paths), `_flowsheet_building`, `_opt`, `_eo`, `_pdt`. The `.usc` files (`G-1.usc`,
  `comploop.usc`, …) are the cases the demos open, and are good test targets.
- **`unisim_sdk/doc/SimConnect/`** — `How_To__Python_.htm` (main Python guide) and
  `UniSim API Reference.htm` plus `api/` (class reference). Open `unisim_sdk/UniSimConnect.html`
  in a browser to browse everything.
- **Installed package** (`.venv/Lib/site-packages/unisimconnect/`):

  | Module | Contents |
  |---|---|
  | `usdapi/unisimdesignapi.py` | `UniSimDesign` — launch/attach, open case, `solve()`, `get_stream()`, get/set by moniker, `quit()` |
  | `usdapi/unisimdesigneoapi.py` | Equation-oriented (EO) solver API |
  | `usdops/` | ~70 unit-op wrappers (`UsdController`, `UsdProcessStream`, `UsdValve`, `UsdSeparator`, `UsdColumnOp`, …) |
  | `usdopseo/` | EO unit-op wrappers |
  | `usdpropspkgs/` | Property package settings (Peng-Robinson, NRTL, …) |
  | `bin/` | Bundled .NET DLLs loaded via pythonnet (talks to UniSim over SignalR) |

## Setup (first time after cloning)

### Prerequisites

- **Windows** with **UniSim Design R521** installed and licensed
  (`C:\Program Files (x86)\Honeywell\UniSim Design R521\`). Make sure it opens normally first.
- **Python 3.10+** (required by the MCP SDK; 3.12 is what this repo is tested with).
- **.NET runtimes:**
  - **x86 .NET 6 runtime** — required. UniSim Design R521's API bridge
    (`SignalRClientCoreInterop.dll`) is 32-bit and targets .NET 6. Without it, `unisimdesign.exe`
    crashes (`0xc0000409`) when launched by the SDK and Python hangs waiting for it to become ready.
    ```
    winget install Microsoft.DotNet.Runtime.6 --architecture x86
    ```
  - **x64 .NET 10 runtime + ASP.NET Core 10 runtime** — used by the Python package itself
    (`unisimconnect` 2.3.54 targets `net10.0`).
    ```
    winget install Microsoft.DotNet.Runtime.10 --architecture x64
    winget install Microsoft.DotNet.AspNetCore.10
    ```
    Install both packages: the ASP.NET Core installer alone may leave the core
    `Microsoft.NETCore.App 10.x` runtime missing.
  Check with `dotnet --list-runtimes` (x64) and
  `"C:\Program Files (x86)\dotnet\dotnet.exe" --list-runtimes` (x86).
  Note: Honeywell's bundled README mentions .NET 8; the files in this release actually need the versions above.

### 1. Add the SDK binaries

The Honeywell wheel, executables and installers are not committed. Get
`UniSimConnectSdk_release_2.3.54.zip` from Honeywell (UniSim download portal / support), extract
it, and copy its contents into `unisim_sdk/` — at minimum
`unisimconnect-2.3.54-py3-none-any.whl`. Skip the zip's bundled `unisimcon_venv` folder;
virtual environments don't survive being moved.

### 2. Create the virtual environment and install

From the repo root (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install --find-links unisim_sdk -e ".[dev]"
```

`--find-links unisim_sdk` lets pip resolve `unisimconnect` from the local wheel (it isn't on PyPI).
This installs the MCP server in editable mode plus `unisimconnect`, `pythonnet` (the
Python ↔ .NET bridge), `mcp`, and `pytest`.

### 3. Verify the SDK

Run Honeywell's check from inside `unisim_sdk/` so `appsettings.json` is picked up:

```powershell
cd unisim_sdk
..\.venv\Scripts\python.exe wheel_install_check.py
```

Expected output (takes ~10 s):

```
INFO     Local communicator successfully established
INFO     Application successfully created on pid=...
INFO     Application ready on pid=...
INFO     Application shutting down on pid=...
```

To try a real case, run one of the samples from `unisim_sdk/samples/`, e.g.
`..\..\.venv\Scripts\python.exe demo_usdapi_steady.py` (from inside `samples/`).

### 4. Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest                      # offline tests (fake UniSim)
$env:UNISIM_MCP_LIVE = "1"; .\.venv\Scripts\python.exe -m pytest   # + live test on samples/G-1.usc (~30 s)
```

## Using the MCP server

**Codex:** register the local server with absolute paths (replace `C:\path\to`):

```powershell
codex mcp add unisim --env UNISIM_MCP_VISIBLE=false --env "UNISIM_MCP_CASE_DIRS=C:\path\to\Honeywell-UniSim-MCP\unisim_sdk\samples" -- C:\path\to\Honeywell-UniSim-MCP\.venv\Scripts\unisimconnect-mcp.exe
codex mcp get unisim
```

Restart Codex after registration so it loads the new tools. Try: "Use unisim to
list the available cases." This registers the server in your user-level Codex
configuration; `.mcp.json` below is for Claude Code.

**Claude Code:** the repo ships a `.mcp.json`, so opening Claude Code in the repo root offers the
`unisim` server automatically (approve it once when prompted; check with `claude mcp list`).
It runs `.venv/Scripts/unisimconnect-mcp.exe`, so complete the setup steps first.

To use it from outside this repo, register it by absolute path:

```powershell
claude mcp add unisim -- C:\path\to\Honeywell-UniSim-MCP\.venv\Scripts\unisimconnect-mcp.exe
```

Other clients (Claude Desktop, VS Code, …) take the same command in their MCP server config.

### Tools

| Tool | Description |
|---|---|
| `get_status` | Local/remote mode, case folders, whether UniSim is running, the open case |
| `list_cases(name_contains)` | Find `.usc` files in the case folders (recursive, newest first, optional name filter) |
| `open_case(case_path)` | Open a case by absolute path or a path relative to a case folder. Starts UniSim on first use; solver is left on hold |
| `close_case()` | Close the case without saving |
| `list_objects(kind)` | Objects on the main flowsheet: `all`, `unit_ops`, `material_streams`, `energy_streams` |
| `check_object_names(pattern, kind, case_sensitive)` | Report duplicate names, whitespace issues and optional naming-pattern violations without renaming objects |
| `find_objects(query, kind, exact)` | Search main-flowsheet streams and unit operations by case-insensitive literal name fragment or exact name (feature #12) |
| `get_stream(name)` | Temperature (°C), pressure (kPa), vapour fraction, molar (kgmole/h) and mass (kg/h) flow, composition |
| `set_stream_conditions(name, conditions)` | Update editable specified temperature, pressure or molar flow with readback and rollback |
| `run_sensitivity_study(name, field, values, output_streams, timeout_s)` | Sweep one specified input, solve each scenario, return stream tables and restore the original input (#6) |
| `capture_process_snapshot(label, stream_names, replace)` | Capture selected results and main-flowsheet inventory in memory for comparison (#31) |
| `compare_process_snapshots(baseline, candidate, abs_tolerance, rel_tolerance)` | Compare captured results and inventory without changing the open case (#31) |
| `get_process_summary(max_streams)` | Read main-flowsheet stream data, equipment inventory, and solver diagnostics for an AI-written summary (feature #17) |
| `solve(timeout_s)` | Run the solver, return status messages, then hold again |
| `inspect_unit_op(name)` | Show the operation's SDK type and candidate property names |
| `diagnose_heat_exchanger(name, minimum_approach_K)` | Read exchanger temperatures, connections, duty and status; flag possible thermal issues with evidence and suggested reviews (#16) |
| `check_unit_op_setting(name, setting_name, expected_value, tolerance)` | Read and compare a setting without changing the case; accepts SDK property names and matching display labels |
| `get_surge_curve(name)` | Read a compressor's surge-table points, units, basis, and activation flags (feature #11) |
| `set_surge_curve(name, table, enabled)` | Replace the surge table from Excel TSV/CSV, validate, and verify by readback; edits remain unsaved (feature #11) |

Feature #11 has a complete [MCP Inspector verification walkthrough](docs/feature-11.md),
including copy/paste inputs for `comploop.usc` / `K-100`, expected outputs,
negative tests, and the automated live-test command.

See [stream workflow usage and separate verification](docs/stream-workflows.md) for
stream-condition updates, sensitivity studies, and case/scenario comparisons.

See [heat-exchanger diagnostics](docs/feature-16.md) for the first part of
feature #16: read-only evidence and thermal checks that Codex can explain.
Pump/compressor diagnostics and automatic model corrections are not included.

### Verify feature #2 in MCP Inspector

Restart the MCP server process in Inspector after changing the source. For this
checkout, use `.venv\Scripts\python.exe` with arguments `-m unisimconnect_mcp`,
and the repository root as the working directory. Set
`UNISIM_MCP_CASE_DIRS=unisim_sdk/samples` in the server environment. The project
must be installed in editable mode in that environment so it loads the current
source.

1. Call `get_status` with `{}`. Before the first `open_case`,
   `application_running: false` and `case_path: null` are expected. This field
   tracks the instance owned by this MCP session, not independently opened
   UniSim windows.
2. Call `open_case` with `{"case_path": "G-1.usc"}`. Call `get_status` again:
   `application_running` should now be `true` and `case_path` should end in
   `G-1.usc`. The default window visibility is false; set
   `UNISIM_MCP_VISIBLE=true` before starting the server to see its window.
3. Call `inspect_unit_op` with `{"name": "REGENERATOR"}`. The raw object type is
   `UsdOperation`, the typed object type should be `UsdColumnOp`, and
   `candidate_names` should contain `NumberOfTheoreticalTrays`.
4. Call `check_unit_op_setting` with:

   ```json
   {
     "name": "REGENERATOR",
     "setting_name": "Number of Trays",
     "expected_value": 22,
     "tolerance": null
   }
   ```

   The bundled `G-1.usc` reports `actual: 20.0`, `expected: 22`, and
   `matches: false`. This is a successful comparison: the case has 20
   theoretical trays. Set `expected_value` to `20` to get `matches: true`.
   `NumberOfTheoreticalTrays` is also accepted as the setting name.
   Compare `actual` with the same column's theoretical tray count in UniSim.
5. Use the returned `actual` as `expected_value` to confirm `matches: true`,
   then increase the expectation by one (with `tolerance: null`) to confirm
   `matches: false`. Neither call edits or solves the case.

The SDK 2.3.54 generic objects returned by `find_objects` wrap `IUsdOperation`.
Its interface lacks `GetTypedOperation`, so calling `make_typed_op` on those
objects fails. Feature #2 uses the public generated Python wrapper for the
operation type instead (for example, `UsdColumnOp` for `ColumnOp`), exposing
the actual setting properties.
Display labels are resolved to these properties before calling the generic
`get_value` method, which can return the empty marker `-32767` for an unknown
label instead of raising an error.

Run the focused live regression from the repository root:

```powershell
$env:UNISIM_MCP_LIVE = "1"
.\.venv\Scripts\python.exe -m pytest tests/test_live.py::test_g1_regenerator_setting -q
Remove-Item Env:UNISIM_MCP_LIVE
```

This opens its own UniSim instance and closes it without saving.

### Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `UNISIM_MCP_CASE_DIRS` | — | Folders searched by `list_cases`, separated by `;`. Relative paths resolve against the server's working directory. The repo's `.mcp.json` sets it to `unisim_sdk/samples` |
| `UNISIM_MCP_VISIBLE` | `false` | Show the UniSim Design window |
| `UNISIM_MCP_READ_ONLY` | `false` | Blocks surge-curve and stream updates and sensitivity studies; inspection tools remain available |
| `UNISIM_MCP_LOG_LEVEL` | `INFO` | Server log level (logs go to stderr) |
| `UNISIM_MCP_REMOTE_URL` | — | SimServer hub URL (e.g. `https://host/usdRemoteHub`); enables remote mode |
| `UNISIM_MCP_USERNAME` / `_PASSWORD` / `_ORDER_KEY` | — | Remote credentials (WebULM user, password, order key) |

## Troubleshooting

- **Hangs after "Application successfully created"** — UniSim Design crashed on launch. Check
  Event Viewer → Windows Logs → Application for a `unisimdesign.exe` fault. The usual cause is a
  missing x86 .NET 6 runtime (see Prerequisites).
- **Instantiation never returns when running headless** — per Honeywell, stale UniSim preference
  files can trigger hidden pop-ups. Remove old `*.pfr` files from `%APPDATA%\Honeywell` and
  `C:\Windows\SysWOW64\config\systemprofile\AppData\Roaming\Honeywell`.
- **Unit confusion** — the SDK's stream getters/setters use fixed internal units (°C, kPa,
  kgmole/h, kg/h), not the case's display units. For example, `G-1.usc` shows SOUR GAS at
  1000 psia, but the SDK reports 6894.76 (kPa).

### Stream management: name checks

`check_object_names` implements the duplicate-name and naming-convention audit
from the Potential MCP Tools stream-management use case. It is a read-only
check, not automatic renaming or enforcement.

Open a case, then call with `{}` to check material and energy streams for
duplicate names, blank names, and surrounding whitespace. Duplicates are
compared across the selected inventory without trimming names, ignoring case
by default. Original names and types are preserved in the reported groups.
Set `case_sensitive=true` to distinguish names such as FEED and Feed.

Supply an optional whole-name shell wildcard pattern (1-256 characters):

- `{"pattern": "S-[0-9][0-9][0-9]"}` accepts names such as S-001.
- `{"pattern": "S-???"}` requires exactly three characters after S-.
- `{"pattern": "S-*", "case_sensitive": true}` requires the uppercase S- prefix.

Patterns use `*`, `?` and bracket character classes, not regular expressions.
The case setting applies to both duplicate comparison and pattern matching.
Omit or pass null for pattern to skip the pattern check. Empty or whitespace-only
patterns are rejected. An unmatched opening bracket is treated literally,
following Python shell-pattern semantics.

`kind` defaults to `streams` (material plus energy streams). Other choices are
`material_streams`, `energy_streams`, `unit_ops`, or `all` (streams and unit ops).
The response reports checked_count, duplicate_groups, violations with reasons,
and passes. An empty inventory passes with checked_count=0. A missing case or
failed inventory read returns an error rather than a successful audit.

Checks cover the main flowsheet only and do not rename, solve or save anything.
A passing result covers only the requested checks and does not certify broader
engineering validity. Duplicate fixtures are tested offline because UniSim may
prevent creation of identical names within a flowsheet.

Live check: set `UNISIM_MCP_LIVE=1`, then run
`python -m pytest tests/test_live.py::test_check_object_names_stdio -v`.
It audits G-1.usc, demonstrates case-sensitive and insensitive convention
checks, verifies the names are unchanged, and closes without saving.

### Feature #12: find objects by name

After opening `G-1.usc`, call `find_objects` with
`{"query": "gas", "kind": "material_streams"}` to find streams including `SOUR GAS`.
Use `{"query": "regenerator", "kind": "unit_ops", "exact": true}` for an exact
case-insensitive match. Kinds are `all` (default), `unit_ops`, `material_streams`,
and `energy_streams`. Results include `scope`, `match_count`, and `matches`
containing canonical `name` and `type` values. Exact names sort first, followed
by alphabetical names. No matches is a successful empty result. Blank queries
are rejected; wildcard and regex syntax is treated literally.

Search reads the main flowsheet only; it does not highlight objects in the UI
or change, solve, or save the case. Use returned names in other inspection tools.
Run the live transport check with `UNISIM_MCP_LIVE=1` and
`python -m pytest tests/test_live.py::test_find_objects_stdio -v`.

### Feature #17: process summary data

Open a case, then call `get_process_summary` with `{}` (up to 20 material
streams) or `{"max_streams": 100}` (maximum allowed). The tool returns stream
conditions, flow rates and compositions using the same explicit units as
`get_stream`, plus object counts, unit-operation names/types, energy-stream
names/types and raw solver messages. Streams are read in alphabetical order.
The AI client can use these data to write a process summary.

This tool reads existing results; it does not execute, hold, edit or save the
simulation. Use `solve` separately if needed. Solver running flags are sampled
before and after collection; `converged` remains null because stopping is not
proof of convergence. Values can change during a running simulation.

`streams_omitted_by_limit` reports truncation. Unreadable streams and diagnostics
are reported in `issues`. Numeric SDK empty markers (-32767) and non-finite
values become null with an issue. `complete` means all main-flowsheet material
streams were read without reported issues, truncation or observed solver
activity; it does not certify convergence or engineering validity.

Subflowsheets and equipment performance properties are outside this tool's
scope. Feed/product roles, reaction details and industrial objectives must be
provided by the engineer rather than inferred from stream names. Product rate
and purity can be described using the flow and composition of an identified
product stream.

Live verification: set `UNISIM_MCP_LIVE=1`, then run
`python -m pytest tests/test_live.py::test_process_summary_stdio -v`.
The check compares the SOUR GAS data with direct reads and known sample values,
checks equipment inventory and truncation, then closes the sample without saving.
