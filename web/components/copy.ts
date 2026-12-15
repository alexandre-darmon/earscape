/**
 * French copy of the player screens (PRD 14.4), in one place so it can be read and changed
 * without touching the components. Write plain spaces and straight apostrophes: the screens pass
 * every text through fr() (typography.ts), which adds the non-breaking spaces and ’.
 *
 * Copy that belongs to the session flow lives next to it: the headphone help text
 * (lib/player/headphones.ts) and the survey questions (lib/player/survey.ts).
 */

import type { Outcome } from "@/lib/runtime/manifest";

const plural = (count: number, one: string, many: string): string => `${count} ${count > 1 ? many : one}`;

export const COPY = {
  welcome: {
    title: "Earscape",
    what: "Une histoire à écouter au casque",
    duration: (minutes: number) => `, environ ${plural(minutes, "minute", "minutes")}.`,
    twice: "Tu l'écoutes deux fois, en deux versions, puis tu réponds à quelques questions.",
    headphones: "Mets ton casque",
    headphonesHint: "Installe-toi au calme et garde l'écran allumé pendant l'écoute.",
    start: "Commencer",
    loading: "Chargement…",
    starting: "Un instant…",
    session_failed: "Impossible de démarrer. Vérifie ta connexion, puis appuie de nouveau sur « Commencer ».",
    audio_unavailable: "Ce navigateur ne peut pas lire le son. Essaie avec Safari ou Chrome, dans une version récente.",
  },
  unavailable: {
    title: "Histoire indisponible",
    text: "L'histoire n'a pas pu être chargée. Vérifie ta connexion, puis réessaie.",
    retry: "Réessayer",
    retrying: "Chargement…",
  },
  headphones: {
    title: "Test du casque",
    intro: "Un son va jouer dans une seule oreille. Indique de quel côté tu l'entends.",
    sound: (n: number) => `Son ${n} sur 2`,
    listening: "Écoute…",
    question: "De quel côté était le son ?",
    left: "À gauche",
    right: "À droite",
    replay: "Réécouter",
    retryTitle: "Ce n'est pas tout à fait ça",
    retry: "Réessayer",
    failedTitle: "Le test n'a pas marché",
    failedText: "Tu peux continuer quand même, mais l'histoire est faite pour être écoutée avec les deux oreilles.",
    continue: "Continuer",
  },
  consent: {
    title: "Avant de commencer",
    items: [
      "Ce test est réservé aux personnes de 18 ans ou plus.",
      "Nous enregistrons tes choix dans l'histoire, tes réponses aux questions, le type d'appareil (iPhone, Android ou ordinateur) et tes pauses. Ton adresse e-mail seulement si tu la donnes à la fin. Jamais ton nom ni ton adresse IP.",
      "Ces données sont conservées 90 jours après le test, puis supprimées. Tu peux demander leur suppression à tout moment à la personne qui t'a envoyé le lien.",
    ],
    speech:
      "Dans la scène de parole, ce que tu dis est envoyé à Mistral AI pour être transcrit et compris. Le son de ta voix n'est jamais conservé.",
    transcripts: "J'accepte que ce que je dis aux personnages soit conservé pour améliorer le jeu",
    transcriptsHint: "Facultatif. Sans cette case, rien de ce que tu dis n'est conservé.",
    accept: "J'accepte",
    acceptHint: "En appuyant sur « J'accepte », tu confirmes avoir 18 ans ou plus.",
  },
  version: {
    label: (n: number) => `Version ${n}`,
    pause: "Pause",
    pauseLabel: "Mettre en pause",
    resume: "Reprendre",
    captions: "Sous-titres",
    pausedTitle: "En pause",
    pausedText: "L'histoire attend que tu reviennes.",
    interruptedTitle: "Lecture interrompue",
    interruptedText: "Le son s'est arrêté, peut-être à cause d'un appel ou d'une autre application.",
  },
  choice: {
    title: "Choix",
  },
  talk: {
    title: "Scène de parole",
    goal: "Ton objectif",
    speaking: (name: string) => `${name} parle…`,
    thinking: (name: string) => `${name} réfléchit…`,
    yourTurn: "À toi : choisis ce que tu lui dis.",
    yourTurnVoice: "À toi : parle-lui.",
    yourTurnText: "À toi : écris-lui.",
    opening: "Ouverture du micro…",
    listening: "Parle, puis appuie de nouveau.",
    speak: "Appuie pour parler",
    stop: "Appuie pour arrêter",
    maxDuration: (seconds: number) => `${seconds} secondes au plus`,
    // French: 0 and 1 take the singular.
    elapsed: (seconds: number, max: number) => `${seconds} ${seconds < 2 ? "seconde" : "secondes"} sur ${max}`,
    write: "Écrire plutôt",
    cantSpeak: "Je ne peux pas parler",
    choose: "Choisir une réponse",
    speakInstead: "Parler plutôt",
    textLabel: (name: string) => `Ce que tu dis à ${name}`,
    textHint: "Entrée pour envoyer.",
    send: "Envoyer",
    fallback: "Ça n'a pas marché cette fois. Choisis ce que tu lui dis.",
    micBlocked: "Le micro n'est pas disponible. Tu peux écrire ou choisir ce que tu lui dis.",
  },
  ending: {
    label: (n: number) => `Fin de la version ${n}`,
    outcome: { success: "Réussite", partial: "Réussite partielle", failure: "Échec" } satisfies Record<Outcome, string>,
    noOutcome: "Fin",
    continue: "Continuer",
  },
  questions: {
    final: "Pour finir",
    counter: (n: number, total: number) => `Question ${n} sur ${total}`,
    low: { q1: "Pas du tout", q2: "Pas du tout", q4: "Un peu", q8: "Pas du tout" },
    high: { q1: "Beaucoup", q2: "Beaucoup", q4: "Beaucoup", q8: "Tout à fait" },
    textLabel: "Ta réponse (facultatif)",
    continue: "Continuer",
    skip: "Passer",
  },
  thanks: {
    title: "Une dernière chose",
    emailLabel: "Ton adresse e-mail",
    emailHint: "Facultatif. Elle sert seulement à te prévenir de la sortie de l'épisode 1.",
    send: "Envoyer",
    sending: "Envoi…",
    skip: "Non merci",
    invalid: "Cette adresse ne semble pas valide.",
    error: "L'envoi n'a pas marché. Réessaie dans un instant.",
    doneTitle: "Merci !",
    doneText: "Tes réponses sont enregistrées. Tu peux fermer cette page.",
    doneEmail: "Tu seras prévenu·e à la sortie de l'épisode 1.",
  },
  error: {
    title: "Un problème est survenu",
    text: "L'histoire s'est arrêtée à cause d'une erreur. Recharge la page pour recommencer depuis le début.",
    reload: "Recharger la page",
  },
} as const;
