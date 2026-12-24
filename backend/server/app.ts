import express from 'express';
import cors from 'cors';
import helmet from 'helmet';
import {rateLimit} from 'express-rate-limit';
import { PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { resolveVintages, summarize, type Observation } from './analysis.js';

const querySchema = z.object({
  period: z.string().regex(/^20\d{2}-(0[1-9]|1[0-2])$/).optional(),
  search: z.string().trim().max(80).default(''),
  direction: z.enum(['all','up','down','flat']).default('all'),
});

const prismaConnectionCodes = new Set([
  'P1000','P1001','P1002','P1003','P1008','P1010','P1011','P1013','P1017','P2024',
]);
const networkCodes = new Set([
  'ECONNREFUSED','ECONNRESET','ETIMEDOUT','EHOSTUNREACH','ENETUNREACH',
  'ENOTFOUND','EAI_AGAIN','ECONNABORTED','EPIPE',
]);
const tlsCodes = new Set([
  'ERR_TLS_CERT_ALTNAME_INVALID','ERR_SSL_WRONG_VERSION_NUMBER',
  'CERT_HAS_EXPIRED','DEPTH_ZERO_SELF_SIGNED_CERT','UNABLE_TO_VERIFY_LEAF_SIGNATURE',
]);

function safeDatabaseErrorCode(error: unknown): string {
  const pending: unknown[] = [error];
  const seen = new Set<object>();
  for (let depth = 0; depth < 4 && pending.length; depth++) {
    const current = pending.shift();
    if (!current || typeof current !== 'object' || seen.has(current)) continue;
    seen.add(current);
    const fields = current as {code?:unknown; errorCode?:unknown; cause?:unknown};
    for (const value of [fields.code, fields.errorCode]) {
      if (typeof value !== 'string') continue;
      if (prismaConnectionCodes.has(value)) return `PRISMA_${value}`;
      if (networkCodes.has(value)) return `NETWORK_${value}`;
      if (tlsCodes.has(value)) return `TLS_${value}`;
    }
    if (fields.cause && typeof fields.cause === 'object') pending.push(fields.cause);
  }
  return 'UNCLASSIFIED';
}

export function createApp(db = new PrismaClient()) {
  const app = express();
  app.set('trust proxy', 1);
  app.use(helmet());
  const origins = (process.env.FRONTEND_ORIGIN ?? 'http://localhost:5173').split(',');
  app.use(cors({ origin: origins }));
  app.use(rateLimit({windowMs:60_000, limit:120, standardHeaders:'draft-8', legacyHeaders:false}));
  // Render's first-deploy schema hook runs only after the service is healthy.
  // Keep process liveness independent from database readiness so that hook can
  // initialize a fresh database before /api/health reports it as ready.
  app.get('/api/live', (_req,res) => res.json({status:'ok'}));
  app.get('/api/health', async (_req,res) => {
    try { await db.$queryRaw`SELECT 1`; res.json({status:'ok', database:'connected'}); }
    catch (error) {
      console.error('Database health check failed', {code:safeDatabaseErrorCode(error)});
      res.status(503).json({status:'unavailable', message:'Database is unavailable.'});
    }
  });
  app.get('/api/dashboard', async (req,res) => {
    const parsed = querySchema.safeParse(req.query);
    if (!parsed.success) { res.status(400).json({error:'Invalid query', details:parsed.error.flatten()}); return; }
    try {
      const [raw, statuses] = await Promise.all([
        db.observation.findMany({include:{report:true}, where:{metric:{not:'diesel'}}}),
        db.sourceStatus.findMany(),
      ]);
      const {observations, conflicts} = resolveVintages(raw as Observation[]);
      const periods = [...new Set(observations.filter(o=>o.metric==='freight').map(o=>o.period))].sort().reverse();
      const period = parsed.data.period ?? periods[0] ?? null;
      const lanes = period ? summarize(observations, period, parsed.data.search, parsed.data.direction) : [];
      const latestDiesel = await db.observation.findFirst({where:{metric:'diesel'}, orderBy:{period:'desc'}});
      const diesel = latestDiesel ? await db.observation.findMany({where:{metric:'diesel',period:latestDiesel.period},include:{report:true}}) : [];
      res.set('Cache-Control','public, max-age=60');
      res.json({period, periods, lanes, observations, conflicts, statuses,
        diesel:resolveVintages(diesel as Observation[]).observations,
        methodology:{change:'(current / previous - 1) × 100; missing or zero denominator returns unavailable.',
          vintage:'Latest bulletin issue wins; conflicting older values are retained and listed.',
          diesel:'Monthly arithmetic mean only when every calendar day is present. Daily metro prices are context, not lane fuel costs.',
          scope:'Monthly round-trip rentals for 18-ton payloads. National indicators are proxies, not causal evidence or live truck availability.'}});
    } catch (error) {
      console.error('Dashboard query failed', error instanceof Error ? error.name : 'UnknownError');
      res.status(503).json({error:'Data is temporarily unavailable. Please retry later.'});
    }
  });
  app.get('/api/observations/:id', async (req,res) => {
    if (!/^[a-f0-9]{32}$/.test(req.params.id)) {res.status(400).json({error:'Invalid observation ID'}); return;}
    try {
      const row = await db.observation.findUnique({where:{id:req.params.id},include:{report:true}});
      if (!row) {res.status(404).json({error:'Observation not found'}); return;}
      const inputs = row.metric === 'diesel_monthly' ? await db.observation.findMany({where:{reportId:row.reportId, metric:'diesel',geography:row.geography, period:{startsWith:row.period}}}) : [];
      res.json({...row,inputs});
    } catch {res.status(503).json({error:'Data is temporarily unavailable.'});}
  });
  app.use((_req,res)=>{res.status(404).json({error:'Endpoint not found'});});
  return app;
}
