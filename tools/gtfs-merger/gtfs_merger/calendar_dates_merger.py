import csv
from pathlib import Path
from typing import Dict, List

from .attached_calendar import AttachedCalendar
from .helpers.csv_updater import CSV_Updater
from .helpers.log_helpers import log_message


class CalendarDatesMerger:
    def merge(self, main_gtfs_path: Path, attached_gtfs_path: Path, output_gtfs_path: Path,
              table_config: Dict[str, List[str]], id_prefix: str, attached_calendar: AttachedCalendar):
        log_message('START merge calendar_dates')
        inputs = [
            (main_gtfs_path / 'calendar_dates.txt', ''),
            (attached_gtfs_path / 'calendar_dates.txt', id_prefix),
        ]
        output_path = output_gtfs_path / 'calendar_dates.txt'
        csv_writer = CSV_Updater.init_with_table_config(output_path, table_config)
        total_rows = 0
        try:
            for input_path, service_id_prefix in inputs:
                log_message(f'Reading {input_path}')
                row_count = 0
                with input_path.open('r', encoding='utf-8-sig', newline='') as csv_file:
                    csv_reader = csv.DictReader(csv_file)
                    for calendar_date_row in csv_reader:
                        if row_count % 1_000_000 == 0:
                            formatted_row_count = f'{row_count:,}'.replace(',', "'")
                            log_message(f'... parsed {formatted_row_count} calendar_dates rows from {input_path}')
                        row_count += 1

                        if service_id_prefix:
                            if not attached_calendar.keep_exception(calendar_date_row):
                                continue

                        calendar_date_row['service_id'] = f"{service_id_prefix}{calendar_date_row['service_id']}"
                        csv_writer.prepare_row(calendar_date_row)
                        total_rows += 1
                    # loop
                # with
                formatted_row_count = f'{row_count:,}'.replace(',', "'")
                log_message(f'Parsed {formatted_row_count} calendar_dates rows from {input_path}')
            # loop
        finally:
            csv_writer.close()

        formatted_total_rows = f'{total_rows:,}'.replace(',', "'")
        log_message(f'Saved {formatted_total_rows} calendar_dates rows to {output_path}')
        log_message('DONE merge calendar_dates')
