import { notFound } from "next/navigation";
import { testerForToken } from "@/lib/server/tokens";

// Read TEST_TOKENS on every request, so a link works as soon as its token is configured.
export const dynamic = "force-dynamic";

type Props = { params: Promise<{ token: string }> };

/** Private test link (PRD 14.7). Unknown tokens get a 404, so links cannot be guessed from the page. */
export default async function TestPage({ params }: Props) {
  const { token } = await params;
  if (testerForToken(token) === null) {
    notFound();
  }

  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-3 px-6 text-center">
      <h1 className="text-4xl font-semibold tracking-tight">Earscape</h1>
      <p className="max-w-sm text-lg text-muted">Une histoire à écouter au casque.</p>
    </main>
  );
}
