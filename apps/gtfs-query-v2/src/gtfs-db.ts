import { readFileSync, statSync, type Stats } from 'node:fs';
import { resolve } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';
import type { GTFS_Static_DB_Catalog_Item_JSON, GTFS_Static_DB_Catalog_JSON } from './models/gtfs_catalog.ts';

interface CatalogItem extends Omit<GTFS_Static_DB_Catalog_Item_JSON, 'db_relative_path'> {
  db_relative_path: string | null;
}

interface Catalog extends Omit<GTFS_Static_DB_Catalog_JSON, 'items'> {
  items: CatalogItem[];
}

interface DatabaseConnection {
  database: DatabaseSync;
  stats: Stats;
}

export interface GtfsSnapshot {
  gtfsDay: string;
  database: DatabaseSync;
}

export interface GtfsSnapshotFile {
  gtfsDay: string;
  path: string;
  stats: Stats;
}

const databaseDirectory = fileURLToPath(new URL('../data/gtfs-static-dbs/', import.meta.url));
const catalogPath = resolve(databaseDirectory, 'gtfs-static-dbs.json');
const catalogCheckIntervalMs = 60_000;
const historicalConnectionLimit = 2;

let catalogStats: Stats | undefined;
let nextCatalogCheckAt = 0;
let latestGtfsDay = '';
let databasePathsByDay = new Map<string, string>();
const connections = new Map<string, DatabaseConnection>();

function isSameFile(previous: Stats, current: Stats | undefined): boolean {
  if (current === undefined) {
    return false;
  }
  if (previous.dev !== current.dev) {
    return false;
  }
  return previous.ino === current.ino;
}

function catalogHasChanged(stats: Stats): boolean {
  if (catalogStats === undefined) {
    return true;
  }
  if (!isSameFile(catalogStats, stats)) {
    return true;
  }
  return catalogStats.mtimeMs !== stats.mtimeMs;
}

function readCatalog(stats: Stats) {
  const catalog = JSON.parse(readFileSync(catalogPath, 'utf8')) as Catalog;
  const pathsByDay = new Map<string, string>();
  let newestDay = '';
  for (const item of catalog.items) {
    if (item.db_relative_path === null) {
      continue;
    }
    const path = resolve(databaseDirectory, item.db_relative_path);
    pathsByDay.set(item.gtfs_day, path);
    if (item.gtfs_day > newestDay) {
      newestDay = item.gtfs_day;
    }
  }

  databasePathsByDay = pathsByDay;
  latestGtfsDay = newestDay;
  catalogStats = stats;
}

function closeConnection(path: string, connection: DatabaseConnection) {
  connection.database.close();
  connections.delete(path);
}

function trimConnections() {
  const latestPath = databasePathsByDay.get(latestGtfsDay);
  let limit = historicalConnectionLimit;
  if (latestPath !== undefined) {
    if (connections.has(latestPath)) {
      limit += 1;
    }
  }

  // Map iteration follows insertion order. Each access moves its entry to the end.
  for (const [path, connection] of connections) {
    if (connections.size <= limit) {
      break;
    }
    if (path !== latestPath) {
      closeConnection(path, connection);
    }
  }
}

function refreshCatalog() {
  const now = Date.now();
  if (now < nextCatalogCheckAt) {
    return;
  }

  try {
    const stats = statSync(catalogPath);
    if (catalogHasChanged(stats)) {
      readCatalog(stats);
    }
  } catch (error) {
    if (catalogStats === undefined) {
      throw error;
    }
    console.error('Could not refresh the GTFS database catalog.', error);
  }

  const availablePaths = new Set(databasePathsByDay.values());
  for (const [path, connection] of connections) {
    if (!availablePaths.has(path)) {
      closeConnection(path, connection);
      continue;
    }
    const stats = statSync(path, { throwIfNoEntry: false });
    if (!isSameFile(connection.stats, stats)) {
      closeConnection(path, connection);
    }
  }
  trimConnections();
  nextCatalogCheckAt = now + catalogCheckIntervalMs;
}

export function getGtfsSnapshotFile(requestedDay?: string): GtfsSnapshotFile | undefined {
  refreshCatalog();

  let gtfsDay = requestedDay;
  if (gtfsDay === undefined) {
    gtfsDay = latestGtfsDay;
  }
  const path = databasePathsByDay.get(gtfsDay);
  if (path === undefined) {
    return undefined;
  }

  const stats = statSync(path, { throwIfNoEntry: false });
  if (stats === undefined) {
    return undefined;
  }
  return { gtfsDay, path, stats };
}

export function openGtfsSnapshot(snapshotFile: GtfsSnapshotFile): GtfsSnapshot {
  const { gtfsDay, path, stats } = snapshotFile;
  let connection = connections.get(path);
  if (connection !== undefined) {
    if (!isSameFile(connection.stats, stats)) {
      closeConnection(path, connection);
      connection = undefined;
    }
  }

  if (connection === undefined) {
    const database = new DatabaseSync(path, { readOnly: true });
    connection = { database, stats };
  } else {
    connections.delete(path);
  }

  connections.set(path, connection);
  trimConnections();
  return { gtfsDay, database: connection.database };
}
