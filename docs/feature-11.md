# Feature #11: import a compressor surge curve from Excel

`get_surge_curve` reads the actual UniSim table. `set_surge_curve` replaces it
with pasted tab-separated Excel cells or CSV text. Both run directly from MCP
Inspector without an LLM. Tested with SDK 2.3.54, UniSim R521, and the sample
`comploop.usc` compressor `K-100` through MCP stdio.

## Start Inspector's server

Restart the server process to load these changes. Use the existing Inspector
installation with (replace `C:\path\to\Honeywell-UniSim-MCP` with your checkout path):

- Transport: **STDIO**
- Command: `C:\path\to\Honeywell-UniSim-MCP\.venv\Scripts\python.exe`
- Arguments: `-m unisimconnect_mcp`
- Working directory: `C:\path\to\Honeywell-UniSim-MCP`
- Environment: `UNISIM_MCP_CASE_DIRS=unisim_sdk/samples`, `UNISIM_MCP_READ_ONLY=false`.
- Optionally set `UNISIM_MCP_VISIBLE=true` before connecting to inspect the
  table visually in the instance that MCP opens.

The project must be installed in editable mode in that Python environment.
Once connected, refresh the Tools list and confirm `get_surge_curve` and
`set_surge_curve` appear. Each JSON block below is a complete tool input.

## Verify a successful import

1. Call **open_case**:

   ```json
   {"case_path": "comploop.usc"}
   ```

   This starts UniSim and holds the solver. If the relative path is not found,
   use the absolute path to `unisim_sdk\samples\comploop.usc`. Use this case,
   which has compressor `K-100`.

2. Call **get_surge_curve**:

   ```json
   {"name": "K-100"}
   ```

   Keep this baseline response for comparison. In the bundled sample the
   initial surge table is empty (`point_count: 0`) and `enabled` is false.

3. Call **set_surge_curve** with these demonstration values:

   ```json
   {
     "name": "K-100",
     "table": "speed_rpm\tflow_m3_h\n5000\t1000\n6000\t1200\n7000\t1400",
     "enabled": true
   }
   ```

   In Inspector's JSON input, `\t` is a tab and `\n` is a newline. If filling
   individual argument fields instead, paste actual multiline text into
   `table`; do not type literal backslash sequences into that text field.

   Expect `basis: "speed"`, `enabled: true`, `point_count: 3`,
   `verified: true`, and `saved: false`. `points` must contain:

   ```json
   [
     {"speed_rpm": 5000.0, "flow_m3_h": 1000.0, "head_m": null, "pressure_ratio": null},
     {"speed_rpm": 6000.0, "flow_m3_h": 1200.0, "head_m": null, "pressure_ratio": null},
     {"speed_rpm": 7000.0, "flow_m3_h": 1400.0, "head_m": null, "pressure_ratio": null}
   ]
   ```

   `verified` means the stored points, basis, and flags matched the requested
   values on readback. It does not mean the compressor has been solved or its
   operating curve has been validated for engineering use.

4. Call **get_surge_curve** again with `{"name":"K-100"}`. Confirm the same
   three points. This is a separate read of UniSim, not cached input.

5. Verify replacement with a shorter CSV table:

   ```json
   {
     "name": "K-100",
     "table": "speed_rpm,flow_m3_h\n5000,1000\n6000,1200"
   }
   ```

   Expect `verified: true` and `point_count: 2`. Read again to confirm the
   old 7000-rpm row is gone. Omitting `enabled` preserves the current flag.

## Verify validation prevents changes

Call **set_surge_curve** with a duplicate speed:

```json
{
  "name": "K-100",
  "table": "speed_rpm,flow_m3_h\n5000,1000\n5000,1200"
}
```

Expect a tool error containing `speed_rpm must be strictly monotonic`.
Call **get_surge_curve** again: the previous two-point curve must be unchanged.
Non-numeric, non-finite, non-positive, missing, and out-of-order values are
also rejected before any write. Both columns must be strictly monotonic;
ascending or descending order is accepted.

## Optional head-versus-flow check

Call **set_surge_curve**:

```json
{
  "name": "K-100",
  "table": "head_m,flow_m3_h\n100,1000\n200,1200\n300,1400",
  "enabled": false
}
```

Expect `basis: "head"`, `enabled: false`, `point_count: 3`, and `verified: true`.
Read back and confirm `head_m` is 100, 200, 300 with the specified flows.

## Copying directly from Excel

Create these two columns in Excel, including the headers, and copy the cells:

| speed_rpm | flow_m3_h |
| --- | --- |
| 5000 | 1000 |
| 6000 | 1200 |
| 7000 | 1400 |

Paste into Inspector's `table` string field. Excel supplies the tabs and
newlines. Headers must be exactly `speed_rpm` and `flow_m3_h`, or `head_m` and
`flow_m3_h`, in either column order. Use numeric cells without thousands
separators and a dot as the decimal separator. Supply 2-1000 points.

## Scope and case behavior

- Flow is **actual inlet m3/h**, not standard/normal volume or mass flow.
  Speed is rpm and head is metres; these units do not depend on case display
  units. Null means an unused or empty cell, not zero.
- This tool replaces the surge table of a compressor on the main flowsheet.
  It does not edit compressor performance curves or stonewall table points.
- UniSim shares the **head/speed flow-limit basis** with the stonewall curve.
  Importing a different basis changes that shared selection as shown in the
  compressor's Rating > Flow Limits page.
- `enabled` controls the dynamic **Use Surge Curve** checkbox. The separate
  steady-state enforcement setting is preserved and returned as
  `steady_state_enforce`.
- The dynamic integrator must be stopped. The steady-state solver is put on
  hold, and the tool does not run either solver. The demonstration values are
  for testing table import; use engineering data for simulation runs.
- Updates stay in memory. Nothing is saved automatically. To discard the
  demonstration edits, call `open_case` on `comploop.usc` again and confirm
  `get_surge_curve` matches the original baseline.
- If an SDK write or readback fails, the original table and flags are restored
  and checked. If restoration also fails, the error explicitly instructs you
  to close/reopen the unsaved case.
- `UNISIM_MCP_READ_ONLY=true` blocks `set_surge_curve` while allowing reads.

For visual verification, open `K-100` in the MCP-launched UniSim window, then
**Rating > Flow Limits > Surge Curve**. Select **Table** if needed and confirm
the curve type and the stored points, converting displayed units if necessary.

## Automated verification

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
$env:UNISIM_MCP_LIVE = "1"
.\.venv\Scripts\python.exe -m pytest tests/test_live.py::test_comploop_surge_curve_stdio -q
Remove-Item Env:UNISIM_MCP_LIVE
```

The live test uses its own UniSim instance through MCP stdio. It imports TSV
and CSV, checks shorter replacement, imports a head curve, verifies invalid
data leaves the curve unchanged, and reopens the sample to check that edits
were not saved. No LLM or Excel process is required.
