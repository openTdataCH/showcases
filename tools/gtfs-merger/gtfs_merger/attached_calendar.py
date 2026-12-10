from datetime import date, timedelta
from typing import Dict, Set


WEEKDAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')


class AttachedCalendar:
    def __init__(self, start_date: date, end_date: date):
        self._start_date = start_date.strftime('%Y%m%d')
        self._end_date = end_date.strftime('%Y%m%d')
        self._start_weekday = start_date.weekday()
        self._day_count = (end_date - start_date).days + 1
        self._date_offsets: Dict[str, int] = {}
        self._service_days: Dict[str, bytearray] = {}
        for offset in range(self._day_count):
            day = start_date + timedelta(days=offset)
            self._date_offsets[day.strftime('%Y%m%d')] = offset

    def clip_calendar_row(self, row: Dict[str, str]) -> bool:
        start_date = max(row['start_date'], self._start_date)
        end_date = min(row['end_date'], self._end_date)
        if start_date > end_date:
            return False

        row['start_date'] = start_date
        row['end_date'] = end_date
        first_day = self._date_offsets[start_date]
        last_day = self._date_offsets[end_date]
        enabled_weekdays = [row[weekday] == '1' for weekday in WEEKDAYS]
        service_days = bytearray(self._day_count)
        for offset in range(first_day, last_day + 1):
            weekday = (self._start_weekday + offset) % len(WEEKDAYS)
            if enabled_weekdays[weekday]:
                service_days[offset] = 1
        self._service_days[row['service_id']] = service_days
        return True

    def keep_exception(self, row: Dict[str, str]) -> bool:
        offset = self._date_offsets.get(row['date'])
        if offset is None:
            return False

        service_id = row['service_id']
        service_days = self._service_days.get(service_id)
        exception_type = row['exception_type']
        if exception_type == '1':
            if service_days is None:
                service_days = bytearray(self._day_count)
                self._service_days[service_id] = service_days
            service_days[offset] = 1
        elif exception_type == '2':
            if service_days is not None:
                service_days[offset] = 0
        else:
            raise ValueError(f'Invalid calendar_dates exception_type: {exception_type}')

        return True

    def active_service_ids(self) -> Set[str]:
        active_ids: Set[str] = set()
        for service_id, service_days in self._service_days.items():
            if 1 in service_days:
                active_ids.add(service_id)
        return active_ids
