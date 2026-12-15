import { notFound } from "next/navigation";
import { Player } from "@/components/Player";
import type { Phase } from "@/lib/player";
import { testerForToken } from "@/lib/server/tokens";

// Read TEST_TOKENS and the story settings on every request, so a link works as soon as its token is configured.
export const dynamic = "force-dynamic";

type Props = { params: Promise<{ token: string }> };

/** TEST_PHASE: "2" enables the phase 2 parts (transcript consent box, Q8); anything else is phase 1. */
function testPhase(raw: string | undefined): Phase {
  return raw?.trim() === "2" ? 2 : 1;
}

/**
 * Private test link (PRD 14.7). Unknown tokens get a 404, so links cannot be guessed from the page.
 * A valid token gets the player, with the settings it needs from the server environment. Only
 * these three values and the token reach the browser.
 */
export default async function TestPage({ params }: Props) {
  const { token } = await params;
  if (testerForToken(token) === null) {
    notFound();
  }

  return (
    <Player
      token={token}
      phase={testPhase(process.env.TEST_PHASE)}
      storyBaseUrl={process.env.STORY_BASE_URL?.trim() ?? ""}
      storyId={process.env.STORY_ID?.trim() || "ep00-la-crue"}
    />
  );
}
