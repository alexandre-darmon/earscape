import type { NextConfig } from "next";

// The end-to-end test build (`npm run e2e`, NEXT_PUBLIC_E2E=1) cuts every audio file to about a
// second and opens a read-back route. It runs on this machine or in CI only: a Vercel build with
// the flag stops here, so a stray environment variable can never ship it to testers.
if (process.env.NEXT_PUBLIC_E2E === "1" && process.env.VERCEL !== undefined && process.env.VERCEL !== "") {
  throw new Error(
    "NEXT_PUBLIC_E2E=1 is only for the local end-to-end test build (npm run e2e). Remove it from the Vercel environment variables.",
  );
}

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // `next dev` would otherwise write web/AGENTS.md (agent rules and upgrade notes). CLAUDE.md holds
  // the instructions for agents in this repo; that file is not ignored by git and breaks its rules.
  agentRules: false,
  experimental: { agentUpgrade: false },
  // Test links are private: ask search engines not to index any page (PRD 14.1).
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }],
      },
    ];
  },
};

export default nextConfig;
