/**
 * POST /api/talk (PRD 14.7, 15): map one voice or text input of a talk scene to an intent.
 *
 * Multipart form: `meta` (JSON), and `audio` (WAV, 16 kHz mono, at most 25 s) or `text` (at most
 * 500 characters). Returns 200 `{ transcript, intent, confidence, quote, latency_ms, fallback, ... }`.
 * The contract, its errors and an example are in lib/server/contract.ts; the steps in lib/server/talk.ts.
 */

import { TALK_MAX_BODY_BYTES } from "@/lib/server/contract";
import { apiRoute } from "@/lib/server/http";
import { handleTalk } from "@/lib/server/talk";

export const runtime = "nodejs";
// Transcription (8 s) and classification (6 s) at most, plus the database: well under 30 seconds.
export const maxDuration = 30;

export const POST = apiRoute({ name: "api/talk", maxBytes: TALK_MAX_BODY_BYTES, needsSession: true, body: "raw" }, (context) =>
  handleTalk(context),
);
