export default function NotFound() {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-3 px-6 text-center">
      <h1 className="text-2xl font-semibold tracking-tight">Lien introuvable</h1>
      <p className="max-w-sm text-muted">Ce lien n&apos;est pas valide. Vérifie le lien que tu as reçu.</p>
    </main>
  );
}
