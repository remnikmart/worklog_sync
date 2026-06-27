# clockify_from_log & jira_work_from_log

Two companion CLI tools that convert plain-text daily log files into time entries:

- **`clockify_from_log.py`** — posts individual time entries to [Clockify](https://clockify.me/) via the Clockify API.
- **`jira_work_from_log.py`** — posts aggregated worklogs to JIRA via the Atlassian API.

Both tools share the same log file format and mapping rules. Only the upload destination and grouping behaviour differ.

---

## Log file format

Both tools read plain-text files named by date, located at:

```
<daily_path>/<YYYY-MM-DD>.md
```

The `.md` extension is a convention — the content can be plain text or Markdown; the parser only cares about lines that start with a timestamp. [Obsidian Daily Notes](https://help.obsidian.md/Plugins/Daily+notes) is one example of a tool that produces such files, but any editor or script that writes one file per day in this naming scheme works.

Only lines that start with a 24-hour timestamp are meaningful. Everything else (headers, free-text notes, URLs) is ignored.

```
# 2026-05-15

## Log

08:55 Day planning
09:12 [[CORE-101]] Backend refactoring
10:12 Admin. Update CI pipeline
12:33 Lunch
13:00 Team sync
13:21 [[CORE-202]]
16:20 [[CORE-202]]
18:30
```

### Timing rules

- Each record marks the **start** of an activity; it ends at the next record's timestamp.
- The last record of the day ends at `default_end_time` (configurable, default `19:00`), unless it starts after that time, in which case a fixed duration of `default_last_duration_minutes` (default `60`) is added.
- A bare timestamp (no text) is treated as a skip — see rule 2 below. If it is the **last** record, it acts as a day terminator: the preceding entry ends at that timestamp, and no further time is added.
- If two consecutive timestamps go backwards (typo), the duration is flagged as `[Xh YYm OVERLAP]` and the entry blocks upload.

---

## Record content and mapping rules

The text after the timestamp is mapped to `<task_id> <whats_done>`. All matching is **case-insensitive**.

A task ID has the format `<PROJECT>-<NUMBER>`, where `PROJECT` must be one of the values in `known_projects` (e.g. `CORE`, `OPS`). Wiki-link wrappers `[[...]]` are stripped before matching.

The rules are applied in order:

### 1. Record starts with a task ID

```
09:12 [[CORE-101]] Backend refactoring
13:58 CORE-303 rebase and merge
15:22 [[CORE-101]]
```

The task ID is extracted, the remaining text is the `whats_done` and is looked up in the `whats_done` mapping dictionary. If not found, it is used as-is. If `whats_done` is empty, description propagation applies (see below).

### 2. Skip — bare line or skip keyword

```
12:33 Lunch
18:30
```

A bare timestamp (no text) or a line whose text matches a `skip` keyword is excluded from the log entirely — no time entry is created. If the bare timestamp is the last record in the file, it terminates the day at that time.

### 3. Whole text matches a `full` mapping

```
08:55 Day planning  →  OPS-10 Day planning and time check
13:00 Team sync     →  OPS-20 Team standup meeting
```

The mapping provides a complete `<task_id> <whats_done>` result.

### 4. Text starts with a `prefix` keyword

```
10:12 Admin. Update CI pipeline      →  OPS-10 Update CI pipeline
14:53 Admin: move to shared tracker  →  OPS-10 move to shared tracker
```

The keyword is stripped (along with any trailing `:`, `.`, or space), and the remainder becomes `whats_done`. The remainder is also looked up in the `whats_done` mapping.

### 5. No match — shown as `[UNMAPPED]`

Entries that do not match any rule are displayed as `[UNMAPPED] <original text>`. They block the **upload** step until fixed.

### Description propagation

If a task ID appears more than once in a day and a later occurrence has no `whats_done` (e.g. `[[CORE-202]]` alone), it inherits the description from the most recent occurrence of the same task that did have one. The chain propagates: each occurrence passes its description forward.

---

## Configuration

All configuration lives in `mapping.json` next to the scripts. It has a `config` block and four mapping dictionaries shared by both tools. A `mapping.example.json` file with placeholder values is provided as a starting point.

```jsonc
{
  "config": {
    "daily_path": "C:\\Users\\...\\daily",               // folder containing YYYY-MM-DD.md files
    "known_projects": ["CORE", "OPS", "FEAT", "FIX"],    // valid task ID prefixes
    "default_end_time": "19:00",                         // end time for the last log entry
    "default_last_duration_minutes": 60,                 // fallback if last entry starts after default_end_time
    "utc_offset_hours": 1,                               // local timezone offset from UTC
    "required_hours": 8,                                 // optional: total non-skip time must equal this (e.g. 7.5 for 7h30m); omit or set to null to disable

    // clockify_from_log.py
    "clockify_key_file": "C:\\...\\clockify_api.txt",    // path to file containing the Clockify API key
    "clockify_client": "Acme Corp",                      // Clockify client name used to filter projects

    // jira_work_from_log.py
    "jira_url": "https://<your-org>.atlassian.net/",     // Atlassian Cloud instance URL
    "jira_creds_file": "C:\\...\\jira_creds.txt"         // path to file: line 1 = email, line 2 = API token
  },

  "full": {
    "day planning": "OPS-10 Day planning and time check",
    "team sync":    "OPS-20 Team standup meeting"
  },

  "prefix": {
    "admin": "OPS-10"
  },

  "skip": ["lunch", "break"],

  "whats_done": {
    "review":           "Code review",
    "merge":            "Task merge",
    "rebase and merge": "Rebase and merge"
  }
}
```

All keys in `full`, `prefix`, and `whats_done` are matched case-insensitively. `skip` entries are also case-insensitive.

---

## clockify_from_log.py

Uploads one Clockify time entry per non-skipped log record, preserving exact start and end times.

### Usage

Requires Python 3.9+, `requests` package.

```
.\Scripts\python.exe clockify_from_log.py [--date YYYY-MM-DD] [--step {map,upload}]
```

| Argument | Short | Default | Description |
|---|---|---|---|
| `--date` | `-d` | today | Date of the log file to process |
| `--step` | `-s` | `map` | `map` = preview mappings; `upload` = validate and push to Clockify |

### Interactive mode

Run without any arguments to be prompted:

```
.\Scripts\python.exe clockify_from_log.py
Date [Enter=today, 1=yesterday, 2=two days ago, or YYYY-MM-DD]: 1
  1. map
  2. upload
Step [1]:
```

Enter a positive integer for a relative offset from today (1 = yesterday, 2 = two days ago), or a `YYYY-MM-DD` string for an absolute date. Press Enter for today.

### Examples

```bash
# Preview today's log
.\Scripts\python.exe clockify_from_log.py

# Preview a specific date
.\Scripts\python.exe clockify_from_log.py -d 2026-05-15

# Upload a specific date
.\Scripts\python.exe clockify_from_log.py -d 2026-05-15 -s upload
```

### map output

```
Log for 2026-05-15
============================================================
08:55-09:12 (0h17m): OPS-10 Day planning and time check
09:12-10:12 (1h00m): CORE-101 Backend refactoring
10:12-10:27 (0h15m): OPS-10 Update CI pipeline
12:33-13:00 (0h27m): [SKIP]
13:00-13:21 (0h21m): OPS-20 Team standup meeting
13:21-14:00 (0h39m): [UNMAPPED] some unrecognised text
14:00-14:00 (0h00m): [SKIP]

Mapped: 4, Unmapped: 1, Skipped: 2, Overlaps: 0
Total to log: 2h42m
Entries need fixing before upload:
  13:21 [not mapped]: some unrecognised text
```

### upload behaviour

Before uploading, every non-skipped entry is validated to have both a task ID and a description, no overlap errors are present, and — if `required_hours` is set — the total non-skip time equals that value exactly. If any checks fail, the upload is aborted:

```
Validation failed:
  13:21 [not mapped]: some unrecognised text
  14:05 [time overlap]: [[CORE-303]] Backend refactoring
  Total 7h42m does not match required 8h00m
```

For each unique task ID in the log the script looks up the corresponding Clockify project (matched by prefix) and either finds the existing task or creates a new one. Then it creates one time entry per log record, with the `whats_done` text as the description.

---

## jira_work_from_log.py

Posts worklogs to JIRA. Unlike the Clockify tool, entries are **grouped by task ID** before upload — all time spent on the same ticket in a day is submitted as a single worklog with a per-activity time breakdown in the comment. This avoids scattered worklog fragments on the JIRA issue.

### Usage

Requires Python 3.9+, `atlassian-python-api` package.

```
.\Scripts\python.exe jira_work_from_log.py [--date YYYY-MM-DD] [--step {map,upload}]
```

| Argument | Short | Default | Description |
|---|---|---|---|
| `--date` | `-d` | today | Date of the log file to process |
| `--step` | `-s` | `map` | `map` = preview mappings and JIRA grouping; `upload` = validate and post to JIRA |

### Interactive mode

Same as `clockify_from_log.py` — run without arguments to be prompted for date and step.

### Examples

```bash
# Preview today's log
.\Scripts\python.exe jira_work_from_log.py

# Preview a specific date
.\Scripts\python.exe jira_work_from_log.py -d 2026-05-15

# Upload a specific date
.\Scripts\python.exe jira_work_from_log.py -d 2026-05-15 -s upload
```

### map output

The `map` step shows the same per-entry table as `clockify_from_log.py`, followed by a preview of how entries will be grouped for upload:

```
Log for 2026-05-15
============================================================
08:55-09:12 (0h17m): OPS-10 Day planning and time check
09:12-10:12 (1h00m): CORE-101 Backend refactoring
10:12-10:27 (0h15m): OPS-10 Update CI pipeline
12:33-13:00 (0h27m): [SKIP]
13:00-13:21 (0h21m): OPS-20 Team standup meeting
13:21-16:20 (2h59m): CORE-202 Backend refactoring
16:20-18:30 (2h10m): CORE-202 Backend refactoring
18:30-18:30 (0h00m): [SKIP]

Mapped: 6, Unmapped: 0, Skipped: 2, Overlaps: 0
Total to log: 6h52m

Grouped for JIRA upload:
  OPS-10: 0h32m
    Day planning and time check: 0:17
    Update CI pipeline: 0:15
  CORE-101: 1h00m
    Backend refactoring: 1:00
  OPS-20: 0h21m
    Team standup meeting: 0:21
  CORE-202: 5h09m
    Backend refactoring: 2:59
    Backend refactoring: 2:10
```

### upload behaviour

Validation works the same way as `clockify_from_log.py` — unmapped entries, time overlaps, and `required_hours` mismatch all block upload. Once validated, one worklog is posted per unique task ID. The worklog comment contains the per-activity breakdown, matching the preview:

```
Uploading worklogs to JIRA...
  OPS-10: 0h32m
    Day planning and time check: 0:17
    Update CI pipeline: 0:15
  CORE-101: 1h00m
    Backend refactoring: 1:00
  OPS-20: 0h21m
    Team standup meeting: 0:21
  CORE-202: 5h09m
    Backend refactoring: 2:59
    Backend refactoring: 2:10
Done.
```
