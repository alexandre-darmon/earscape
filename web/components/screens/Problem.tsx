"use client";

import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, Frame, Text, Title } from "../ui";

/**
 * The session stopped on an error it cannot recover from (PlayerSession "error" view). Reloading
 * the page starts again from the Accueil screen; the tester keeps the same A/B order.
 */
export function Problem() {
  const e = COPY.error;
  return (
    <Frame bottom={<Button onClick={() => window.location.reload()}>{fr(e.reload)}</Button>}>
      <div className="flex flex-col gap-4">
        <Title>{fr(e.title)}</Title>
        <Text>{fr(e.text)}</Text>
      </div>
    </Frame>
  );
}
