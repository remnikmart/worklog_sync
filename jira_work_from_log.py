import argparse
import sys
from datetime import datetime

from atlassian import Jira as JiraClient

from log_parser import build_rows, validate_rows, validate_total, process_log, ask_date, ask_step


class Jira:
    def __init__(self, url, username, password):
        self._client = JiraClient(url=url, username=username, password=password, cloud=True)

    def post_worklog(self, issue_key, started, time_spent_seconds, comment):
        return self._client.issue_worklog(issue_key, started, time_spent_seconds, comment=comment)


def group_for_jira(date_str, propagated, utc_offset_hours):
    """
    Aggregate non-skip rows by task_id.
    Returns list of (task_id, started_str, total_seconds, comment).
    comment is a multiline breakdown: "<whats_done>: H:MM" per source entry.
    started_str uses ISO 8601 with timezone: 2026-01-01T09:00:00.000+0300
    """
    groups = {}
    for start, end, dur, task_id, whats_done, is_skip, _ in propagated:
        if is_skip:
            continue
        mins = int(
            (datetime.strptime(end, '%H:%M') - datetime.strptime(start, '%H:%M')).total_seconds() / 60
        )
        if task_id not in groups:
            groups[task_id] = {'start': start, 'desc_mins': {}}
        desc_mins = groups[task_id]['desc_mins']
        desc_mins[whats_done] = desc_mins.get(whats_done, 0) + mins

    sgn = '+' if utc_offset_hours >= 0 else '-'
    offset_str = f"{sgn}{abs(utc_offset_hours):02d}00"
    result = []
    for task_id, g in groups.items():
        start_dt = datetime.strptime(f'{date_str} {g["start"]}', '%Y-%m-%d %H:%M')
        started = start_dt.strftime(f'%Y-%m-%dT%H:%M:%S.000{offset_str}')
        total_seconds = sum(mins * 60 for mins in g['desc_mins'].values())
        lines = [f"{desc}: {mins // 60}:{mins % 60:02d}" for desc, mins in g['desc_mins'].items()]
        comment = '\n'.join(lines)
        result.append((task_id, started, total_seconds, comment))
    return result


def _fmt_seconds(total_seconds):
    h = total_seconds // 3600
    m = (total_seconds % 3600) // 60
    return f"{h}h{m:02d}m"


def _show_jira_preview(date_str, propagated, cfg):
    groups = group_for_jira(date_str, propagated, cfg.get('utc_offset_hours', 0))
    if not groups:
        return
    print()
    print("Grouped for JIRA upload:")
    for task_id, started, total_seconds, comment in groups:
        print(f"  {task_id}: {_fmt_seconds(total_seconds)}")
        for line in comment.split('\n'):
            print(f"    {line}")


def upload_log(date_str, propagated, cfg):
    with open(cfg['jira_creds_file']) as f:
        username = f.readline().strip()
        password = f.readline().strip()
    jira = Jira(cfg['jira_url'], username, password)

    utc_offset = cfg.get('utc_offset_hours', 0)
    groups = group_for_jira(date_str, propagated, utc_offset)
    if not groups:
        print("Nothing to upload.")
        return

    print("Uploading worklogs to JIRA...")
    for task_id, started, total_seconds, comment in groups:
        jira.post_worklog(task_id, started, total_seconds, comment)
        print(f"  {task_id}: {_fmt_seconds(total_seconds)}")
        for line in comment.split('\n'):
            print(f"    {line}")
    print("Done.")


STEPS = ['map', 'upload']


def parse_args():
    parser = argparse.ArgumentParser(
        description='Transform an Obsidian day log into JIRA worklogs.'
    )
    parser.add_argument(
        '--date', '-d',
        metavar='YYYY-MM-DD',
        default=None,
        help='Date of the log file (default: today)',
    )
    parser.add_argument(
        '--step', '-s',
        choices=STEPS,
        default=None,
        help='Step to run: map=process & map log, upload=upload to JIRA',
    )
    return parser.parse_args()


def run(date_str, step):
    if step == 'map':
        date_str, propagated, cfg = process_log(date_str)
        _show_jira_preview(date_str, propagated, cfg)
    elif step == 'upload':
        date_str, propagated, cfg = build_rows(date_str)
        invalid = validate_rows(propagated)
        total_err = validate_total(propagated, cfg)
        if invalid or total_err:
            print("Validation failed:")
            for start, reason, raw in invalid:
                print(f"  {start} [{reason}]: {raw}")
            if total_err:
                print(f"  {total_err}")
            sys.exit(1)
        upload_log(date_str, propagated, cfg)


if __name__ == '__main__':
    args = parse_args()
    if args.date is None and args.step is None:
        run(ask_date(), ask_step(STEPS))
    else:
        run(args.date, args.step or STEPS[0])
