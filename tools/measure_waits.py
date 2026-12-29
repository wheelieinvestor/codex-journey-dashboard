#!/usr/bin/env python3
"""Measure overlapping native Codex calls locally. Emit aggregate counts and times only."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
import sqlite3


# Opt in to known native clients only. Other clients need their own supported APIs.
THREADS = """
    SELECT id, cwd FROM threads
    WHERE archived = 0 AND updated_at >= ?
      AND originator IN ('Codex Desktop', 'codex-tui', 'codex_exec',
                         'codex-relay', 'codex-chrome-extension-sidepanel')
      AND cwd NOT LIKE '%/.t3/%' AND rollout_path NOT LIKE '%/.t3/%'
    ORDER BY updated_at DESC, id LIMIT 400
"""
TURNS = """
    SELECT turn_id, started_at, completed_at FROM thread_turns
    WHERE thread_id = ? AND status = 'completed'
      AND started_at >= ? AND completed_at < ? AND completed_at >= started_at
"""
# Project two fixed predicates in SQLite. Never return commands, arguments or results.
ITEMS = """
    SELECT turn_id, item_id, started_at_ms, completed_at_ms,
           CASE WHEN item_type = 'collabAgentToolCall'
                     AND json_extract(item_json, '$.tool') IN ('wait', 'waitAgent', 'wait_agent')
                THEN 'agentWait' ELSE item_type END,
           CASE WHEN item_type IN ('commandExecution', 'mcpToolCall', 'collabAgentToolCall')
                THEN json_extract(item_json, '$.status') = 'failed' ELSE 0 END
    FROM thread_items WHERE thread_id = ?
      AND item_type IN ('commandExecution', 'mcpToolCall', 'webSearch', 'imageGeneration',
                        'collabAgentToolCall', 'sleep', 'reasoning', 'agentMessage')
"""
WORK = {'reasoning', 'agentMessage'}


def open_db(path):
    con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
    con.execute('PRAGMA query_only=ON')
    con.execute('PRAGMA temp_store=MEMORY')
    return con


def union_ms(spans):
    end = total = 0
    for start, stop in sorted(spans):
        total += max(0, stop - max(start, end))
        end = max(end, stop)
    return total


def summarize(calls, work):
    groups = defaultdict(list)
    failures = Counter()
    for kind, start, end, failed in calls:
        groups[kind].append((start, end))
        failures[kind] += int(bool(failed))

    spans = [span for group in groups.values() for span in group]
    occupied = union_ms(spans + work)
    families = {}
    for kind, group in sorted(groups.items()):
        others = work + [span for key, values in groups.items() if key != kind for span in values]
        shorter = [(a, a + math.ceil((b - a) / 10)) for a, b in group]
        durations = sorted(b - a for a, b in group)
        families[kind] = {
            'calls': len(group),
            'reportedFailures': failures[kind],
            'p50Ms': durations[math.ceil(.50 * len(group)) - 1],
            'p95Ms': durations[math.ceil(.95 * len(group)) - 1],
            'unionMs': union_ms(group),
            'exclusiveMs': occupied - union_ms(others),
            'modeledReductionAt10xMs': occupied - union_ms(others + shorter),
        }
    explicit = groups.get('sleep', []) + groups.get('agentWait', [])
    return {
        'calls': len(calls),
        'sumMs': sum(end - start for start, end in spans),
        'unionMs': union_ms(spans),
        'withoutVisibleModelWorkMs': occupied - union_ms(work),
        'explicitWaitMs': union_ms(explicit),
        'families': families,
    }


def measure(home, since, until):
    skipped = Counter()
    calls, work, turns = [], [], []
    seen, projects = set(), set()
    threads = 0
    with closing(open_db(home / 'state_5.sqlite')) as state, \
            closing(open_db(home / 'thread_history_1.sqlite')) as history:
        for thread, project in state.execute(THREADS, (since,)):
            # Turn times are in whole seconds. Admit the final fractional second.
            bounds = {key: (a * 1000, min(b + 1, until) * 1000)
                      for key, a, b in history.execute(TURNS, (thread, since, until))}
            if not bounds:
                continue
            threads += 1
            projects.add(project)
            turns.extend(bounds.values())
            for turn, item, start, end, kind, failed in history.execute(ITEMS, (thread,)):
                if turn not in bounds:
                    continue
                low, high = bounds[turn]
                if not item or not isinstance(start, int) or not isinstance(end, int) or end < start:
                    skipped['invalid'] += 1
                elif start < low or end > high:
                    skipped['outsideTurn'] += 1
                elif (turn, item) in seen:
                    skipped['duplicate'] += 1
                else:
                    seen.add((turn, item))
                    if kind in WORK:
                        work.append((start, end))
                    else:
                        calls.append((kind, start, end, failed))
    return {
        'threads': threads, 'projects': len(projects), 'turns': len(turns),
        'turnEnvelopeMs': union_ms(turns), 'skippedItems': dict(skipped),
        **summarize(calls, work),
    }


def midnight(day):
    return int(datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).timestamp())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--codex-home', type=Path, required=True)
    parser.add_argument('--since', type=date.fromisoformat, required=True, help='First UTC date')
    parser.add_argument('--until', type=date.fromisoformat, required=True, help='Exclusive UTC date')
    args = parser.parse_args()
    if args.until <= args.since:
        parser.error('--until must follow --since')
    try:
        result = measure(args.codex_home, midnight(args.since), midnight(args.until))
    except (sqlite3.Error, OSError):
        parser.exit(1, 'Cannot read compatible Codex timing metadata. Check the local databases.\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
