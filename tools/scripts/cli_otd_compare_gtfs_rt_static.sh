set -Eeuo pipefail

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"

DATE_NOW=$(date +"%Y-%m-%d-%H%M")

source $DIR/common.sh

TOOL_FOLDER_PATH=$DIR/../gtfs-rt-static-compare
PYTHON_PATH=$TOOL_FOLDER_PATH/.venv/bin/python3

LOGFILE=$LOGS_BASEPATH/otd_compare_gtfs_rt_static-$DATE_NOW.log
touch "$LOGFILE"
symlink_latest $LOGFILE

DETAIL_REPORT_DATE_F=$(printf '%s\n' "$LOGFILE" | grep -Eo '[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}')
DETAIL_REPORT_URL="https://tools.opentransportdata.swiss/gtfs-rt-static-report/detail/$DETAIL_REPORT_DATE_F.json"

_run_comparison() {
    echo "Step 1/2: running cli_compare_latest.py ..." >>"$LOGFILE"
    if "$PYTHON_PATH" "$TOOL_FOLDER_PATH/cli_compare_latest.py" >>"$LOGFILE"; then
        echo "" >>"$LOGFILE"
    else
        return "$?"
    fi

    echo "Step 2/2: running cli_aggregate_monthly_reports_json.py ..." >>"$LOGFILE"
    "$PYTHON_PATH" "$TOOL_FOLDER_PATH/cli_aggregate_monthly_reports_json.py" --check-errors >>"$LOGFILE"
}

_render_html_report() {
    local report
    report=$(cat)
    printf '%s\n' 'Subject: FAIL: GTFS-RT -static compare issue' \
        'MIME-Version: 1.0' 'Content-Type: text/html; charset=UTF-8' \
        'Content-Transfer-Encoding: 8bit' ''
    if [[ "$report" == '<!doctype html>'* ]]; then
        printf '%s\n' "$report"
        return
    fi

    printf '%s\n' '<!doctype html>' '<html><body>' \
        '<h2>GTFS-RT -static compare issue</h2>' \
        '<p><a href="https://gtfs-rt.ch">Open dashboard</a></p>' \
        '<pre style="white-space: pre-wrap;">'
    printf '%s\n' "$report" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
    printf '%s\n' '</pre>' '</body></html>'
}

_run_comparison 2>&1 | _render_html_report
