import os, sys

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import requests

from .helpers.config_helpers import load_env_vars
from .models.gtfs_rt_response import GTFS_RT_Response

def fetch_latest(app_config: dict, gtfs_rt_snapshot_path: Path) -> GTFS_RT_Response:
    if gtfs_rt_snapshot_path.is_file():
        snapshot_data = gtfs_rt_snapshot_path.read_bytes()
        gtfs_rt_response = GTFS_RT_Response.from_gtfs_rt_pb(snapshot_data)
        return gtfs_rt_response

    snapshot_data = _fetch_latest_gtfs_rt_resource(app_config)
    gtfs_rt_response = GTFS_RT_Response.from_gtfs_rt_pb(snapshot_data)

    gtfs_rt_snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=gtfs_rt_snapshot_path.parent) as temp_dir:
        temp_path = Path(temp_dir) / 'snapshot.tmp'
        temp_path.write_bytes(snapshot_data)
        temp_path.replace(gtfs_rt_snapshot_path)

    return gtfs_rt_response

def compute_resource_snapshot_path(resource_path_template: str, fetch_dt: datetime):
    dt_year = fetch_dt.strftime('%Y')
    dt_month = fetch_dt.strftime('%m')
    dt_day = fetch_dt.strftime('%d')
    dt_hhmm = fetch_dt.strftime('%H%M')
    
    resource_path = resource_path_template.replace('[YEAR]', dt_year)
    resource_path = resource_path.replace('[MONTH]', dt_month)
    resource_path = resource_path.replace('[DAY]', dt_day)
    resource_path = resource_path.replace('[HHMM]', dt_hhmm)
    
    return Path(resource_path)

def _fetch_latest_gtfs_rt_resource(app_config: dict) -> bytes:
    url = app_config['opentransportdata']['gtfs_rt_url']
    
    dotenv_path = app_config['resource_paths']['dotenv_path']
    load_env_vars(dotenv_path)

    api_key = os.environ.get('OTD_KEY')
    if not api_key:
        print('ERROR - OTD_KEY env not found')
    
    http_headers = {
        'Authorization': f'Bearer {api_key}'
    }
    
    response = requests.get(url, headers=http_headers, timeout=10)
    if response.status_code != 200:
        print(f'ERROR - broken response fom {url}')
        print(response.text)
        sys.exit(1)
    
    return response.content
