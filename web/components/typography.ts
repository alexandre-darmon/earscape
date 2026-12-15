/**
 * French typography for text shown on screen (UI copy and story text from the manifest).
 *
 *   fr("Tu l'entends ?")  gives  "Tu l’entends" + NBSP + "?"
 *
 * Straight apostrophes become ’, and the space before ? ! : ; and inside « » becomes a
 * non-breaking space, so a question mark never starts a line on a narrow phone. Authors and the
 * copy in this folder keep typing plain spaces and apostrophes.
 */

export const NBSP = " ";

export function fr(text: string): string {
  return text
    .replace(/'/g, "’")
    .replace(/«\s*/g, `«${NBSP}`)
    .replace(/\s*»/g, `${NBSP}»`)
    .replace(/\s+([?!:;])/g, `${NBSP}$1`);
}
