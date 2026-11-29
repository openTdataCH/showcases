import { randomUUID } from 'node:crypto';
import { mkdir, open, rename, rm, writeFile, type FileHandle } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { pipeline } from 'node:stream/promises';
import { fileURLToPath } from 'node:url';
import type { Request, Response } from 'express';

const cacheDirectory = fileURLToPath(new URL('../data/gtfs-query-db-cache/', import.meta.url));
const cacheFilename = 'stops_v1.json';
const pendingResponses = new Map<string, Promise<string>>();

export function getStopsCachePath(gtfsDay: string): string {
  const cachePath = resolve(cacheDirectory, gtfsDay, cacheFilename);
  return cachePath;
}

export async function sendCachedStops(req: Request, res: Response, cachePath: string): Promise<boolean> {
  let file: FileHandle;
  try {
    file = await open(cachePath, 'r');
  } catch (error) {
    const fileError = error as NodeJS.ErrnoException;
    if (fileError.code !== 'ENOENT') {
      console.error('Could not open the GTFS stops cache.', error);
    }
    return false;
  }

  try {
    const stats = await file.stat();
    if (!stats.isFile()) {
      return false;
    }

    res.type('json');
    res.set('Content-Length', String(stats.size));
    if (req.method === 'HEAD') {
      res.end();
      return true;
    }

    await pipeline(file.createReadStream(), res);
    return true;
  } finally {
    await file.close();
  }
}

async function storeStopsResponse(cachePath: string, body: string) {
  const parentDirectory = dirname(cachePath);
  const temporaryPath = `${cachePath}.${randomUUID()}.tmp`;
  try {
    await mkdir(parentDirectory, { recursive: true });
    await writeFile(temporaryPath, body, { flag: 'wx' });
    await rename(temporaryPath, cachePath);
  } catch (error) {
    console.error('Could not write the GTFS stops cache.', error);
    try {
      await rm(temporaryPath, { force: true });
    } catch (cleanupError) {
      console.error('Could not remove the temporary GTFS stops cache file.', cleanupError);
    }
  }
}

export async function getOrBuildStopsResponse(cachePath: string, buildBody: () => string): Promise<string> {
  const pending = pendingResponses.get(cachePath);
  if (pending !== undefined) {
    return pending;
  }

  const body = buildBody();

  const write = storeStopsResponse(cachePath, body).then(() => {
    return body;
  });
  pendingResponses.set(cachePath, write);
  try {
    return await write;
  } finally {
    pendingResponses.delete(cachePath);
  }
}

export function sendStopsResponse(req: Request, res: Response, body: string) {
  res.type('json');
  res.set('Content-Length', String(Buffer.byteLength(body)));
  if (req.method === 'HEAD') {
    res.end();
    return;
  }
  res.end(body);
}
