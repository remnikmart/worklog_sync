import argparse
import sys
from datetime import datetime, timedelta

import requests as rq

from log_parser import build_rows, validate_rows, validate_total, process_log, ask_date, ask_step


CLOCKIFY_BASE = 'https://api.clockify.me/api/v1'


class Clockify:
    @staticmethod
    def _headers(key):
        return {'x-api-key': key, 'Content-Type': 'application/json'}

    @staticmethod
    def get(key, url):
        r = rq.get(url, headers=Clockify._headers(key))
        r.raise_for_status()
        return r.json()

    @staticmethod
    def post(key, url, payload):
        r = rq.post(url, headers=Clockify._headers(key), json=payload)
        r.raise_for_status()
        return r.json()

    @staticmethod
    def get_workspace_id(key):
        workspaces = Clockify.get(key, f'{CLOCKIFY_BASE}/workspaces')
        return workspaces[0]['id']

    @staticmethod
    def get_client_id(key, workspace_id, client_name):
        clients = Clockify.get(key, f'{CLOCKIFY_BASE}/workspaces/{workspace_id}/clients?name={client_name}')
        match = next((c for c in clients if c['name'] == client_name), None)
        if not match:
            print(f"ERROR: Clockify client '{client_name}' not found")
            sys.exit(1)
        return match['id']

    @staticmethod
    def get_projects(key, workspace_id, client_id):
        return Clockify.get(key, f'{CLOCKIFY_BASE}/workspaces/{workspace_id}/projects?clients={client_id}&archived=false&page-size=500')

    @staticmethod
    def find_task(key, workspace_id, project_id, task_id):
        """Return the Clockify task whose name starts with task_id, or None."""
        tasks = Clockify.get(key, f'{CLOCKIFY_BASE}/workspaces/{workspace_id}/projects/{project_id}/tasks?name={task_id}&page-size=100')
        return next((t for t in tasks if t['name'].split()[0].upper() == task_id.upper()), None)

    @staticmethod
    def create_task(key, workspace_id, project_id, name):
        return Clockify.post(key, f'{CLOCKIFY_BASE}/workspaces/{workspace_id}/projects/{project_id}/tasks', {'name': name})

    @staticmethod
    def create_time_entry(key, workspace_id, payload):
        return Clockify.post(key, f'{CLOCKIFY_BASE}/workspaces/{workspace_id}/time-entries', payload)


def upload_log(date_str, propagated, cfg):
    key = open(cfg['clockify_key_file']).readline().strip()
    workspace_id = Clockify.get_workspace_id(key)
    client_id = Clockify.get_client_id(key, workspace_id, cfg['clockify_client'])
    projects = Clockify.get_projects(key, workspace_id, client_id)
    project_by_prefix = {p['name'].upper(): p for p in projects}

    loggable = [(r[0], r[1], r[3], r[4]) for r in propagated if not r[5]]

    print("Resolving tasks...")
    task_map = {}
    for _, _, task_id, whats_done in loggable:
        if task_id in task_map:
            continue
        prefix = task_id.split('-')[0].upper()
        project = project_by_prefix.get(prefix)
        if not project:
            print(f"ERROR: No Clockify project found for prefix '{prefix}' (task {task_id})")
            sys.exit(1)
        project_id = project['id']
        existing = Clockify.find_task(key, workspace_id, project_id, task_id)
        if existing:
            task_map[task_id] = (project_id, existing['id'])
            print(f"  Found:   {existing['name']}")
        else:
            created = Clockify.create_task(key, workspace_id, project_id, task_id)
            task_map[task_id] = (project_id, created['id'])
            print(f"  Created: {created['name']}")

    utc_offset = cfg.get('utc_offset_hours', 0)
    print("Uploading time entries...")
    for start_str, end_str, task_id, whats_done in loggable:
        project_id, clockify_task_id = task_map[task_id]
        start_dt = datetime.strptime(f'{date_str} {start_str}', '%Y-%m-%d %H:%M') - timedelta(hours=utc_offset)
        end_dt   = datetime.strptime(f'{date_str} {end_str}',   '%Y-%m-%d %H:%M') - timedelta(hours=utc_offset)
        Clockify.create_time_entry(key, workspace_id, {
            'start':       start_dt.strftime('%Y-%m-%dT%H:%M:%SZ'),
            'end':         end_dt.strftime('%Y-%m-%dT%H:%M:%SZ'),
            'description': whats_done,
            'projectId':   project_id,
            'taskId':      clockify_task_id,
        })
        print(f"  {start_str}-{end_str}: {task_id} {whats_done}")

    print("Done.")


STEPS = ['map', 'upload']


def parse_args():
    parser = argparse.ArgumentParser(
        description='Transform an Obsidian day log into Clockify time entries.'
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
        help='Step to run: map=process & map log, upload=upload to Clockify',
    )
    return parser.parse_args()


def run(date_str, step):
    if step == 'map':
        process_log(date_str)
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
#        upload_log(date_str, propagated, cfg)


if __name__ == '__main__':
    args = parse_args()
    if args.date is None and args.step is None:
        run(ask_date(), ask_step(STEPS))
    else:
        run(args.date, args.step or STEPS[0])
