/**
 * Duration shown on the Accueil screen (PRD 8.1 step 1, 14.4): « environ N minutes » for the whole
 * test session, read from the manifest.
 *
 *   sessionMinutes(manifest)   both versions on their longest path, plus the time for the
 *                              headphone check, the consent and the questions, rounded up
 *
 * The longest path is an upper bound: it ignores flags, takes the longest branch at each choice
 * and talk outcome, and counts every turn of a talk with its longest reply. Better to announce a
 * little more time than the listener needs than less.
 */

import { END, type Manifest, type StoryNode, type Variant } from "@/lib/runtime/manifest";

/** Headphone check, consent, two rounds of Q1 and Q2, the final questions and the email. */
export const SCREENS_SECONDS = 90;

function nodeOf(manifest: Manifest, id: string): StoryNode | undefined {
  return Object.hasOwn(manifest.nodes, id) ? manifest.nodes[id] : undefined;
}

/** Seconds of audio on the longest path from `start` to END for one variant. */
export function longestPathSeconds(manifest: Manifest, variant: Variant): number {
  const memo = new Map<string, number>();
  const visiting = new Set<string>();

  const longest = (id: string): number => {
    if (id === END) return 0;
    const known = memo.get(id);
    if (known !== undefined) return known;
    const node = nodeOf(manifest, id);
    // A loop back to a node on the current path (allowed through a choice) adds nothing more.
    if (node === undefined || visiting.has(id)) return 0;
    visiting.add(id);
    let seconds: number;
    if (node.type === "scene") {
      seconds = (node.audio[variant]?.duration ?? 0) + Math.max(0, ...node.next.map((transition) => longest(transition.to)));
    } else if (node.type === "choice") {
      seconds = Math.max(0, ...node.options.map((option) => longest(option.to)));
    } else {
      const reply = Math.max(0, ...Object.values(node.replies).map((clip) => clip.audio[variant]?.duration ?? 0));
      const after = Object.values(node.outcomes).map((target) => (target === undefined ? 0 : longest(target)));
      seconds = node.max_turns * reply + Math.max(0, ...after);
    }
    visiting.delete(id);
    memo.set(id, seconds);
    return seconds;
  };

  return longest(manifest.start);
}

/** Whole minutes for the session: plain and rich versions plus SCREENS_SECONDS, rounded up. */
export function sessionMinutes(manifest: Manifest): number {
  const seconds = longestPathSeconds(manifest, "plain") + longestPathSeconds(manifest, "rich") + SCREENS_SECONDS;
  return Math.max(1, Math.ceil(seconds / 60));
}
