import os, sys

import re
import argparse
import sqlite3
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, date, timedelta
from email.message import EmailMessage
from html import escape
from math import log, pi, radians, tan

from pathlib import Path

from typing import Any, List, Optional, TypedDict, cast
from urllib.parse import urlencode

from statistics import mean, median

from compare_gtfs_rt_static.helpers.config_helpers import load_yaml_config
from compare_gtfs_rt_static.helpers.db_engine import SQLiteDBEngine
from compare_gtfs_rt_static.helpers.json_helpers import load_json_from_file, export_json_to_file
from compare_gtfs_rt_static.helpers.log_helpers import log_message

from compare_gtfs_rt_static.models.gtfs_rt_static_report import GTFS_RT_Static_Report, GTFS_RT_Static_Monthly_Report, GTFS_RT_Static_Report_Compare_Info, GTFS_RT_Static_Report_Metadata
from compare_gtfs_rt_static.gtfs_controller import gtfs_rt_static_report_file_regexp, header_separator_s

is_verbose_mode = False
DROP_FRACTION = 0.05
MIN_AGENCY_SCHEDULED_TRIPS = 30
AGENCY_COVERAGE_THRESHOLD = 0.5
AGENCY_BASELINE_DAYS = 10
ALERT_START_HOUR = 6
ALERT_END_HOUR = 18


class _AgencyCoverageSample(TypedDict):
    day: str
    active_count: int
    scheduled_count: int


class _AgencyCoverage(TypedDict):
    active_count: int
    scheduled_count: int
    previous_average: Optional[float]
    sample_count: int
    coverage_drop: bool


_AgencyBaselines = dict[str, dict[str, list[_AgencyCoverageSample]]]


def _monthly_report_path(app_config: Any, report_ym: str) -> Path:
    report_year, _, report_month = report_ym.partition('-')
    path = app_config['resource_paths']['gtfs_rt_static_mo_json']
    path = path.replace('[YEAR]', report_year).replace('[MONTH]', report_month)
    monthly_report_path = Path(path)
    return monthly_report_path

def _compute_compare(app_config: Any, report_key: str, map_hr_report: dict[str, GTFS_RT_Static_Report_Metadata], map_compare: dict[str, GTFS_RT_Static_Report_Compare_Info]):
    compare_info = GTFS_RT_Static_Report_Compare_Info(
        compare_type='h',
        mean_value=-1,
        drop_line=-1,
        map_days={},
    )
    
    report_ymd_f = report_key[0:10]
    report_hr_f = report_key[-2:]
    
    if report_ymd_f in app_config['map_holidays']:
        return compare_info
    
    report_ymd = date.fromisoformat(report_ymd_f)
    
    # Monday == 0 ... Sunday == 6
    report_weekday = report_ymd.weekday()
    report_hr = int(report_hr_f)
    # GTFS day starts at 4:00, everything earlier belongs to the previous day
    if report_hr < 4:
        report_weekday -= 1
        if report_weekday == -1:
            report_weekday = 6
            
    if report_weekday > 4:
        return compare_info
    
    compare_info.compare_type = 'w'
    
    prev_report_day = date.fromisoformat(report_ymd_f)
    days_back_idx = 0
    days_back_max = 100
    days_compare_max = 10
    while days_back_idx < days_back_max:
        prev_report_day -= timedelta(days=1)
        
        prev_report_day_f = f'{prev_report_day}'
        ignore_dropline_error = prev_report_day_f in app_config['map_days_ignore_dropline_error']
        
        prev_report_key = f'{prev_report_day_f}-{report_hr_f}'
        if prev_report_key in map_hr_report:
            prev_compare = map_compare.get(prev_report_key, None)
        
            include_dropline_computation = False
            if prev_compare is not None:
                if prev_compare.compare_type == 'w':
                    include_dropline_computation = True
                if (prev_compare.compare_type == 'w_p') and ignore_dropline_error:
                    include_dropline_computation = True
            # check if prev compare is working day
            
            if include_dropline_computation:
                prev_day_value = map_hr_report[prev_report_key].total_active_rows_no
                compare_info.map_days[f'{prev_report_day}'] = prev_day_value
            # if
        # check if we have report
        
        if len(compare_info.map_days.keys()) >= days_compare_max:
            break
            
        days_back_idx += 1
    # while days back
    
    is_relevant = (6 <= report_hr <= 20)
    has_prev_data = len(compare_info.map_days.keys()) == days_compare_max
    if has_prev_data and is_relevant:
        prev_values = compare_info.map_days.values()
        measure_mean = median(prev_values)
        drop_line = measure_mean * (1 - DROP_FRACTION)
        
        report = map_hr_report[report_key]
        report_value = report.total_active_rows_no
        
        compare_info.drop_line = drop_line
        compare_info.mean_value = measure_mean
        
        if report_value < drop_line:
            compare_info.compare_type = 'w_p'
            
            if is_verbose_mode:
                print(f'possible issue:')
                print(f'  {report_ymd_f} {report_hr_f}:00')
                print(f'  rows      : {report_value}')
                print(f'  drop_line : {drop_line}')
                print()
                
                for prev_day, prev_day_no in  compare_info.map_days.items():
                    print(f'    {prev_day}: {prev_day_no}')
                    
                print()
            # verbose
        # if drop line was reached
            
    # check if we should analyse
    
    return compare_info

def _fetch_map_reports(app_config: Any, report_filter_ym: str) -> dict[str, GTFS_RT_Static_Report]:
    report_template_path: str = app_config['resource_paths']['gtfs_rt_static_report']
    report_base_path = Path(report_template_path.split('[YEAR]/[MONTH]/[DAY]')[0])
    
    report_filter_months: Optional[List[str]] = None
    if report_filter_ym != 'ALL':
        report_filter_ym_parts = report_filter_ym.split('-')
        dir_y_s = report_filter_ym_parts[0]
        dir_m_s = report_filter_ym_parts[1]
        dir_ym = f'{dir_y_s}-{dir_m_s}'
        
        prev_dir_y = int(dir_y_s)
        prev_dir_m = int(dir_m_s) - 1
        if prev_dir_m == 0:
            prev_dir_y -= 1
            prev_dir_m = 12
        prev_dir_y_s = f'{prev_dir_y}'.zfill(2)
        prev_dir_m_s = f'{prev_dir_m}'.zfill(2)
        prev_dir_ym = f'{prev_dir_y_s}-{prev_dir_m_s}'
        
        report_filter_months = [prev_dir_ym, dir_ym]
    # end build yyyy-mm filter
    
    report_subdirs: List[Path] = []
    for report_subdir in report_base_path.glob('*/*'):
        if not report_subdir.is_dir():
            continue
        
        if report_filter_months is not None:
            report_subdir_paths = f'{report_subdir}'.split('/')
            report_subdir_ym = f'{report_subdir_paths[-2]}-{report_subdir_paths[-1]}'
            if report_subdir_ym not in report_filter_months:
                continue
        # check if filter YYYY-MM is active and matches subdir
        
        report_subdirs.append(report_subdir)
    # loop subdirs
    report_subdirs.sort()
    
    report_file_paths: List[Path] = []
    for report_subdir in report_subdirs:
        report_subdir_paths = f'{report_subdir}'.split('/')
        report_year_f = report_subdir_paths[-2]
        report_month_f = report_subdir_paths[-1]
        report_month_path = Path(f'{report_base_path}/{report_year_f}/{report_month_f}')
        for gtfs_rt_report_path in report_month_path.rglob('*.json'):
            report_file_paths.append(gtfs_rt_report_path)
        # loop subdir JSON files
    # loop subdirs
    report_file_paths.sort()
    log_message(f'... found {len(report_file_paths)} files')
    
    map_reports: dict[str, GTFS_RT_Static_Report] = {}
    for report_path in report_file_paths:
        file_matches = re.match(gtfs_rt_static_report_file_regexp, report_path.name)
        if file_matches is None:
            print('ERROR - unknown file pattern')
            print(report_path)
            sys.exit(1)
        
        report_json = load_json_from_file(report_path)
        report_json.pop('agencies_missing_from_go_realtime', None)
        report = GTFS_RT_Static_Report.from_json(report_json)
        
        report_year_f = file_matches[1]
        report_month_f = file_matches[2]
        report_day_f = file_matches[3]
        report_hour_f = file_matches[4]
        report_min_f = file_matches[5]
        
        # Discard reports that are not run on cronjob basis (every hour)
        if report_min_f != '00':
            continue
        
        report_key = f'{report_year_f}-{report_month_f}-{report_day_f}-{report_hour_f}'
        
        map_reports[report_key] = report
    # loop report_file_paths
    
    return map_reports

def _compute_agency_coverage(
    app_config: Any,
    report_filter_ym: str,
    map_reports: dict[str, GTFS_RT_Static_Report],
    map_compare: dict[str, GTFS_RT_Static_Report_Compare_Info],
) -> tuple[dict[str, dict[str, _AgencyCoverage]], dict[str, _AgencyBaselines]]:
    baselines: _AgencyBaselines = {}
    baseline_report_key = ''
    if report_filter_ym != 'ALL':
        first_day = date.fromisoformat(f'{report_filter_ym}-01')
        previous_month = (first_day - timedelta(days=1)).strftime('%Y-%m')
        previous_report_path = _monthly_report_path(app_config, previous_month)
        if previous_report_path.is_file():
            previous_monthly_report = load_json_from_file(previous_report_path)
            baselines = previous_monthly_report.get('agency_coverage_baselines', {})
            if baselines:
                previous_report_days = previous_monthly_report['report_days']
                last_day = max(previous_report_days)
                last_hour = max(previous_report_days[last_day])[:2]
                baseline_report_key = f'{previous_month}-{last_day}-{last_hour}'

    map_agency_coverage: dict[str, dict[str, _AgencyCoverage]] = {}
    baselines_by_month: dict[str, _AgencyBaselines] = {}
    current_month = None
    for report_key in sorted(map_reports):
        if report_key <= baseline_report_key:
            continue
        report_month = report_key[:7]
        if report_month != current_month:
            if current_month is not None:
                baselines_by_month[current_month] = deepcopy(baselines)
            current_month = report_month

        report_hour = report_key[-2:]
        if not ALERT_START_HOUR <= int(report_hour) <= ALERT_END_HOUR:
            continue
        if map_compare[report_key].compare_type == 'h':
            continue

        report = map_reports[report_key]
        feed_is_stale = abs(report.metadata.gtfs_rt_age) > 60
        scheduled_by_agency = report.gtfs_trips_active_data['trips_active_by_agency']
        hour_baselines = baselines.setdefault(report_hour, {})
        agency_coverage: dict[str, _AgencyCoverage] = {}
        for agency_id, scheduled_count in scheduled_by_agency.items():
            if scheduled_count <= MIN_AGENCY_SCHEDULED_TRIPS:
                continue

            active_count = report.gtfs_rt_active_by_agency.get(agency_id, 0)
            previous_samples = hour_baselines.setdefault(agency_id, [])
            previous_average = None
            coverage_drop = False
            if previous_samples:
                previous_average = mean(sample['active_count'] / sample['scheduled_count'] for sample in previous_samples)
                coverage = active_count / scheduled_count
                coverage_drop = coverage < previous_average * AGENCY_COVERAGE_THRESHOLD

            agency_coverage[agency_id] = {
                'active_count': active_count,
                'scheduled_count': scheduled_count,
                'previous_average': previous_average,
                'sample_count': len(previous_samples),
                'coverage_drop': coverage_drop,
            }

            if coverage_drop:
                continue
            if active_count == 0:
                continue
            if feed_is_stale:
                continue
            previous_samples.append({
                'day': report_key[:10],
                'active_count': active_count,
                'scheduled_count': scheduled_count,
            })
            if len(previous_samples) > AGENCY_BASELINE_DAYS:
                del previous_samples[0]

        if agency_coverage:
            map_agency_coverage[report_key] = agency_coverage

    if current_month is not None:
        baselines_by_month[current_month] = baselines

    return map_agency_coverage, baselines_by_month


def _compute_and_save_monthly_report(
    app_config: Any,
    report_filter_ym: str,
    map_reports: dict[str, GTFS_RT_Static_Report],
    map_compare: dict[str, GTFS_RT_Static_Report_Compare_Info],
    map_agency_coverage: dict[str, dict[str, _AgencyCoverage]],
    baselines_by_month: dict[str, _AgencyBaselines],
):
    #                   YYYY-MM  >    DD    >   HH > GTFS_RT_Static_Report_Metadata
    map_reports_by_hr: dict[str, dict[str, dict[str, GTFS_RT_Static_Report_Metadata]]] = {}
    map_compare_by_hr: dict[str, dict[str, dict[str, GTFS_RT_Static_Report_Compare_Info]]] = {}
    map_gtfs_rt_by_agency: dict[str, dict[str, dict[str, dict[str, int]]]] = {}
    map_gtfs_rt_active_by_agency: dict[str, dict[str, dict[str, dict[str, int]]]] = {}
    map_trips_active_by_agency: dict[str, dict[str, dict[str, dict[str, int]]]] = {}
    map_agency_coverage_by_month: dict[str, dict[str, dict[str, dict[str, _AgencyCoverage]]]] = {}
    for report_key, report in map_reports.items():
        # 2025-07-01-00
        report_key_parts = report_key.split('-')
        report_ym = '-'.join(report_key_parts[0:2])
        report_day_f = report_key_parts[2]
        report_hour_f = f'{report_key_parts[3]}00'
        
        if report_filter_ym != 'ALL':
            if report_ym != report_filter_ym:
                continue
        
        if report_ym not in map_reports_by_hr:
            map_reports_by_hr[report_ym] = {}
            map_compare_by_hr[report_ym] = {}
            map_gtfs_rt_by_agency[report_ym] = {}
            map_gtfs_rt_active_by_agency[report_ym] = {}
            map_trips_active_by_agency[report_ym] = {}
            map_agency_coverage_by_month[report_ym] = {}
        
        if report_day_f not in map_reports_by_hr[report_ym]:
            map_reports_by_hr[report_ym][report_day_f] = {}
            map_compare_by_hr[report_ym][report_day_f] = {}
            map_gtfs_rt_by_agency[report_ym][report_day_f] = {}
            map_gtfs_rt_active_by_agency[report_ym][report_day_f] = {}
            map_trips_active_by_agency[report_ym][report_day_f] = {}
            map_agency_coverage_by_month[report_ym][report_day_f] = {}
            
        map_reports_by_hr[report_ym][report_day_f][report_hour_f] = report.metadata
        map_gtfs_rt_by_agency[report_ym][report_day_f][report_hour_f] = report.gtfs_rt_by_agency
        map_gtfs_rt_active_by_agency[report_ym][report_day_f][report_hour_f] = report.gtfs_rt_active_by_agency
        map_trips_active_by_agency[report_ym][report_day_f][report_hour_f] = report.gtfs_trips_active_data['trips_active_by_agency']
        if report_key in map_compare:
            map_compare_by_hr[report_ym][report_day_f][report_hour_f] = map_compare[report_key]
        if report_key in map_agency_coverage:
            map_agency_coverage_by_month[report_ym][report_day_f][report_hour_f] = map_agency_coverage[report_key]
    # loop reports
    
    report_now = datetime.now()
    report_now_f = report_now.strftime('%Y-%m-%d %H:%M:%S')
    report_comments = f'generated {report_now_f} with {Path(__file__).name}'
    
    for report_ym, report_data in map_reports_by_hr.items():
        report_compare_data = map_compare_by_hr[report_ym]
        
        monthly_report = GTFS_RT_Static_Monthly_Report(
            last_update_dt=report_now_f,
            comments=report_comments,
            report_days=report_data,
            compare_days=report_compare_data,
            gtfs_rt_by_agency=map_gtfs_rt_by_agency[report_ym],
            gtfs_rt_active_by_agency=map_gtfs_rt_active_by_agency[report_ym],
            trips_active_by_agency=map_trips_active_by_agency[report_ym],
        )
        monthly_report_json = monthly_report.as_json()
        monthly_report_json['agency_coverage_days'] = map_agency_coverage_by_month[report_ym]
        monthly_report_json['agency_coverage_baselines'] = baselines_by_month.get(report_ym, {})
        
        monthly_report_path = _monthly_report_path(app_config, report_ym)
        
        export_json_to_file(monthly_report_json, json_path=monthly_report_path, pretty_print=True)
        log_message(f'... saved {report_ym} to {monthly_report_path.name}')
    # loop months

def _format_message_count(count: int) -> str:
    count_text = f'{count:,}'
    formatted_count = count_text.replace(',', "'")
    return formatted_count


@dataclass
class _AgencyTable:
    headers: list[str]
    rows: list[list[str]]
    map_links: Optional[dict[str, str]] = None
    footnote: Optional[str] = None


@dataclass
class _AlertSection:
    subject_suffix: str
    lines: list[str]
    table: Optional[_AgencyTable] = None
    previous_counts: Optional[dict[str, int]] = None


def _format_previous_counts(counts: dict[str, int]) -> str:
    rows_html: list[str] = []
    for day, count in counts.items():
        day_html = escape(day)
        count_html = escape(_format_message_count(count))
        rows_html.append(
            f'<tr><th scope="row" align="left" style="font-weight: normal;">{day_html}</th>'
            f'<td align="right" style="padding-left: 8px;">{count_html}</td></tr>'
        )
    body_html = '\n'.join(rows_html)
    table_html = f'<table cellpadding="0" cellspacing="0">\n<tbody>\n{body_html}\n</tbody>\n</table>'
    return table_html


def _format_agency_table(table: _AgencyTable) -> str:
    headers_html = '\n'.join(f'<th scope="col" align="left">{escape(header)}</th>' for header in table.headers)
    rows_html: list[str] = []
    for row in table.rows:
        agency_id = row[0]
        agency_query = urlencode({'agency': agency_id})
        agency_link = f'<a href="https://opentdatach.github.io/gtfs-rt-monitor/?{agency_query}">Open in dashboard</a>'
        values_html = [f'{escape(agency_id)} ({agency_link})', escape(row[1])]
        if table.map_links is not None:
            map_url = table.map_links.get(agency_id)
            if map_url is None:
                values_html.append('—')
            else:
                values_html.append(f'<a href="{escape(map_url)}">Open map</a>')
        values_html.extend(escape(value) for value in row[2:])

        cells: list[str] = []
        for header, value_html in zip(table.headers, values_html):
            label_html = escape(header)
            cells.append(
                f'<td><strong class="mobile-label" style="display: none;">{label_html}: </strong>\n'
                f'{value_html}</td>'
            )
        cells_html = '\n'.join(cells)
        rows_html.append(f'<tr>\n{cells_html}\n</tr>')
    body_html = '\n'.join(rows_html)
    table_html = (
        '<table class="agency-table" width="100%" border="1" cellpadding="6" cellspacing="0"\n'
        ' style="width: 100%; table-layout: fixed; border-collapse: collapse; word-wrap: break-word;">\n'
        f'<thead><tr>\n{headers_html}\n</tr></thead>\n'
        f'<tbody>\n{body_html}\n</tbody>\n'
        '</table>'
    )
    if table.footnote is not None:
        footnote_html = escape(table.footnote)
        table_html += f'\n<p><small>{footnote_html}</small></p>'
    return table_html


def _format_error_email(error_sections: list[_AlertSection]) -> str:
    sections_html: list[str] = []
    for section in error_sections:
        lines_html = '<br>\n'.join(escape(line) for line in section.lines)
        if section.previous_counts is None:
            section_html = f'<p>{lines_html}</p>'
        else:
            section_html = f'<p style="margin-bottom: 0;">{lines_html}</p>\n'
            section_html += _format_previous_counts(section.previous_counts)
        if section.table is not None:
            section_html += '\n' + _format_agency_table(section.table)
        sections_html.append(section_html)
    error_message_html = '\n<hr>\n'.join(sections_html)
    issue_label = 'issue'
    if len(error_sections) > 1:
        issue_label = 'issues'
    email_html = (
        '<!doctype html>\n'
        '<html lang="en"><head>\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="format-detection" content="telephone=no">\n'
        '<style>\n'
        'a[x-apple-data-detectors] { color: inherit !important; text-decoration: none !important; }\n'
        '@media (max-width: 600px) {\n'
        '  .agency-table, .agency-table tbody, .agency-table tr, .agency-table td { display: block; }\n'
        '  .agency-table, .agency-table td { border: 0; }\n'
        '  .agency-table thead { display: none; }\n'
        '  .agency-table tr { border: 1px solid #aaa; margin-bottom: 12px; padding: 4px; }\n'
        '  .agency-table .mobile-label { display: inline !important; }\n'
        '}\n'
        '</style></head>\n'
        '<body style="margin: 0; padding: 16px; font: 16px/1.5 Arial, sans-serif;">\n'
        f'<p>The GTFS-RT hourly monitor found the following {issue_label}:</p>\n'
        '<hr>\n'
        f'{error_message_html}\n'
        '</body></html>'
    )
    return email_html


class _AgencyRow(TypedDict):
    agency_id: str
    agency_name: str


def _load_agencies_without_gtfs_rt(gtfs_db_path: Path) -> list[_AgencyRow]:
    db = SQLiteDBEngine(db_path=gtfs_db_path)
    sql = '''
        SELECT agency.agency_id, agency.agency_name
        FROM agency
        JOIN link_agency ON link_agency.agency_id = agency.agency_id
        WHERE link_agency.has_gtfs_rt = 0
        ORDER BY agency.agency_id
    '''
    agencies = cast(list[_AgencyRow], db.query(sql))
    return agencies


class _AgencyDetailsRow(_AgencyRow):
    center_lon: Optional[float]
    center_lat: Optional[float]


def _trafimage_url(lon: float, lat: float) -> str:
    # Trafimage uses Web Mercator for the map center and EPSG:2056 for the coordinate display.
    earth_radius = 6378137
    x = earth_radius * radians(lon)
    y = earth_radius * log(tan(pi / 4 + radians(lat) / 2))
    center_query = urlencode({'x': round(x), 'y': round(y), 'z': 14})
    map_url = (
        'https://maps2.trafimage.ch/ch.sbb.netzkarte?'
        'baselayers=ch.sbb.netzkarte,ch.sbb.netzkarte.dark,ch.sbb.netzkarte.luftbild.group,'
        'ch.sbb.netzkarte.landeskarte,ch.sbb.netzkarte.landeskarte.grau'
        '&display_srs=EPSG:2056&lang=de&layers=ch.sbb.puenktlichkeit-all,ch.sbb.netzkarte.buslinien'
        f'&{center_query}'
    )
    return map_url


def _load_agency_details(gtfs_db_path: Path, agency_ids: list[str]) -> dict[str, _AgencyDetailsRow]:
    details_by_agency: dict[str, _AgencyDetailsRow] = {}
    if not gtfs_db_path.is_file():
        return details_by_agency

    placeholders = ', '.join(['?'] * len(agency_ids))
    sql = f'''
        SELECT a.agency_id, a.agency_name,
               (MIN(s.stop_lon) + MAX(s.stop_lon)) / 2.0 AS center_lon,
               (MIN(s.stop_lat) + MAX(s.stop_lat)) / 2.0 AS center_lat
        FROM agency AS a
        LEFT JOIN routes AS r ON r.agency_id = a.agency_id
        LEFT JOIN trips AS t ON t.route_id = r.route_id
        LEFT JOIN stop_times AS st ON st.trip_id = t.trip_id
        LEFT JOIN stops AS s ON s.stop_id = st.stop_id
        WHERE a.agency_id IN ({placeholders})
        GROUP BY a.agency_id, a.agency_name
    '''
    db_uri = f'{gtfs_db_path.resolve().as_uri()}?mode=ro'
    try:
        with closing(sqlite3.connect(db_uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            for db_row in db.execute(sql, agency_ids):
                details = cast(_AgencyDetailsRow, dict(db_row))
                details_by_agency[details['agency_id']] = details
    except sqlite3.Error as error:
        log_message(f'Could not load agency details from {gtfs_db_path.name}: {error}')

    return details_by_agency


def _agency_coverage_error(
    agency_coverage: dict[str, _AgencyCoverage],
    gtfs_db_path: Path,
) -> Optional[_AlertSection]:
    agency_ids = [agency_id for agency_id, comparison in agency_coverage.items() if comparison['coverage_drop']]
    if not agency_ids:
        return None

    details_by_agency = _load_agency_details(gtfs_db_path, agency_ids)
    agency_rows: list[list[str]] = []
    map_links: dict[str, str] = {}
    for agency_id in sorted(agency_ids):
        comparison = agency_coverage[agency_id]
        average_coverage = comparison['previous_average']
        if average_coverage is None:
            continue

        agency_name = '—'
        details = details_by_agency.get(agency_id)
        if details is not None:
            agency_name = details['agency_name']
            center_lon = details['center_lon']
            center_lat = details['center_lat']
            if center_lon is not None and center_lat is not None:
                map_links[agency_id] = _trafimage_url(center_lon, center_lat)

        active_count = comparison['active_count']
        scheduled_count = comparison['scheduled_count']
        coverage = active_count / scheduled_count
        active_count_text = _format_message_count(active_count)
        scheduled_count_text = _format_message_count(scheduled_count)
        agency_rows.append([
            agency_id,
            agency_name,
            f'{active_count_text} / {scheduled_count_text}',
            f'{coverage:.1%}',
            f'{average_coverage:.1%}',
        ])

    if not agency_rows:
        return None

    section = _AlertSection(
        subject_suffix='Agency coverage drop',
        lines=['Realtime coverage fell below half the previous working-day average for these agencies.'],
        table=_AgencyTable(
            headers=['Agency ID', 'Name', 'Map', 'Active RT / Scheduled', 'Coverage', 'Previous average'],
            rows=agency_rows,
            map_links=map_links,
            footnote=(
                f'Agencies with {MIN_AGENCY_SCHEDULED_TRIPS} or fewer scheduled trips '
                'active at the report time are excluded.'
            ),
        ),
    )
    return section


def _analyse_last_report(
    map_reports: dict[str, GTFS_RT_Static_Report],
    map_compare: dict[str, GTFS_RT_Static_Report_Compare_Info],
    map_agency_coverage: dict[str, dict[str, _AgencyCoverage]],
    gtfs_dbs_path: Path,
):
    report_now = datetime.now()
    report_now_f = report_now.strftime('%Y-%m-%d-%H')
    
    # ignore outside of normal hours
    report_hr = int(report_now_f[-2:])
    if not ALERT_START_HOUR <= report_hr <= ALERT_END_HOUR:
        return
    
    # compare report is not available, dont throw an error
    if report_now_f not in map_compare:
        return
    
    report_compare = map_compare[report_now_f]
    
    # ignore holidays
    if report_compare.compare_type == 'h':
        return
    
    report_data = map_reports.get(report_now_f)
    error_sections: list[_AlertSection] = []
    if report_data is None:
        error_sections.append(_AlertSection(
            subject_suffix='Missing report',
            lines=[f'ERROR - cant find {report_now_f} report, is GTFS-RT endpoint working?'],
        ))
    else:
        report = report_data.metadata
        gtfs_db_path = gtfs_dbs_path / report.gtfs_db_filename
        if report_compare.compare_type == 'w_p':
            active_count = _format_message_count(report.total_active_rows_no)
            drop_line = _format_message_count(round(report_compare.drop_line))
            drop_lines = [
                f'Found {active_count} active GTFS-RT messages.',
                f'The drop line is {drop_line} messages.',
                '',
                f'Previous working-day counts at {report_hr:02d}:00',
            ]
            error_sections.append(_AlertSection('Network-wide drop', drop_lines, previous_counts=report_compare.map_days))

        if report.tripNOK_NOJP_no > 0:
            missing_agency_rows: list[list[str]] = []
            missing_count = 0
            if gtfs_db_path.is_file():
                for agency in _load_agencies_without_gtfs_rt(gtfs_db_path):
                    agency_id = agency['agency_id']
                    active_count = report_data.gtfs_rt_active_by_agency.get(agency_id, 0)
                    if active_count > 0:
                        missing_count += active_count
                        message_count = _format_message_count(active_count)
                        missing_agency_rows.append([agency_id, agency['agency_name'], message_count])

            if missing_agency_rows:
                missing_count_text = _format_message_count(missing_count)
                error_sections.append(_AlertSection(
                    subject_suffix='Missing GO-Realtime agencies',
                    lines=[f'Found {missing_count_text} active GTFS-RT messages from agencies missing from GO-Realtime.'],
                    table=_AgencyTable(['Agency ID', 'Name', 'Messages'], missing_agency_rows),
                ))

        if abs(report.gtfs_rt_age) > 60:
            error_sections.append(_AlertSection(
                subject_suffix='Stale feed',
                lines=[f'ERROR - GTFS-RT age is greater than 60 seconds: {report.gtfs_rt_age}'],
            ))

        agency_coverage = map_agency_coverage.get(report_now_f, {})
        agency_coverage_error = _agency_coverage_error(agency_coverage, gtfs_db_path)
        if agency_coverage_error is not None:
            error_sections.append(agency_coverage_error)

    if error_sections:
        subject_suffix = ' + '.join(section.subject_suffix for section in error_sections)
        email_message = EmailMessage()
        email_message['Subject'] = f'GTFS-RT monitor: {subject_suffix}'
        email_message.set_content(_format_error_email(error_sections), subtype='html', cte='8bit')
        sys.stderr.buffer.write(email_message.as_bytes())
        raise SystemExit(1)

def main():
    app_path = Path(os.path.realpath(__file__)).parent
    config_path = Path(f'{app_path}/config/config.yml')
    app_config = load_yaml_config(config_path, app_path)
    
    report_now = datetime.now()
    
    parser = argparse.ArgumentParser()
    parser.add_argument('--month', '--month')
    parser.add_argument('--check-errors', '--check-errors', action='store_true')
    
    args = parser.parse_args()
    user_report_filter_ym = args.month

    report_filter_ym = user_report_filter_ym
    if report_filter_ym is None:
        default_filter_ym = report_now.strftime('%Y-%m')
        report_filter_ym = default_filter_ym
    
    print(header_separator_s)
    log_message(f'START cli_aggregate_monthly_reports_json with --month={report_filter_ym}')
    print(header_separator_s)
    
    map_reports = _fetch_map_reports(app_config, report_filter_ym)
    log_message(f'... done parsing {len(map_reports.keys())} reports')

    map_report_metadata: dict[str, GTFS_RT_Static_Report_Metadata] = {}
    for report_key, report in map_reports.items():
        map_report_metadata[report_key] = report.metadata
    
    map_compare: dict[str, GTFS_RT_Static_Report_Compare_Info] = {}
    for report_key, _ in map_reports.items():
        report_compare = _compute_compare(app_config, report_key, map_report_metadata, map_compare)
        map_compare[report_key] = report_compare
    # loop compare
    log_message('... finished compare files')
    
    map_agency_coverage, baselines_by_month = _compute_agency_coverage(app_config, report_filter_ym, map_reports, map_compare)
    _compute_and_save_monthly_report(app_config, report_filter_ym, map_reports, map_compare, map_agency_coverage, baselines_by_month)
    
    log_message('... DONE')
    print(header_separator_s)
    
    if args.check_errors:
        gtfs_dbs_path = Path(app_config['resource_paths']['gtfs_db']).parent
        _analyse_last_report(map_reports, map_compare, map_agency_coverage, gtfs_dbs_path)

if __name__ == "__main__":
    main()
