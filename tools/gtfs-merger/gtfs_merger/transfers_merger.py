import csv
from pathlib import Path
from typing import Dict, List, Set, Tuple

from .helpers.csv_updater import CSV_Updater
from .helpers.log_helpers import log_message


class TransfersMerger:
    def merge(self, main_gtfs_path: Path, attached_gtfs_path: Path, output_gtfs_path: Path,
              table_config: Dict[str, List[str]], id_prefix: str, attached_route_id_map: Dict[str, str],
              attached_service_ids: Set[str], discarded_trip_ids: Set[str]):
        log_message('START merge transfers')
        inputs = [
            (main_gtfs_path / 'transfers.txt', False),
            (attached_gtfs_path / 'transfers.txt', True),
        ]
        output_path = output_gtfs_path / 'transfers.txt'
        csv_writer = CSV_Updater.init_with_table_config(output_path, table_config)
        seen_rows: Set[Tuple[str, ...]] = set()
        duplicate_rows = 0
        try:
            for input_path, is_attached_feed in inputs:
                log_message(f'Reading {input_path}')
                row_count = 0
                with input_path.open('r', encoding='utf-8-sig', newline='') as csv_file:
                    csv_reader = csv.DictReader(csv_file)
                    for transfer_row in csv_reader:
                        if row_count % 500_000 == 0:
                            formatted_row_count = f'{row_count:,}'.replace(',', "'")
                            log_message(f'... parsed {formatted_row_count} transfers from {input_path}')
                        row_count += 1

                        if is_attached_feed:
                            service_id = transfer_row.get('service_id')
                            if service_id:
                                if service_id not in attached_service_ids:
                                    continue
                            if transfer_row.get('from_trip_id') in discarded_trip_ids:
                                continue
                            if transfer_row.get('to_trip_id') in discarded_trip_ids:
                                continue

                            for field in ['from_route_id', 'to_route_id']:
                                route_id = transfer_row.get(field)
                                if route_id:
                                    transfer_row[field] = attached_route_id_map[route_id]
                            # loop
                            for field in ['from_trip_id', 'to_trip_id', 'service_id']:
                                original_id = transfer_row.get(field)
                                if original_id:
                                    transfer_row[field] = f'{id_prefix}{original_id}'
                            # loop
                        row_key = self._row_key(transfer_row, csv_writer.column_names)
                        if row_key in seen_rows:
                            duplicate_rows += 1
                            continue
                        csv_writer.prepare_row(transfer_row)
                        seen_rows.add(row_key)
                    # loop
                # with
                formatted_row_count = f'{row_count:,}'.replace(',', "'")
                log_message(f'Parsed {formatted_row_count} transfers from {input_path}')
            # loop
        finally:
            csv_writer.close()

        formatted_total_rows = f'{len(seen_rows):,}'.replace(',', "'")
        log_message(f'Saved {formatted_total_rows} transfers to {output_path}')
        log_message(f'Skipped {duplicate_rows:,} duplicate transfer rows')
        log_message('DONE merge transfers')

    def _row_key(self, row: Dict[str, str], column_names: List[str]) -> Tuple[str, ...]:
        values = []
        for column_name in column_names:
            value = row.get(column_name)
            if value is None:
                value = ''
            values.append(value)
        key = tuple(values)
        return key
