# Stream updates, sensitivity studies and comparisons

These are separate workflows sharing stream access and numeric validation.
They cover the unnumbered stream-condition wishlist item, a one-input scenario
sweep for #6, and selected-result/inventory comparison for #31. They do not
create a persistent UniSim Case Study object or invoke UniSim's Case Comparison UI.

All simulation access runs on the session's single worker thread. Streams must
be on the main flowsheet. No tool saves the case. Writes require
`UNISIM_MCP_READ_ONLY=false` and a stopped dynamic integrator and steady-state
solver. Existing editable specifications are supported; calculated variables
are refused rather than silently changing the specification structure.

## Update stream conditions

Open `G-1.usc`, then call `set_stream_conditions`:

```json
{"name":"SOUR GAS","conditions":{"temperature_C":32,"pressure_kPa":6900}}
```

Supported fields are `temperature_C` (strictly above -273.15), `pressure_kPa`
(positive absolute pressure), and `molar_flow_kgmole_h` (non-negative).
Negative Celsius temperatures above absolute zero are valid. All values must
be finite. Stream names resolve without regard to case, but must be unambiguous.
Flow is in kgmole/h, not mass flow or standard volume flow.

The tool validates all requested fields and editability before writing, holds
the solver, waits for each native write, and verifies values and specification
state. It returns before/after values, `verified`, `saved=false` and
`solved=false`. A failed write triggers restoration of original specifications
and verified readback. A restoration failure explicitly instructs the caller to
close and reopen the unsaved case. Updated inputs leave calculated outputs stale
until a solve; readback verification does not establish physical convergence.

## Run a sensitivity study

Call `run_sensitivity_study` independently:

```json
{
  "name":"SOUR GAS",
  "field":"temperature_C",
  "values":[29,31],
  "output_streams":["SOUR GAS","SWEET GAS"],
  "timeout_s":30
}
```

Provide 1-20 input values and 1-20 material output streams. One editable input
is varied in supplied order. Each point is solved and returned as an input,
raw solver diagnostics and stream-output table using `get_stream` units.
Duplicate output names are read once. Input values are not reordered or deduplicated.

The per-point solver deadline is 1-300 seconds (default 60). This workflow polls
its own monotonic deadline because SDK 2.3.54's `solve(timeout=...)` loop divides
elapsed seconds by 60. The new deadline does not interrupt a native SDK call
that blocks internally. At timeout, the solver is held and the study stops;
that row has no outputs. A still-running solver prevents restoration writes
and produces an explicit recovery error. Other errors stop the study and
attempt restoration before returning an error.

`converged` is null and `convergence_verified=false`: a stopped solver is not
proof of convergence. Review raw diagnostics and reference results before
accepting a point. Unknown or non-finite numeric outputs are refused.

On success or recoverable failure, the original input is restored and the
solver remains on hold. **Calculated outputs can still reflect the last
scenario.** `outputs_require_resolve=true` makes this explicit. Run a fresh solve
before relying on current case outputs. The study results are returned to the
caller; they are not stored as a native UniSim study.

## Compare cases or scenarios

First capture a baseline using `capture_process_snapshot`:

```json
{"label":"baseline","stream_names":["SOUR GAS","SWEET GAS"]}
```

Change and solve the scenario, or explicitly open another case, then capture
the same selected streams under `label="candidate"`. Finally call
`compare_process_snapshots`:

```json
{"baseline":"baseline","candidate":"candidate","abs_tolerance":0.000001,"rel_tolerance":0.000001}
```

Captures retain a timestamp, source case path, selected streams, raw diagnostic
messages and main-flowsheet object inventory. Numeric values must be available
and finite. The solver and integrator must be idle. Captures do not solve or
certify convergence, and may contain unsolved/stale calculated values.

Labels contain 1-100 characters; whitespace-only labels are rejected. Select
1-50 material streams per capture. Up to 10 snapshots are retained in memory;
`replace=true` explicitly replaces an existing label. Snapshots survive case
changes and closes but are lost when the MCP server restarts. Failed captures
preserve the previous snapshot. Nothing is written to disk.

Comparison reads stored snapshots only, so it works after closing the case.
Names match exactly, without case folding or trimming. Reports include numeric
and composition differences (candidate minus baseline), component additions
and removals, and object inventory additions/removals including occurrence
counts. An object type change appears as removal plus addition.

Numeric values use `math.isclose` with non-negative absolute and relative
tolerances. Absolute tolerance is in each field's explicit units; composition
differences are mole-fraction differences. Use identical stream selections for
equivalent coverage. Streams selected in only one snapshot are reported
separately; that does not imply they were added to or removed from the model.
`matches` covers only captured values and inventory, not all model settings,
equipment performance or connection topology.

Explicitly opening another case uses the existing `open_case` tool, which
discards unsaved changes in the current case. Comparison itself never switches
cases, preventing unexpected loss of an active scenario.

## Separate verification

Offline tests are kept separate by workflow:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_stream_conditions.py -q
.\.venv\Scripts\python.exe -m pytest tests/test_sensitivity.py -q
.\.venv\Scripts\python.exe -m pytest tests/test_comparison.py -q
```

Live tests use separate MCP server/UniSim instances and discard sample changes:

```powershell
$env:UNISIM_MCP_LIVE="1"
.\.venv\Scripts\python.exe -m pytest tests/test_live.py::test_stream_conditions_stdio -v
.\.venv\Scripts\python.exe -m pytest tests/test_live.py::test_sensitivity_stdio -v
.\.venv\Scripts\python.exe -m pytest tests/test_live.py::test_comparison_stdio -v
Remove-Item Env:UNISIM_MCP_LIVE
```

The write test checks independent readback and calculated-variable refusal.
The sensitivity test reads both scenario points and verifies input restoration.
The comparison test checks numeric deltas and snapshot persistence across a
case reopen and close. Duplicate/missing data, timeouts and failure recovery
are exercised offline so live tests need not force UniSim into a failing state.
