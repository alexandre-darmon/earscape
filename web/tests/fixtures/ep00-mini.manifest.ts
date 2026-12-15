/**
 * Hand-written manifest that mirrors the structure of stories/ep00-la-crue:
 * intro -> path (choice) -> bridge or willows -> lock -> bastien (talk) -> three endings.
 *
 * `satisfies Manifest` checks it against the TypeScript types at compile time, and
 * tests/manifest.test.ts checks it against spec/manifest.schema.json, so types and schema
 * cannot drift apart unnoticed. Audio file names are placeholders: no audio is committed.
 */

import type { Manifest } from "@/lib/runtime/manifest";

const both = (name: string, plain: number, rich: number) => ({
  plain: { src: `${name}.plain.000000.m4a`, duration: plain },
  rich: { src: `${name}.rich.000000.m4a`, duration: rich },
});

const clip = (name: string, text: string, duration: number) => ({ text, audio: both(name, duration, duration) });

export const fixtureManifest = {
  schema: "earscape.manifest/1",
  story: { id: "ep00-la-crue", title: "La crue", lang: "fr", version: "0.1.0", rendered_at: "2026-12-15T10:00:00Z" },
  start: "intro",
  flags: ["clue_lantern", "clue_lullaby", "need_found"],
  variants: ["plain", "rich"],
  cast: {
    NARRATOR: { display: "Narrateur" },
    BASTIEN: { display: "Bastien" },
    JOUBERT: { display: "La mère Joubert" },
  },
  nodes: {
    intro: {
      type: "scene",
      audio: both("intro", 47.3, 52.1),
      loop: { rich: { src: "intro.loop.rich.000000.flac", duration: 20 } },
      captions: {
        plain: [{ t: 0, d: 4, who: "NARRATOR", text: "Il pleut depuis trois jours sur Vaulx." }],
        rich: [{ t: 0, d: 4.2, who: "NARRATOR", text: "Il pleut depuis trois jours sur Vaulx." }],
      },
      set: [],
      unset: [],
      next: [{ to: "path", if: null }],
    },
    path: {
      type: "choice",
      prompt: "Quel chemin prends-tu ?",
      bed: { rich: { src: "intro.loop.rich.000000.flac", duration: 20 } },
      reprompt: {
        after: 30,
        who: "NARRATOR",
        text: "Le pont, ou les saules ? L'eau ne t'attendra pas.",
        audio: both("path.reprompt", 3.1, 3.4),
      },
      options: [
        { label: "Le vieux pont de bois", to: "bridge", set: [], unset: [], if: null },
        { label: "Le chemin des saules", to: "willows", set: [], unset: [], if: null },
      ],
    },
    bridge: {
      type: "scene",
      audio: both("bridge", 30.2, 33.8),
      captions: { plain: [], rich: [] },
      set: ["clue_lantern"],
      unset: [],
      next: [{ to: "lock", if: null }],
    },
    willows: {
      type: "scene",
      audio: both("willows", 35.5, 41.0),
      captions: {
        plain: [{ t: 12.5, d: 6, who: "JOUBERT", text: "La petite Lise est passée tout à l'heure, avec sa lanterne." }],
        rich: [{ t: 18, d: 6, who: "JOUBERT", text: "La petite Lise est passée tout à l'heure, avec sa lanterne." }],
      },
      set: ["clue_lullaby"],
      unset: [],
      next: [{ to: "lock", if: null }],
    },
    lock: {
      type: "scene",
      audio: both("lock", 22.4, 25.9),
      loop: { rich: { src: "lock.loop.rich.000000.flac", duration: 20 } },
      captions: {
        plain: [{ t: 18, d: 4, who: "BASTIEN", text: "Je sais pourquoi tu viens. La réponse est non." }],
      },
      set: [],
      unset: [],
      next: [{ to: "bastien", if: null }],
    },
    bastien: {
      type: "talk",
      character: "BASTIEN",
      goal: "Convaincre Bastien d'ouvrir la vanne.",
      hidden_need: "Sa fille Lise est partie au moulin par le chemin du marais.",
      max_turns: 3,
      bed: { rich: { src: "lock.loop.rich.000000.flac", duration: 20 } },
      intents: [
        {
          id: "order",
          description: "Le joueur ordonne, exige, menace ou insiste.",
          examples: ["Ouvre cette vanne, tout de suite !", "Tu vas le regretter si tu n'ouvres pas."],
          reply: "r_order",
          requires: null,
          else: null,
          set: [],
          unset: [],
          outcome: null,
          critical: false,
        },
        {
          id: "village",
          description: "Le joueur rappelle le danger pour le village.",
          examples: ["Le village va être noyé !", "Pense aux enfants de la rue basse."],
          reply: "r_village",
          requires: null,
          else: null,
          set: [],
          unset: [],
          outcome: null,
          critical: false,
        },
        {
          id: "open_question",
          description: "Le joueur cherche à comprendre Bastien.",
          examples: ["Qu'est-ce qui te retient ?", "Pourquoi tu refuses ?"],
          reply: "r_reveal",
          requires: null,
          else: null,
          set: ["need_found"],
          unset: [],
          outcome: null,
          critical: false,
        },
        {
          id: "clue",
          description: "Le joueur parle de Lise, de la lanterne ou de la berceuse.",
          examples: ["J'ai vu une lanterne sur le chemin du marais.", "Lise était partie au moulin."],
          reply: "r_clue",
          requires: "clue_lantern || clue_lullaby",
          else: "off_topic",
          set: ["need_found"],
          unset: [],
          outcome: null,
          critical: false,
        },
        {
          id: "fit_proposal",
          description: "Le joueur propose de mettre Lise à l'abri avant d'ouvrir la vanne.",
          examples: ["On sonne la cloche du moulin pour prévenir Lise.", "Je vais chercher ta fille."],
          reply: "r_accept",
          requires: "need_found || clue_lantern || clue_lullaby",
          else: "generic_proposal",
          set: ["need_found"],
          unset: [],
          outcome: "success",
          critical: true,
        },
        {
          id: "generic_proposal",
          description: "Le joueur propose quelque chose qui ne protège pas Lise.",
          examples: ["Je prends tout sur moi.", "Je te paierai ce qu'il faut."],
          reply: "r_generic",
          requires: null,
          else: null,
          set: [],
          unset: [],
          outcome: null,
          critical: false,
        },
      ],
      replies: {
        r_order: clip("bastien.r_order", "Je ne reçois pas d'ordres. Pas ce soir.", 2.4),
        r_village: clip("bastien.r_village", "Le village… Tu crois que je n'y pense pas ?", 3.6),
        r_reveal: clip("bastien.r_reveal", "Ce qui me retient ? Lise. Ma fille.", 6.2),
        r_clue: clip("bastien.r_clue", "Alors tu sais. C'est Lise, sur le chemin du marais.", 5.1),
        r_accept: clip("bastien.r_accept", "Tu as raison. On la prévient d'abord.", 8.8),
        r_generic: clip("bastien.r_generic", "Ta responsabilité ne ramènera personne.", 2.2),
        r_off_topic: clip("bastien.r_off_topic", "Je n'ai pas le temps pour ça. L'eau monte.", 2.5),
      },
      off_topic_reply: "r_off_topic",
      thinking: clip("bastien.thinking", "Hmm…", 0.9),
      not_understood: clip("bastien.not_understood", "Quoi ? Parle plus fort, avec ce vacarme !", 2.0),
      idle: {
        text: "Alors ? Tu comptes rester sous la pluie toute la nuit ?",
        after: 25,
        audio: both("bastien.idle", 3.0, 3.1),
      },
      end_rules: [
        { if: "need_found", outcome: "partial" },
        { if: null, outcome: "failure" },
      ],
      outcomes: { success: "end-success", partial: "end-partial", failure: "end-failure" },
      tap_options: [
        { label: "Lui ordonner d'ouvrir la vanne", intent: "order", if: null },
        {
          label: "Lui rappeler que le village va être noyé",
          intent: "village",
          if: "!clue_lantern && !clue_lullaby && !need_found",
        },
        { label: "Lui demander ce qui le retient", intent: "open_question", if: "!need_found" },
        { label: "Lui parler de la lanterne sur le marais", intent: "clue", if: "clue_lantern && !need_found" },
        {
          label: "Lui dire que Lise est passée chez la mère Joubert",
          intent: "clue",
          if: "clue_lullaby && !need_found",
        },
        { label: "Lui promettre de tout prendre sur toi", intent: "generic_proposal", if: "need_found" },
        { label: "Lui proposer de prévenir Lise avant d'ouvrir", intent: "fit_proposal", if: "need_found" },
      ],
      debrief: {
        success: "Tu as compris ce qui retenait Bastien et tu lui as proposé de mettre Lise à l'abri d'abord.",
        partial: "Tu as découvert que Lise était sur le marais, sans proposer de la mettre à l'abri.",
        failure: "Bastien cachait une raison : sa fille Lise était sur le chemin du marais.",
      },
    },
    "end-success": {
      type: "scene",
      audio: both("end-success", 28.0, 34.5),
      captions: {},
      set: [],
      unset: [],
      next: [{ to: "END", if: null }],
    },
    "end-partial": {
      type: "scene",
      audio: both("end-partial", 24.0, 29.0),
      captions: {},
      set: [],
      unset: [],
      next: [{ to: "END", if: null }],
    },
    "end-failure": {
      type: "scene",
      audio: both("end-failure", 26.0, 31.5),
      captions: {},
      set: [],
      unset: [],
      next: [{ to: "END", if: null }],
    },
  },
  licenses: [
    { asset: "a3f9c2d17b0e4c55", kind: "line", source: "generated:fake", license: "CC0-1.0" },
    { asset: "0b1c2d3e4f506172", kind: "sfx", source: "library:river.flac", license: "CC0-1.0" },
  ],
} satisfies Manifest;

/** A deep copy, so a test can change the manifest without affecting other tests. */
export function freshManifest(): Manifest {
  return structuredClone(fixtureManifest) as Manifest;
}
