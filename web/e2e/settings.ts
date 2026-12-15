/**
 * Settings shared by playwright.config.ts and the end-to-end tests.
 *
 * The test server is a production build of the app made with NEXT_PUBLIC_E2E=1 (audio files cut
 * to about a second, and the read back route app/test/[token]/e2e), with the in-memory store and
 * the fake render of the reference story served from public/dev-story.
 */

export const E2E_PORT = 3100;
export const E2E_BASE_URL = `http://127.0.0.1:${E2E_PORT}`;
/** Labels starting with EVAL are dry runs: they do not shift the A/B balance of real testers. */
export const E2E_TOKEN = "e2e-dry-run";
export const E2E_TESTER = "EVAL-E2E";
export const STORY_ID = "ep00-la-crue";

/**
 * Phase 2 (Test 2, the talk scenes with the microphone): a second server on the same build, with
 * TEST_PHASE=2. Each server keeps its own in-memory store.
 */
export const E2E_PHASE2_PORT = 3101;
export const E2E_PHASE2_BASE_URL = `http://127.0.0.1:${E2E_PHASE2_PORT}`;
