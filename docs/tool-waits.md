# Where do agents wait?

Run this optional report locally from a source checkout with Python 3.9+ and SQLite JSON support. Choose a UTC date range ending at an exclusive date.

```bash
python3 tools/measure_waits.py --codex-home "$HOME/.codex" --since 2026-01-01 --until 2026-02-01
```

The command prints aggregate JSON to standard output. It does not update the dashboard snapshot. Keep real measurements private. It opens the local state and history databases in read-only immutable mode. Use a quiescent, checkpointed source. Pending WAL entries can be absent and a changing database can yield inconsistent results. Unavailable or incompatible databases produce an error.

## Read the totals

- **sumMs** adds durations. Parallel commands and background work can inflate this figure substantially.
- **unionMs** counts each millisecond covered by any measured call once across projects. Per-family unions can overlap and must not be added.
- **explicitWaitMs** counts the union of sleeps and explicit agent wait calls. These can be intentional and concurrent with other work.
- **withoutVisibleModelWorkMs** removes spans covered by recorded reasoning or assistant messages across the selected projects. It still includes background tasks. Neither measure proves the user or every agent was idle.
- **exclusiveMs** counts time when only one tool family was active and no model work was visible. The 10× scenario shortens every invocation in just that family to one tenth, rounded up to a millisecond. It holds all starts and other spans fixed, then recomputes the union with visible model work. The reduction is a sensitivity estimate. It cannot predict task completion times, and estimates from different families need separate interpretation.
- **reportedFailures** counts explicit failed statuses for commands, MCP and collaboration calls. A zero can mean status was unavailable. Percentiles use nearest rank, including zero-length calls.

## Coverage and limits

The source is the latest 400 unarchived threads from recognized native Codex clients updated since the start date. Only completed turns wholly inside the window qualify. The report uses the count of distinct working directory strings for projects. It omits third-party clients, T3 working paths, archived threads, and turns without a usable envelope. For other clients use their supported activity interfaces.

Whole-second turn boundaries include the final fractional second. **turnEnvelopeMs** merges those windows. The report rejects invalid or out-of-turn item times and deduplicates by turn and item ID, keeping the first valid record. Separate calls with identical arguments are still separate observations. The report never infers retries or duration from adjacent timestamps.

The fixed tool families cover commands, MCP, web searches, image generation, collaboration and sleeps. SQLite projects only a wait predicate and a failure predicate from tool payloads. Commands, prompts, tool arguments, results, thread IDs and paths never appear in the report.
