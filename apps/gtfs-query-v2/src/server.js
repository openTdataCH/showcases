import express from 'express';

const host = '127.0.0.1';
let port = 3000;
if (process.env.PORT) {
  port = Number(process.env.PORT);
}

const app = express();

app.get('/health', (req, res) => {
  res.json({ status: 'ok' });
});

const server = app.listen(port, host);
server.on('listening', () => {
  console.log(`GTFS Query v2 listening on http://${host}:${port}`);
});
