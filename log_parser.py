import re
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

RED   = "\033[31m"
GREEN = "\033[32m"
RESET = "\033[0m"

def _red(s):   return f"{RED}{s}{RESET}"
def _green(s): return f"{GREEN}{s}{RESET}"


MAPPING_FILE = Path(__file__).parent / 'mapping.json'
TIME_ENTRY_RE = re.compile(r'^(\d{2}:\d{2})\s*(.*)')


def load_config_and_mapping():
    defaults = {
        'daily_path': '.',
        'known_projects': ['TST'],
        'default_end_time': '19:00',
        'default_last_duration_minutes': 60,
    }
    if not MAPPING_FILE.exists():
        return defaults, {}
    with open(MAPPING_FILE, encoding='utf-8') as f:
        data = json.load(f)
    cfg = {**defaults, **data.get('config', {})}
    mapping = {k: v for k, v in data.items() if k != 'config'}
    return cfg, mapping


def strip_wiki_links(text):
    return re.sub(r'\[\[([^\]]+)\]\]', r'\1', text)


def parse_task_id(text, task_id_re):
    """Return (task_id, rest) if text starts with a known task id, else None."""
    m = task_id_re.match(text.strip())
    if m:
        task_id = f"{m.group(1).upper()}-{m.group(2)}"
        rest = text[m.end():].strip()
        return task_id, rest
    return None


def map_entry(raw_text, mapping, task_id_re):
    """
    Map a log entry to (task_id, whats_done, is_skip).
    task_id/whats_done are None when unmapped or skipped.
    """
    text = strip_wiki_links(raw_text.strip())
    if not text:
        return None, None, True
    text_lower = text.lower()

    full_map = {k.lower(): v for k, v in mapping.get('full', {}).items()}
    prefix_map = {k.lower(): v for k, v in mapping.get('prefix', {}).items()}
    skip_set = {s.lower() for s in mapping.get('skip', [])}
    done_map = {k.lower(): v for k, v in mapping.get('whats_done', {}).items()}

    parsed = parse_task_id(text, task_id_re)
    if parsed:
        task_id, whats_done = parsed
        if whats_done:
            whats_done = done_map.get(whats_done.lower(), whats_done)
        return task_id, whats_done, False

    if text_lower in skip_set:
        return None, None, True

    if text_lower in full_map:
        mapped = full_map[text_lower]
        parsed_mapped = parse_task_id(mapped, task_id_re)
        if parsed_mapped:
            return parsed_mapped[0], parsed_mapped[1], False
        return None, mapped, False

    for keyword, task_id in prefix_map.items():
        if text_lower.startswith(keyword):
            rest = text[len(keyword):].lstrip(':. ')
            if rest:
                whats_done = done_map.get(rest.lower(), rest)
            else:
                whats_done = ''
            return task_id, whats_done, False

    return None, text, False


def parse_log_file(file_path):
    """Return list of (time_str, raw_text) for every time-stamped entry."""
    entries = []
    with open(file_path, encoding='utf-8') as f:
        for line in f:
            m = TIME_ENTRY_RE.match(line.rstrip())
            if m:
                entries.append((m.group(1), m.group(2).strip()))
    return entries


def end_time_for(start_str, next_start_str, default_end_time, default_last_duration_minutes):
    """Return the end time string for an entry."""
    if next_start_str:
        return next_start_str
    start = datetime.strptime(start_str, '%H:%M')
    default_end = datetime.strptime(default_end_time, '%H:%M')
    if start >= default_end:
        end = start + timedelta(minutes=default_last_duration_minutes)
    else:
        end = default_end
    return end.strftime('%H:%M')


def fmt_duration(start_str, end_str):
    start = datetime.strptime(start_str, '%H:%M')
    end = datetime.strptime(end_str, '%H:%M')
    mins = int((end - start).total_seconds() / 60)
    if mins < 0:
        return f"[{abs(mins) // 60}h{abs(mins) % 60:02d}m OVERLAP]"
    return f"{mins // 60}h{mins % 60:02d}m"


def build_rows(date_str):
    """Load and map the log for date_str. Returns (date_str, rows, cfg) or exits on error."""
    if date_str is None:
        date_str = date.today().strftime('%Y-%m-%d')

    cfg, mapping = load_config_and_mapping()
    daily_path = Path(cfg['daily_path'])

    log_file = daily_path / f'{date_str}.md'
    if not log_file.exists():
        print(f"Log file not found: {log_file}")
        sys.exit(1)

    task_id_re = re.compile(
        r'^(' + '|'.join(cfg['known_projects']) + r')-(\d+)',
        re.IGNORECASE,
    )
    default_end_time = cfg['default_end_time']
    default_last_duration_minutes = cfg['default_last_duration_minutes']

    entries = parse_log_file(log_file)
    if not entries:
        print("No time log entries found.")
        sys.exit(0)

    rows = []
    for i, (start, raw) in enumerate(entries):
        task_id, whats_done, is_skip = map_entry(raw, mapping, task_id_re)
        is_last = i + 1 == len(entries)
        next_start = entries[i + 1][0] if not is_last else None
        if is_last and is_skip:
            end = start
        else:
            end = end_time_for(start, next_start, default_end_time, default_last_duration_minutes)
        dur = fmt_duration(start, end)
        rows.append((start, end, dur, task_id, whats_done, is_skip, raw))

    propagated = propagate_descriptions(rows)
    return date_str, propagated, cfg


def propagate_descriptions(rows):
    last_desc = {}
    result = []
    for start, end, dur, task_id, whats_done, is_skip, raw in rows:
        if task_id and not whats_done and task_id in last_desc:
            whats_done = last_desc[task_id]
        if task_id and whats_done:
            last_desc[task_id] = whats_done
        result.append((start, end, dur, task_id, whats_done, is_skip, raw))
    return result


def validate_rows(propagated):
    """Return list of (start, reason, raw) for every row that blocks upload."""
    invalid = []
    for start, end, dur, task_id, whats_done, is_skip, raw in propagated:
        if 'OVERLAP' in dur:
            invalid.append((start, 'time overlap', raw))
        elif not is_skip and (not task_id or not whats_done):
            invalid.append((start, 'not mapped', raw))
    return invalid


def validate_total(propagated, cfg):
    """Return an error string if required_hours is set and total doesn't match, else None."""
    required = (cfg or {}).get('required_hours')
    if not required:
        return None
    total_mins = sum(
        int((datetime.strptime(r[1], '%H:%M') - datetime.strptime(r[0], '%H:%M')).total_seconds() / 60)
        for r in propagated if not r[5]
    )
    required_mins = round(required * 60)
    if total_mins != required_mins:
        ah, am = total_mins // 60, total_mins % 60
        rh, rm = required_mins // 60, required_mins % 60
        return f"Total {ah}h{am:02d}m does not match required {rh}h{rm:02d}m"
    return None


def display_log(date_str, propagated, cfg=None):
    """Print the per-entry mapping table and summary."""
    issues = validate_rows(propagated)
    total_err = validate_total(propagated, cfg)

    print(f"Log for {date_str}")
    print('=' * 60)

    for start, end, dur, task_id, whats_done, is_skip, raw in propagated:
        if is_skip:
            label = '[SKIP]'
        elif task_id and whats_done:
            label = f'{task_id} {whats_done}'
        elif task_id:
            label = f'{task_id} {_red("[no description]")}'
        else:
            label = f'{_red("[UNMAPPED]")} {whats_done or raw}'
        dur_str = _red(dur) if 'OVERLAP' in dur else dur
        print(f"{start}-{end} ({dur_str}): {label}")

    print()

    n_mapped = sum(1 for r in propagated if not r[5] and r[3])
    n_skipped = sum(1 for r in propagated if r[5])
    n_unmapped = sum(1 for r in propagated if not r[5] and not r[3])
    n_overlap = sum(1 for r in propagated if 'OVERLAP' in r[2])
    print(f"Mapped: {n_mapped}, Unmapped: {n_unmapped}, Skipped: {n_skipped}, Overlaps: {n_overlap}")

    total_mins = sum(
        int((datetime.strptime(r[1], '%H:%M') - datetime.strptime(r[0], '%H:%M')).total_seconds() / 60)
        for r in propagated if not r[5]
    )
    total_str = f"Total to log: {total_mins // 60}h{total_mins % 60:02d}m"
    print(_green(total_str) if not (issues or total_err) else total_str)

    if issues or total_err:
        print("Entries need fixing before upload:")
        for start, reason, raw in issues:
            print(f"  {start} {_red(f'[{reason}]')}: {raw}")
        if total_err:
            print(f"  {_red(total_err)}")


def process_log(date_str=None):
    date_str, propagated, cfg = build_rows(date_str)
    display_log(date_str, propagated, cfg)
    return date_str, propagated, cfg


def ask_date():
    today = date.today()
    raw = input("Date [Enter=today, 1=yesterday, 2=two days ago, or YYYY-MM-DD]: ").strip()
    if not raw:
        return today.strftime('%Y-%m-%d')
    if re.fullmatch(r'\d+', raw):
        return (today - timedelta(days=int(raw))).strftime('%Y-%m-%d')
    return raw


def ask_step(steps):
    for i, name in enumerate(steps, 1):
        print(f"  {i}. {name}")
    raw = input("Step [1]: ").strip()
    idx = int(raw) - 1 if raw.isdigit() else 0
    return steps[max(0, min(idx, len(steps) - 1))]
