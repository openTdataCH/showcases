import csv
from pathlib import Path
from typing import Dict, List, Set

from .helpers.csv_updater import CSV_Updater
from .helpers.log_helpers import log_message


class TripsMerger:
    def merge(self, main_gtfs_path: Path, attached_gtfs_path: Path, output_gtfs_path: Path,
              table_config: Dict[str, List[str]], id_prefix: str, attached_route_id_map: Dict[str, str],
              attached_service_ids: Set[str]) -> Set[str]:
        log_message('START merge trips')
        inputs = [
            (main_gtfs_path / 'trips.txt', False),
            (attached_gtfs_path / 'trips.txt', True),
        ]
        output_path = output_gtfs_path / 'trips.txt'
        csv_writer = CSV_Updater.init_with_table_config(output_path, table_config)
        discarded_trip_ids: Set[str] = set()
        total_rows = 0
        try:
            for input_path, is_attached_feed in inputs:
                log_message(f'Reading {input_path}')
                row_count = 0
                with input_path.open('r', encoding='utf-8-sig', newline='') as csv_file:
                    csv_reader = csv.DictReader(csv_file)
                    for trip_row in csv_reader:
                        if row_count % 1_000_000 == 0:
                            formatted_row_count = f'{row_count:,}'.replace(',', "'")
                            log_message(f'... parsed {formatted_row_count} trips from {input_path}')
                        row_count += 1

                        if is_attached_feed:
                            if trip_row['service_id'] not in attached_service_ids:
                                discarded_trip_ids.add(trip_row['trip_id'])
                                continue
                            trip_row['route_id'] = attached_route_id_map[trip_row['route_id']]
                            trip_row['service_id'] = f"{id_prefix}{trip_row['service_id']}"
                            trip_row['trip_id'] = f"{id_prefix}{trip_row['trip_id']}"
                        csv_writer.prepare_row(trip_row)
                        total_rows += 1
                    # loop
                # with
                formatted_row_count = f'{row_count:,}'.replace(',', "'")
                log_message(f'Parsed {formatted_row_count} trips from {input_path}')
            # loop
        finally:
            csv_writer.close()

        formatted_total_rows = f'{total_rows:,}'.replace(',', "'")
        log_message(f'Saved {formatted_total_rows} trips to {output_path}')
        log_message(f'Discarded {len(discarded_trip_ids):,} attached trips with no service in the date range')
        log_message('DONE merge trips')
        return discarded_trip_ids
