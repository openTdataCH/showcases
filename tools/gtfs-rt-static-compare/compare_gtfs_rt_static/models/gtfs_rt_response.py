from typing import Optional

from google.transit import gtfs_realtime_pb2

from .gtfs_rt import Entity, Header, StopTime, StopTimeUpdate, Trip, TripUpdate
from .gtfs_rt import GTFS_RT_Response as BaseGTFSRTResponse


def _stop_time_from_gtfs_rt_pb(event: gtfs_realtime_pb2.TripUpdate.StopTimeEvent) -> StopTime:
    stop_time = StopTime()
    if event.HasField('delay'):
        stop_time.delay = event.delay
    if event.HasField('time'):
        stop_time.time = event.time
    return stop_time


def _stop_time_update_from_gtfs_rt_pb(update: gtfs_realtime_pb2.TripUpdate.StopTimeUpdate) -> StopTimeUpdate:
    relationship = gtfs_realtime_pb2.TripUpdate.StopTimeUpdate.ScheduleRelationship.Name(update.schedule_relationship)
    stop_time_update = StopTimeUpdate(
        stopSequence=update.stop_sequence,
        stopId=update.stop_id,
        scheduleRelationship=relationship,
    )
    if update.HasField('arrival'):
        stop_time_update.arrival = _stop_time_from_gtfs_rt_pb(update.arrival)
    if update.HasField('departure'):
        stop_time_update.departure = _stop_time_from_gtfs_rt_pb(update.departure)
    return stop_time_update


def _entity_from_gtfs_rt_pb(feed_entity: gtfs_realtime_pb2.FeedEntity) -> Entity:
    trip_update = feed_entity.trip_update
    trip_descriptor = trip_update.trip
    relationship = gtfs_realtime_pb2.TripDescriptor.ScheduleRelationship.Name(trip_descriptor.schedule_relationship)
    trip = Trip(
        tripId=trip_descriptor.trip_id,
        routeId=trip_descriptor.route_id,
        startTime=trip_descriptor.start_time,
        startDate=trip_descriptor.start_date,
        scheduleRelationship=relationship,
    )

    stop_time_updates: list[StopTimeUpdate] = []
    for update in trip_update.stop_time_update:
        stop_time_update = _stop_time_update_from_gtfs_rt_pb(update)
        stop_time_updates.append(stop_time_update)

    is_deleted: Optional[bool] = None
    if feed_entity.HasField('is_deleted'):
        is_deleted = feed_entity.is_deleted

    entity = Entity(
        id=feed_entity.id,
        tripUpdate=TripUpdate(trip=trip, stopTimeUpdate=stop_time_updates),
        isDeleted=is_deleted,
    )
    return entity


class GTFS_RT_Response(BaseGTFSRTResponse):
    @staticmethod
    def from_gtfs_rt_pb(snapshot_data: bytes) -> 'GTFS_RT_Response':
        feed = gtfs_realtime_pb2.FeedMessage.FromString(snapshot_data)
        if not feed.IsInitialized():
            missing_fields = ', '.join(feed.FindInitializationErrors())
            raise ValueError(f'GTFS-RT protobuf is missing required fields: {missing_fields}')

        feed_header = feed.header
        if not feed_header.HasField('timestamp'):
            raise ValueError('GTFS-RT protobuf header is missing timestamp')
        if not feed_header.feed_version:
            raise ValueError('GTFS-RT protobuf header is missing feed_version')

        incrementality = gtfs_realtime_pb2.FeedHeader.Incrementality.Name(feed_header.incrementality)
        header = Header(
            gtfsRealtimeVersion=feed_header.gtfs_realtime_version,
            incrementality=incrementality,
            timestamp=feed_header.timestamp,
            feedVersion=feed_header.feed_version,
        )

        entities: list[Entity] = []
        for feed_entity in feed.entity:
            if feed_entity.HasField('trip_update'):
                entity = _entity_from_gtfs_rt_pb(feed_entity)
                entities.append(entity)

        response = GTFS_RT_Response(header=header, entity=entities)
        return response
