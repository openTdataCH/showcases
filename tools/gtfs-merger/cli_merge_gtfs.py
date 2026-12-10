import argparse
from pathlib import Path

from gtfs_merger.gtfs_merger import GTFS_Merger


def main():
    parser = argparse.ArgumentParser(
        description='Merge two GTFS folders'
    )
    parser.add_argument('--gtfs1', type=Path, required=True)
    parser.add_argument('--gtfs2', type=Path, required=True)
    parser.add_argument('--output-gtfs', type=Path, required=True)
    prefix_group = parser.add_mutually_exclusive_group(required=True)
    prefix_group.add_argument(
        '--prefix-gtfs1', metavar='PREFIX',
        help='Prefix IDs from GTFS1. Use GTFS2 as the main feed.',
    )
    prefix_group.add_argument(
        '--prefix-gtfs2', metavar='PREFIX',
        help='Prefix IDs from GTFS2. Use GTFS1 as the main feed.',
    )
    args = parser.parse_args()

    prefix_gtfs1 = args.prefix_gtfs1 is not None
    if prefix_gtfs1:
        id_prefix = args.prefix_gtfs1
    else:
        id_prefix = args.prefix_gtfs2

    if not id_prefix.strip():
        parser.error('The ID prefix must contain at least one non-whitespace character.')

    merger = GTFS_Merger(
        args.gtfs1, args.gtfs2, args.output_gtfs,
        prefix_gtfs1=prefix_gtfs1, id_prefix=id_prefix,
    )
    merger.merge()


if __name__ == '__main__':
    main()
