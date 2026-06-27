import re
import pytest
from log_parser import (
    strip_wiki_links,
    parse_task_id,
    map_entry,
    end_time_for,
    fmt_duration,
    propagate_descriptions,
    validate_rows,
    validate_total,
    parse_log_file,
)

PROJECTS = ['CORE', 'OPS', 'FEAT']
TASK_ID_RE = re.compile(r'^(' + '|'.join(PROJECTS) + r')-(\d+)', re.IGNORECASE)

MAPPING = {
    'full': {
        'day planning': 'OPS-10 Day planning and time check',
        'team sync': 'OPS-20 Team standup meeting',
    },
    'prefix': {
        'admin': 'OPS-10',
    },
    'skip': ['lunch', 'break'],
    'whats_done': {
        'review': 'Code review',
        'merge': 'Task merge',
    },
}


# --- strip_wiki_links ---

def test_strip_wiki_links_removes_brackets():
    assert strip_wiki_links('[[CORE-101]]') == 'CORE-101'

def test_strip_wiki_links_with_trailing_text():
    assert strip_wiki_links('[[CORE-101]] Backend refactoring') == 'CORE-101 Backend refactoring'

def test_strip_wiki_links_no_brackets():
    assert strip_wiki_links('CORE-101 Backend refactoring') == 'CORE-101 Backend refactoring'

def test_strip_wiki_links_plain_text():
    assert strip_wiki_links('Day planning') == 'Day planning'


# --- parse_task_id ---

def test_parse_task_id_basic():
    assert parse_task_id('CORE-101 Backend refactoring', TASK_ID_RE) == ('CORE-101', 'Backend refactoring')

def test_parse_task_id_uppercase():
    assert parse_task_id('core-101 fix', TASK_ID_RE) == ('CORE-101', 'fix')

def test_parse_task_id_no_description():
    assert parse_task_id('CORE-101', TASK_ID_RE) == ('CORE-101', '')

def test_parse_task_id_no_match():
    assert parse_task_id('Day planning', TASK_ID_RE) is None

def test_parse_task_id_unknown_project():
    assert parse_task_id('UNKNOWN-101 something', TASK_ID_RE) is None


# --- map_entry ---

class TestMapEntry:
    def test_task_id_with_description(self):
        assert map_entry('CORE-101 Backend refactoring', MAPPING, TASK_ID_RE) == ('CORE-101', 'Backend refactoring', False)

    def test_task_id_with_wiki_link(self):
        assert map_entry('[[CORE-101]] Backend refactoring', MAPPING, TASK_ID_RE) == ('CORE-101', 'Backend refactoring', False)

    def test_task_id_whats_done_mapped(self):
        assert map_entry('CORE-101 review', MAPPING, TASK_ID_RE) == ('CORE-101', 'Code review', False)

    def test_task_id_whats_done_mapped_case_insensitive(self):
        assert map_entry('CORE-101 Review', MAPPING, TASK_ID_RE) == ('CORE-101', 'Code review', False)

    def test_task_id_no_description(self):
        assert map_entry('[[CORE-101]]', MAPPING, TASK_ID_RE) == ('CORE-101', '', False)

    def test_skip_keyword(self):
        assert map_entry('Lunch', MAPPING, TASK_ID_RE) == (None, None, True)

    def test_skip_keyword_case_insensitive(self):
        assert map_entry('LUNCH', MAPPING, TASK_ID_RE) == (None, None, True)

    def test_bare_timestamp_text_empty(self):
        assert map_entry('', MAPPING, TASK_ID_RE) == (None, None, True)

    def test_full_mapping(self):
        assert map_entry('Day planning', MAPPING, TASK_ID_RE) == ('OPS-10', 'Day planning and time check', False)

    def test_full_mapping_case_insensitive(self):
        assert map_entry('DAY PLANNING', MAPPING, TASK_ID_RE) == ('OPS-10', 'Day planning and time check', False)

    def test_prefix_mapping_dot_separator(self):
        assert map_entry('Admin. Update CI pipeline', MAPPING, TASK_ID_RE) == ('OPS-10', 'Update CI pipeline', False)

    def test_prefix_mapping_colon_separator(self):
        assert map_entry('Admin: move to shared tracker', MAPPING, TASK_ID_RE) == ('OPS-10', 'move to shared tracker', False)

    def test_prefix_mapping_whats_done_mapped(self):
        assert map_entry('Admin. review', MAPPING, TASK_ID_RE) == ('OPS-10', 'Code review', False)

    def test_unmapped(self):
        task_id, whats_done, is_skip = map_entry('some random text', MAPPING, TASK_ID_RE)
        assert task_id is None
        assert is_skip is False
        assert whats_done == 'some random text'


# --- end_time_for ---

class TestEndTimeFor:
    def test_uses_next_start(self):
        assert end_time_for('09:00', '10:30', '19:00', 60) == '10:30'

    def test_last_entry_before_default_end(self):
        assert end_time_for('17:00', None, '19:00', 60) == '19:00'

    def test_last_entry_after_default_end(self):
        assert end_time_for('20:00', None, '19:00', 60) == '21:00'

    def test_last_entry_exactly_at_default_end(self):
        assert end_time_for('19:00', None, '19:00', 60) == '20:00'

    def test_last_entry_custom_duration(self):
        assert end_time_for('20:00', None, '19:00', 30) == '20:30'


# --- fmt_duration ---

class TestFmtDuration:
    def test_normal(self):
        assert fmt_duration('09:00', '10:30') == '1h30m'

    def test_less_than_hour(self):
        assert fmt_duration('09:00', '09:45') == '0h45m'

    def test_zero(self):
        assert fmt_duration('09:00', '09:00') == '0h00m'

    def test_overlap(self):
        assert 'OVERLAP' in fmt_duration('10:30', '10:15')


# --- propagate_descriptions ---

def make_row(start, task_id, whats_done, is_skip=False):
    return (start, '10:00', '1h00m', task_id, whats_done, is_skip, '')

class TestPropagateDescriptions:
    def test_propagates_to_next_occurrence(self):
        rows = [
            make_row('09:00', 'CORE-101', 'Backend refactoring'),
            make_row('10:00', 'CORE-101', ''),
        ]
        result = propagate_descriptions(rows)
        assert result[1][4] == 'Backend refactoring'

    def test_chains_through_multiple_occurrences(self):
        rows = [
            make_row('09:00', 'CORE-101', 'Backend refactoring'),
            make_row('10:00', 'CORE-101', ''),
            make_row('11:00', 'CORE-101', ''),
        ]
        result = propagate_descriptions(rows)
        assert result[1][4] == 'Backend refactoring'
        assert result[2][4] == 'Backend refactoring'

    def test_later_description_overrides_propagated(self):
        rows = [
            make_row('09:00', 'CORE-101', 'First task'),
            make_row('10:00', 'CORE-101', 'Second task'),
            make_row('11:00', 'CORE-101', ''),
        ]
        result = propagate_descriptions(rows)
        assert result[2][4] == 'Second task'

    def test_no_propagation_across_different_tasks(self):
        rows = [
            make_row('09:00', 'CORE-101', 'Backend refactoring'),
            make_row('10:00', 'CORE-202', ''),
        ]
        result = propagate_descriptions(rows)
        assert result[1][4] == ''

    def test_skip_rows_unaffected(self):
        rows = [
            make_row('09:00', 'CORE-101', 'Backend refactoring'),
            make_row('10:00', None, None, is_skip=True),
            make_row('11:00', 'CORE-101', ''),
        ]
        result = propagate_descriptions(rows)
        assert result[1][3] is None
        assert result[2][4] == 'Backend refactoring'

    def test_empty_input(self):
        assert propagate_descriptions([]) == []


# --- validate_rows ---

def make_full_row(start, task_id, whats_done, is_skip=False, dur='1h00m'):
    return (start, '10:00', dur, task_id, whats_done, is_skip, 'raw text')

class TestValidateRows:
    def test_valid_rows_pass(self):
        rows = [make_full_row('09:00', 'CORE-101', 'Backend refactoring')]
        assert validate_rows(rows) == []

    def test_missing_task_id_flagged(self):
        rows = [make_full_row('09:00', None, 'some text')]
        issues = validate_rows(rows)
        assert len(issues) == 1
        assert issues[0][1] == 'not mapped'

    def test_missing_whats_done_flagged(self):
        rows = [make_full_row('09:00', 'CORE-101', '')]
        issues = validate_rows(rows)
        assert len(issues) == 1
        assert issues[0][1] == 'not mapped'

    def test_overlap_flagged(self):
        rows = [make_full_row('10:30', 'CORE-101', 'Backend refactoring', dur='[0h15m OVERLAP]')]
        issues = validate_rows(rows)
        assert len(issues) == 1
        assert issues[0][1] == 'time overlap'

    def test_skip_rows_ignored(self):
        rows = [make_full_row('12:00', None, None, is_skip=True)]
        assert validate_rows(rows) == []

    def test_multiple_issues_all_reported(self):
        rows = [
            make_full_row('09:00', 'CORE-101', 'ok'),
            make_full_row('10:00', None, 'unmapped'),
            make_full_row('11:00', 'CORE-202', 'overlap', dur='[0h05m OVERLAP]'),
        ]
        issues = validate_rows(rows)
        assert len(issues) == 2


# --- validate_total ---

def make_timed_row(start, end, task_id='CORE-101', whats_done='desc', is_skip=False):
    from datetime import datetime
    s = datetime.strptime(start, '%H:%M')
    e = datetime.strptime(end, '%H:%M')
    mins = int((e - s).total_seconds() / 60)
    dur = f"{mins // 60}h{mins % 60:02d}m"
    return (start, end, dur, task_id, whats_done, is_skip, '')

class TestValidateTotal:
    def test_no_required_hours_passes(self):
        rows = [make_timed_row('09:00', '17:00')]
        assert validate_total(rows, {}) is None

    def test_required_hours_none_passes(self):
        rows = [make_timed_row('09:00', '17:00')]
        assert validate_total(rows, {'required_hours': None}) is None

    def test_exact_match_passes(self):
        rows = [make_timed_row('09:00', '17:00')]
        assert validate_total(rows, {'required_hours': 8}) is None

    def test_short_returns_error(self):
        rows = [make_timed_row('09:00', '16:00')]
        err = validate_total(rows, {'required_hours': 8})
        assert err is not None
        assert '7h00m' in err
        assert '8h00m' in err

    def test_long_returns_error(self):
        rows = [make_timed_row('09:00', '18:00')]
        err = validate_total(rows, {'required_hours': 8})
        assert err is not None
        assert '9h00m' in err

    def test_skip_rows_excluded_from_total(self):
        rows = [
            make_timed_row('09:00', '13:00'),
            make_timed_row('13:00', '14:00', is_skip=True),
            make_timed_row('14:00', '18:00'),
        ]
        assert validate_total(rows, {'required_hours': 8}) is None

    def test_fractional_hours(self):
        rows = [make_timed_row('09:00', '16:30')]
        assert validate_total(rows, {'required_hours': 7.5}) is None


# --- parse_log_file ---

def test_parse_log_file_extracts_time_entries(tmp_path):
    log = tmp_path / '2026-01-01.md'
    log.write_text(
        '# 2026-01-01\n\n'
        '09:00 Day planning\n'
        'Some free text\n'
        '10:30 [[CORE-101]] Backend refactoring\n'
        '## Header ignored\n'
        '12:00\n',
        encoding='utf-8',
    )
    entries = parse_log_file(log)
    assert entries == [
        ('09:00', 'Day planning'),
        ('10:30', '[[CORE-101]] Backend refactoring'),
        ('12:00', ''),
    ]

def test_parse_log_file_ignores_non_timestamp_lines(tmp_path):
    log = tmp_path / '2026-01-01.md'
    log.write_text('Just some text\n## Header\nhttps://example.com\n', encoding='utf-8')
    assert parse_log_file(log) == []
