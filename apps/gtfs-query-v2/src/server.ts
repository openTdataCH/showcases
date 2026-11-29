import express, { type ErrorRequestHandler } from 'express';
import { getGtfsSnapshotFile, openGtfsSnapshot, type GtfsSnapshot, type GtfsSnapshotFile } from './gtfs-db.ts';
import { getOrBuildStopsResponse, getStopsCachePath, sendCachedStops, sendStopsResponse } from './stops-cache.ts';

interface ApiErrorDetails {
  code: string;
  message: string;
  gtfs_day?: string;
}

class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly gtfsDay: string | undefined;

  constructor(status: number, code: string, message: string, gtfsDay?: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.gtfsDay = gtfsDay;
  }
}

function isGtfsDay(value: unknown): value is string {
  if (typeof value !== 'string') {
    return false;
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return false;
  }
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) {
    return false;
  }
  const formattedDay = date.toISOString().slice(0, 10);
  return value === formattedDay;
}

function requireGtfsSnapshotFile(requestedDay: unknown): GtfsSnapshotFile {
  if (requestedDay !== undefined) {
    if (!isGtfsDay(requestedDay)) {
      throw new ApiError(400, 'invalid_gtfs_day', 'Provide one valid gtfs_day in YYYY-MM-DD format.');
    }
  }

  const snapshot = getGtfsSnapshotFile(requestedDay);
  if (snapshot === undefined) {
    let message = 'No GTFS database is currently available.';
    if (requestedDay !== undefined) {
      message = `No GTFS database is available for ${requestedDay}.`;
    }
    throw new ApiError(404, 'gtfs_snapshot_unavailable', message, requestedDay);
  }

  return snapshot;
}

function requireGtfsSnapshot(requestedDay: unknown): GtfsSnapshot {
  const snapshotFile = requireGtfsSnapshotFile(requestedDay);
  return openGtfsSnapshot(snapshotFile);
}

function requireGtfsTable(snapshot: GtfsSnapshot, tableName: string) {
  const table = snapshot.database.prepare("SELECT 1 FROM main.sqlite_schema WHERE type = 'table' AND name = ?").get(tableName);
  if (table === undefined) {
    const message = `This GTFS snapshot has no ${tableName} table.`;
    throw new ApiError(404, `${tableName}_missing`, message, snapshot.gtfsDay);
  }
}

const host = '127.0.0.1';
let port = 3000;
if (process.env.PORT) {
  port = Number(process.env.PORT);
}

const app = express();

app.use((req, res, next) => {
  res.set('Access-Control-Allow-Origin', '*');
  if (req.method === 'OPTIONS') {
    const requestedMethod = req.get('Access-Control-Request-Method');
    if (requestedMethod !== undefined) {
      res.set('Access-Control-Allow-Methods', 'GET, HEAD');
      res.vary('Access-Control-Request-Headers');
      const requestedHeaders = req.get('Access-Control-Request-Headers');
      if (requestedHeaders !== undefined) {
        res.set('Access-Control-Allow-Headers', requestedHeaders);
      }
      res.status(204).end();
      return;
    }
  }

  next();
});

app.get('/health', (req, res) => {
  res.json({ status: 'ok' });
});

app.get('/feed_info', (req, res) => {
  const snapshot = requireGtfsSnapshot(req.query.gtfs_day);
  requireGtfsTable(snapshot, 'feed_info');
  const { database, gtfsDay } = snapshot;

  const rows = database.prepare('SELECT * FROM main.feed_info LIMIT 2').all();
  if (rows.length !== 1) {
    let rowCount = 'more than one row';
    if (rows.length === 0) {
      rowCount = 'zero rows';
    }
    const message = `Expected exactly one row in feed_info, but found ${rowCount}.`;
    throw new ApiError(422, 'invalid_feed_info_row_count', message, gtfsDay);
  }

  res.json(rows[0]);
});

app.get('/agency', (req, res) => {
  const snapshot = requireGtfsSnapshot(req.query.gtfs_day);
  requireGtfsTable(snapshot, 'agency');
  requireGtfsTable(snapshot, 'link_agency');
  const sql = `
    SELECT agency.ROWID AS ROWID, agency.*, link_agency.has_gtfs_rt, link_agency.day_bits
    FROM main.agency AS agency
    INNER JOIN main.link_agency AS link_agency ON link_agency.agency_id = agency.agency_id
  `;
  const rows = snapshot.database.prepare(sql).all();
  res.json({
    metadata: {
      gtfs_day: snapshot.gtfsDay,
      rows_no: rows.length
    },
    rows
  });
});

app.get('/routes', (req, res) => {
  const snapshot = requireGtfsSnapshot(req.query.gtfs_day);
  requireGtfsTable(snapshot, 'routes');
  const rows = snapshot.database.prepare('SELECT ROWID AS ROWID, * FROM main.routes').all();
  res.json({
    metadata: {
      gtfs_day: snapshot.gtfsDay,
      rows_no: rows.length
    },
    rows
  });
});

app.get('/stops', async (req, res) => {
  const snapshotFile = requireGtfsSnapshotFile(req.query.gtfs_day);
  const cachePath = getStopsCachePath(snapshotFile.gtfsDay);
  const sentCachedResponse = await sendCachedStops(req, res, cachePath);
  if (sentCachedResponse) {
    return;
  }

  const body = await getOrBuildStopsResponse(cachePath, () => {
    const snapshot = requireGtfsSnapshot(snapshotFile.gtfsDay);
    requireGtfsTable(snapshot, 'stops');
    const rows = snapshot.database.prepare('SELECT ROWID AS ROWID, * FROM main.stops').all();
    const body = JSON.stringify({
      metadata: {
        gtfs_day: snapshot.gtfsDay,
        rows_no: rows.length
      },
      rows
    });
    return body;
  });
  sendStopsResponse(req, res, body);
});

const handleError: ErrorRequestHandler = (error: unknown, req, res, next) => {
  if (res.headersSent) {
    next(error);
    return;
  }
  if (error instanceof ApiError) {
    const details: ApiErrorDetails = { code: error.code, message: error.message };
    if (error.gtfsDay !== undefined) {
      details.gtfs_day = error.gtfsDay;
    }
    res.status(error.status).json({ error: details });
    return;
  }

  console.error(error);
  res.status(500).json({
    error: {
      code: 'internal_error',
      message: 'The server could not read the GTFS data.'
    }
  });
};

app.use(handleError);

const server = app.listen(port, host);
server.on('listening', () => {
  console.log(`GTFS Query v2 listening on http://${host}:${port}`);
});
