/** POST /api/session (PRD 14.5, 14.7) and the checks shared by every route. */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setStoreForTests } from "@/lib/server/db";
import { POST } from "@/app/api/session/route";
import { errorOf, request, useMemoryStore } from "./helpers/api";

afterEach(() => {
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

async function create(body: unknown, token = "k7f3") {
  return POST(request(body, { "x-earscape-token": token }));
}

describe("POST /api/session", () => {
  it("creates a session for the token's tester label and returns its id and order", async () => {
    const store = useMemoryStore();
    const response = await create({ platform: "ios" });
    expect(response.status).toBe(201);
    const body = (await response.json()) as { session_id: string; ab_order: string };
    expect(body.ab_order).toBe("plain-rich");
    expect(await store.getSession(body.session_id)).toMatchObject({ tester: "T01", platform: "ios" });
  });

  it("alternates the order by tester, EVAL testers left out, and keeps a returning tester's order", async () => {
    useMemoryStore();
    const orders = [];
    for (const token of ["k7f3", "p2m9", "e0v1", "k7f3", "p2m9"]) {
      const response = await create({ platform: "android" }, token);
      orders.push(((await response.json()) as { ab_order: string }).ab_order);
    }
    expect(orders).toEqual(["plain-rich", "rich-plain", "plain-rich", "plain-rich", "rich-plain"]);
  });

  it("honors an explicit ab_order in development only", async () => {
    useMemoryStore();
    const dev = await create({ platform: "desktop", ab_order: "rich-plain" });
    expect(((await dev.json()) as { ab_order: string }).ab_order).toBe("rich-plain");

    vi.stubEnv("NODE_ENV", "production");
    // T02 is the second tester, so the alternation gives rich-plain whatever the body asks.
    const prod = await create({ platform: "desktop", ab_order: "plain-rich" }, "p2m9");
    expect(prod.status).toBe(201);
    expect(((await prod.json()) as { ab_order: string }).ab_order).toBe("rich-plain");
    const next = await create({ platform: "desktop", ab_order: "rich-plain" }, "q4r8");
    expect(((await next.json()) as { ab_order: string }).ab_order).toBe("plain-rich");
  });

  it("rejects an invalid platform or ab_order with 400", async () => {
    useMemoryStore();
    for (const body of [{}, { platform: "windows" }, { platform: "ios", ab_order: "rich-rich" }, [], "null"]) {
      const response = await create(body);
      expect(await errorOf(response)).toMatchObject({ status: 400, error: "invalid_body" });
    }
    const response = await create("{not json");
    expect(await errorOf(response)).toMatchObject({ status: 400, error: "invalid_body", message: "body is not valid JSON" });
  });

  it("rejects a missing or unknown token with 401", async () => {
    useMemoryStore();
    const cases: Record<string, string>[] = [{}, { "x-earscape-token": "" }, { "x-earscape-token": "wrong" }, { "x-earscape-token": "constructor" }];
    for (const headers of cases) {
      const response = await POST(request({ platform: "ios" }, headers));
      expect(await errorOf(response)).toMatchObject({ status: 401, error: "invalid_token" });
    }
  });

  it("refuses every token when TEST_TOKENS is missing", async () => {
    useMemoryStore();
    vi.stubEnv("TEST_TOKENS", "");
    expect((await create({ platform: "ios" })).status).toBe(401);
  });

  it("rejects a body over the size limit with 413", async () => {
    useMemoryStore();
    const response = await create({ platform: "ios", padding: "x".repeat(2000) });
    expect(await errorOf(response)).toMatchObject({ status: 413, error: "body_too_large" });
  });

  it("answers 500 without details when the store fails, and logs no body", async () => {
    const store = useMemoryStore();
    vi.spyOn(store, "createSession").mockRejectedValue(new Error("connection refused"));
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const response = await create({ platform: "ios" });
    expect(await errorOf(response)).toMatchObject({ status: 500, error: "server_error" });
    expect(log).toHaveBeenCalledWith("[api/session] Error: connection refused");
  });

  it("logs only the code of a database error, which may quote a value", async () => {
    const store = useMemoryStore();
    const error = Object.assign(new Error('invalid input syntax for type uuid: "secret"'), { name: "NeonDbError", code: "22P02" });
    vi.spyOn(store, "createSession").mockRejectedValue(error);
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    await create({ platform: "ios" });
    expect(log).toHaveBeenCalledWith("[api/session] NeonDbError (code 22P02): database error");
  });
});

describe("route configuration", () => {
  it("runs every API route on Node.js, in the Paris region set by vercel.json", async () => {
    const routes = {
      session: await import("@/app/api/session/route"),
      events: await import("@/app/api/events/route"),
      survey: await import("@/app/api/survey/route"),
      signup: await import("@/app/api/signup/route"),
    };
    for (const [name, route] of Object.entries(routes)) {
      expect(route.runtime, name).toBe("nodejs");
      expect(typeof route.POST, name).toBe("function");
    }
    const vercel = JSON.parse(readFileSync(fileURLToPath(new URL("../vercel.json", import.meta.url)), "utf8")) as { regions: string[] };
    expect(vercel.regions).toEqual(["cdg1"]);
  });

  it("never reads the IP address or the user agent", () => {
    for (const file of ["lib/server/http.ts", "lib/server/db.ts", "app/api/session/route.ts", "app/api/events/route.ts", "app/api/survey/route.ts", "app/api/signup/route.ts"]) {
      const source = readFileSync(fileURLToPath(new URL(`../${file}`, import.meta.url)), "utf8");
      expect(source, file).not.toMatch(/user-agent|x-forwarded-for|x-real-ip|request\.ip\b|geolocation/i);
    }
  });
});
