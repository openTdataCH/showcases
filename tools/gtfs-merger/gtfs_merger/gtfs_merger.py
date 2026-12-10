import csv
from pathlib import Path
from typing import List, Set

from .agency_merger import AgencyMerger
from .attached_calendar import AttachedCalendar
from .calendar_merger import CalendarMerger
from .calendar_dates_merger import CalendarDatesMerger
from .feed_info_merger import FeedInfoMerger
from .frequencies_merger import FrequenciesMerger
from .routes_merger import RoutesMerger
from .trips_merger import TripsMerger
from .stops_merger import StopsMerger
from .transfers_merger import TransfersMerger
from .stop_times_merger import StopTimesMerger
from .helpers.config_helpers import load_yaml_config
from .helpers.log_helpers import log_message


class GTFS_Merger:
    def __init__(self, first_gtfs_path: Path, second_gtfs_path: Path, output_gtfs_path: Path,
                 *, prefix_gtfs1: bool, id_prefix: str):
        self._first_gtfs_path = first_gtfs_path
        self._second_gtfs_path = second_gtfs_path
        self._output_gtfs_path = output_gtfs_path
        self._id_prefix = id_prefix
        if prefix_gtfs1:
            self._main_gtfs_path = second_gtfs_path
            self._attached_gtfs_path = first_gtfs_path
        else:
            self._main_gtfs_path = first_gtfs_path
            self._attached_gtfs_path = second_gtfs_path

    def merge(self):
        log_message('START GTFS folder merge')
        log_message(f'First GTFS folder: {self._first_gtfs_path}')
        log_message(f'Second GTFS folder: {self._second_gtfs_path}')
        log_message(f'Main GTFS folder: {self._main_gtfs_path}')
        log_message(f'ID prefix for attached GTFS: {self._id_prefix}')
        log_message(f'Output GTFS folder: {self._output_gtfs_path}')
        print()

        merger_path = Path(__file__).resolve().parent
        config = load_yaml_config(merger_path / 'config.yml', merger_path)
        schema = load_yaml_config(Path(config['gtfs_schema_path']))

        feed_info_merger = FeedInfoMerger()
        merged_feed, attached_start, attached_end = feed_info_merger.prepare(
            self._first_gtfs_path, self._second_gtfs_path, self._attached_gtfs_path,
        )
        log_message(f'Attached service date range: {attached_start} to {attached_end}')
        attached_calendar = AttachedCalendar(attached_start, attached_end)
        self._check_id_collisions('service_id', ['calendar.txt', 'calendar_dates.txt'])
        self._check_id_collisions('trip_id', ['trips.txt'])
        self._output_gtfs_path.mkdir(parents=True, exist_ok=True)
        feed_info_merger.write(self._output_gtfs_path, merged_feed, schema['tables']['feed_info'])
        print()

        agency_merger = AgencyMerger()
        agency_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['agency'],
        )
        print()

        calendar_merger = CalendarMerger()
        calendar_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['calendar'], self._id_prefix, attached_calendar,
        )
        print()

        calendar_dates_merger = CalendarDatesMerger()
        calendar_dates_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['calendar_dates'], self._id_prefix, attached_calendar,
        )
        attached_service_ids = attached_calendar.active_service_ids()
        print()

        routes_merger = RoutesMerger()
        attached_route_id_map = routes_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['routes'], self._id_prefix,
        )
        print()

        trips_merger = TripsMerger()
        discarded_trip_ids = trips_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['trips'], self._id_prefix, attached_route_id_map,
            attached_service_ids,
        )
        print()

        frequencies_merger = FrequenciesMerger()
        frequencies_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['frequencies'], self._id_prefix, discarded_trip_ids,
        )
        print()

        stops_merger = StopsMerger()
        stops_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['stops'],
        )
        print()

        transfers_merger = TransfersMerger()
        transfers_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['transfers'], self._id_prefix, attached_route_id_map,
            attached_service_ids, discarded_trip_ids,
        )
        print()

        stop_times_merger = StopTimesMerger()
        stop_times_merger.merge(
            self._main_gtfs_path, self._attached_gtfs_path, self._output_gtfs_path,
            schema['tables']['stop_times'], self._id_prefix, discarded_trip_ids,
        )
        print()

        log_message('DONE GTFS folder merge')

    def _check_id_collisions(self, id_column: str, filenames: List[str]):
        log_message(f'Checking for {id_column} collisions with the attached feed')
        main_ids_with_prefix: Set[str] = set()
        for filename in filenames:
            input_path = self._main_gtfs_path / filename
            with input_path.open('r', encoding='utf-8-sig', newline='') as csv_file:
                for row in csv.DictReader(csv_file):
                    main_id = row[id_column]
                    if main_id.startswith(self._id_prefix):
                        main_ids_with_prefix.add(main_id)

        if not main_ids_with_prefix:
            return

        for filename in filenames:
            input_path = self._attached_gtfs_path / filename
            with input_path.open('r', encoding='utf-8-sig', newline='') as csv_file:
                for row in csv.DictReader(csv_file):
                    attached_id = row[id_column]
                    output_id = f'{self._id_prefix}{attached_id}'
                    if output_id in main_ids_with_prefix:
                        raise ValueError(
                            f'{id_column} collision: attached ID {attached_id!r} maps to main ID {output_id!r}'
                        )
