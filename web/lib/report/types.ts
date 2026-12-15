/**
 * Rows the report reads from the database (PRD 14.8, 14.9). Signups carry no email: the report
 * counts opt-ins and never shows an address.
 */

import type { AbOrder, Variant } from "../server/contract";

export interface ReportSession {
  id: string;
  tester: string;
  created_at: Date;
  ab_order: AbOrder;
  platform: string | null;
  headphone_check: string | null;
  consent_at: Date | null;
  consent_transcripts: boolean;
}

export interface ReportEvent {
  session_id: string;
  t_client: Date | null;
  t_server: Date;
  type: string;
  variant: Variant | null;
  node: string | null;
  data: Record<string, unknown>;
}

export interface ReportSurvey {
  session_id: string;
  variant: Variant | null;
  question: string;
  answer: string;
}

export interface ReportSignup {
  session_id: string;
  created_at: Date;
}

/** Events are in the order the server stored them. */
export interface ReportRows {
  sessions: ReportSession[];
  events: ReportEvent[];
  surveys: ReportSurvey[];
  signups: ReportSignup[];
}
