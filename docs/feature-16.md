# Feature #16: heat-exchanger diagnostics

The first part of wishlist #16 adds `diagnose_heat_exchanger`: inspect an existing
main-flowsheet **HeatExch** operation, report supported thermal findings, and
give Codex the underlying evidence to explain and suggest next steps. Pumps,
compressors, heaters/coolers, LNG/multistream exchangers and subflowsheets are
outside this implementation's scope.

The tool never edits, holds, solves or saves the case. It works with
`UNISIM_MCP_READ_ONLY=true`. No additional LLM service or package is needed in
the server; Codex interprets the returned evidence and suggested checks.

## Use from Codex or MCP Inspector

Restart the MCP connection after updating the code. The project must be installed
in editable mode in `.venv`, as described in the root README. All SDK access runs
on the existing session's single worker thread.

Open the bundled sample with `open_case`:

```json
{"case_path": "G-1.usc"}
```

Call `diagnose_heat_exchanger`:

```json
{"name": "E-100"}
```

Names are matched case-insensitively to the main-flowsheet inventory, and the
response preserves the canonical name. Missing, ambiguous, blank or unsupported
equipment names return errors. A case must already be open.

An optional review margin requests an additional check:

```json
{"name": "E-100", "minimum_approach_K": 40}
```

The margin must be a finite, non-negative number. It is a review criterion only;
it does not change any exchanger specification. Omit it or pass null to skip
this check. There is no assumed universal design margin.

Example Codex request:

> Use unisim to diagnose E-100 with a minimum approach of 40 K. Explain each
> finding using its evidence and suggest which specifications I should review.

## Evidence and interpretation

The response includes:

- `connections`: tube/shell inlet and outlet stream names.
- `observations`: four temperatures in degrees C, duty in kW, minimum approach
  and LMTD as temperature differences in K, the raw SDK convergence-status code,
  and the endpoint-temperature-cross checking setting.
- `solver`: activity states sampled before/after reading, `converged: null`, and
  raw **application-level** messages. These messages may concern other equipment;
  they are not automatically attributed to this exchanger.
- `findings`: codes, severity, evidence and suggested manual reviews.
- `data_issues`: fields that could not be read or contained unavailable/invalid
  values. The corresponding observation becomes null.
- `checks_performed`, `data_complete` and `assessment`: coverage and the result
  of this limited review, not a certificate of convergence or engineering validity.

SDK default duty is in kJ/h, so the adapter explicitly requests **kW**.
Minimum approach and LMTD explicitly request **K as a difference**, not absolute
temperature. These conversions were verified on SDK 2.3.54 / UniSim R521 using
E-100 in G-1.usc. Unknown numeric markers (`-32767`), NaN/infinity and temperatures
below absolute zero are reported as unavailable/invalid rather than normal data.

| Finding code | Evidence and meaning |
|---|---|
| `reported_temperature_cross` | UniSim's reported minimum approach is negative beyond a 0.000001 K numerical tolerance; review a possible temperature cross. |
| `zero_minimum_approach` | The reported approach is zero within that tolerance; review a possible pinch. |
| `below_requested_approach` | A positive reported approach is below the caller's requested margin, allowing the same numerical tolerance. |
| `nonpositive_lmtd` | Reported LMTD is zero or negative; review the model and temperature profile. |
| `missing_connection` | The SDK returns a native null for an exchanger port. An API failure instead produces a data issue, not a claim that the port is disconnected. |
| `simulation_not_confirmed_idle` | Solver/integrator activity was observed, or the state could not be read. Thermal checks are skipped. |

Findings propose reviews of inlet conditions, temperature/duty/UA specifications
and the temperature profile. They do not identify a proven root cause or apply a
fix. Negative duty is preserved as a signed value, not automatically treated as
an error. The raw convergence code is intentionally uninterpreted.

**Do not identify a cross merely because the cold outlet is warmer than the hot
outlet.** A countercurrent exchanger can have that ordering. This tool uses the
native minimum-approach result rather than inventing a profile or assuming a
flow arrangement. See [MIT's heat-exchanger notes](https://web.mit.edu/16.unified/www/SPRING/propulsion/notes/node131.html)
for the different temperature profiles and terminal differences.

`endpoint_cross_check_enabled` means a checking option is enabled, not that a
cross occurred. E-100 has this option enabled while its minimum approach is
positive. Its cold outlet is also warmer than its hot outlet.

`assessment` is `issues_detected` when supported findings are present,
`inconclusive` when evidence is incomplete or activity prevents thermal checks,
and otherwise `no_issues_detected`. A supported finding can coexist with missing
fields; inspect `data_issues` and `data_complete` in every response.
`data_complete` means all requested fields/connections were available. It does
not imply an idle or converged simulation.

Stored results may be stale even when the simulation is idle. Before/after
activity checks cannot guarantee an atomic snapshot or detect every intervening
change. The tool does not establish convergence or reconstruct the exchanger's
temperature profile. If necessary, solve separately and repeat the diagnostic.

## Verify

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_diagnostics.py -q
.\.venv\Scripts\python.exe -m pytest -m "not live" -q
```

The offline tests cover supported findings, a legitimate countercurrent outlet
ordering, explicit units, incomplete/non-finite values, API failures, active and
unknown simulation states, missing connections, invalid inputs and read-only
operation. Fault conditions are tested offline so no sample needs to be broken.

Run the independent MCP transport check against real UniSim:

```powershell
$env:UNISIM_MCP_LIVE = "1"
try {
    .\.venv\Scripts\python.exe -m pytest tests/test_live.py::test_heat_exchanger_diagnostics_stdio -v
}
finally {
    Remove-Item Env:UNISIM_MCP_LIVE -ErrorAction SilentlyContinue
}
```

The live check compares all four temperatures with independent stream reads,
checks the known sample duty (about 1754.07 kW), minimum approach (30.44 K) and
LMTD (30.72 K), demonstrates a requested 40 K margin, verifies unchanged evidence
and solver activity, and rejects a pump. It closes the case without saving.
