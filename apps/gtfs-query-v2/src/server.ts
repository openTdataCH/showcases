import express, { type ErrorRequestHandler } from 'express';
import { getGtfsSnapshot } from './gtfs-databases.ts';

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

const host = '127.0.0.1';
let port = 3000;
if (process.env.PORT) {
  port = Number(process.env.PORT);
}

const app = express();

app.get('/health', (req, res) => {
  res.json({ status: 'ok' });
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
