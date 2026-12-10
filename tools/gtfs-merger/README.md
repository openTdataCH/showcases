# GTFS merger

Merge two GTFS folders into one output folder. GTFS1 is the earlier dataset and GTFS2 is the later dataset.

This merger is intended for consecutive Swiss GTFS timetable publications, such as the current and upcoming timetables. Use the current timetable as GTFS1 and the upcoming timetable as GTFS2. The merge rules assume a shared agency and stop ID scheme; merging arbitrary feeds from different providers is not supported.

## Choose the main feed

Supply exactly one prefix option. Its value is prepended verbatim to the selected feed's service and trip IDs and to route IDs that need to be renamed. Include any separator in the value.

| Option | Main feed | Attached feed |
| --- | --- | --- |
| `--prefix-gtfs1 d1.` | GTFS2 | GTFS1, with prefix `d1.` |
| `--prefix-gtfs2 d2.` | GTFS1 | GTFS2, with prefix `d2.` |

The main feed keeps its IDs and takes priority for shared agency and stop IDs. Feed metadata always uses GTFS1 as the earlier feed and GTFS2 as the later feed.

## Merge rules

Output columns and their order come from the schema selected by `gtfs_schema_path` in `gtfs_merger/config.yml`. The Swiss schema includes `didok` in `stops.txt`.

Except for `feed_info`, process the main feed first and then the attached feed. The merger checks for service and trip ID collisions between feeds after applying the prefix and before writing output.

The attached feed contributes service only within its own `feed_start_date` and `feed_end_date`, inclusive. The merger skips attached trips without any active service days in that window and removes their references from frequencies, stop times, and transfers.

| Table | Merge rules |
| --- | --- |
| `feed_info` | Use GTFS1's start date and GTFS2's end date. GTFS1's start and end dates must each precede the corresponding GTFS2 date. Gaps are allowed. Combine versions as `db1:<version1>+gtfs2:<version2>` and take the other fields from GTFS1. |
| `agency` | Keep the first row for each `agency_id`, giving the main feed priority. |
| `calendar` | Prefix the attached feed's `service_id` and clip its date ranges to the attachment window. |
| `calendar_dates` | Prefix the attached feed's `service_id` and keep its exceptions within the attachment window. |
| `frequencies` | Prefix the attached feed's `trip_id`. |
| `routes` | Keep route IDs that appear in only one feed. For a shared `route_id`, reuse the main route when `agency_id`, `route_short_name`, `route_desc`, and `route_type` match. Treat missing optional values as empty strings. Otherwise, prefix the attached route's ID. Raise an error if the resulting route ID is already in use. |
| `trips` | Prefix the attached feed's `service_id` and `trip_id`. Map its `route_id` to the merged route ID and raise an error if the reference cannot be resolved. |
| `stop_times` | Prefix the attached feed's `trip_id` and keep its `stop_id`. |
| `stops` | Keep the first row for each `stop_id`, giving the main feed priority. Preserve `parent_station` values. |
| `transfers` | Prefix the attached feed's nonempty `from_trip_id`, `to_trip_id`, and `service_id`. Map its nonempty `from_route_id` and `to_route_id` to the merged route IDs and raise an error if a reference cannot be resolved. Preserve stop references and empty optional IDs. Keep one copy of each exact output row. |

## Installation

```
$ bash bootstrap.sh 
```

## Usage

To keep the earlier feed as the main feed and attach the later feed with the prefix `d2-`, run this from `tools/gtfs-merger`.

```bash
python3 cli_merge_gtfs.py \
  --gtfs1 /path/to/earlier-gtfs \
  --gtfs2 /path/to/later-gtfs \
  --prefix-gtfs2 d2- \
  --output-gtfs /path/to/merged-gtfs
```

The output folder is created if it does not exist.
