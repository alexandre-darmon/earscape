---
id: ep00-la-crue
title: "La crue"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: [clue_lantern, clue_lullaby, need_found]
proper_nouns: [Vaulx, Lorne, Bastien, Lise, Joubert]
defaults:
  line_gap: 0.35s
  room: outdoor-rain
variants:
  plain:
    voice: NARRATOR
---

<!--
Épisode 0, brouillon de référence. Environ 3 minutes par parcours.
La structure et les indications sonores servent de fixture au moteur (PRD, section 11).
Le texte est à réécrire par Alex (PRD, tâche O1).
-->

## scene intro

[AMBIENCE pluie battante sur des toits d'ardoise, vent dans les arbres, la nuit | id=rain, vol=-20dB, fade=4s, en="heavy rain on slate roofs, wind in the trees, night"]
[MUSIC nappe grave de violoncelle, tension lente | id=tension, vol=-28dB, fade=6s, en="slow low cello drone, suspense, sparse"]

Il pleut depuis trois jours sur Vaulx. Ce soir, la Lorne ne chante plus. Elle gronde.

[SFX grondement d'une rivière en crue | id=river, pos=left-far, loop, vol=-16dB, fade=3s, en="roaring flooded river, powerful rushing water"]

Tu l'as compris avant tout le monde : l'eau a dépassé la troisième marche du lavoir. Si personne n'ouvre la vanne de l'écluse, la rivière entrera dans le village avant l'aube.

[SFX tonnerre lointain qui roule | pos=right-far, at=+0.4s, en="distant rolling thunder"]

L'écluse, c'est Bastien qui la garde. Un homme solide, qui parle peu. Tu prends ta lampe, et tu sors.

[SFX porte en bois qui se referme, puis des pas dans la boue | pos=front-near, dur=4s, wait, en="wooden door closing, then footsteps in thick mud"]

Au bout de la rue, le chemin se sépare. À gauche, le vieux pont de bois : le plus court, mais il tremble déjà sous l'eau. À droite, le chemin des saules : plus long, à l'abri des arbres.

Quel chemin prends-tu ?

-> path

## choice path

```yaml
prompt: "Quel chemin prends-tu ?"
reprompt: { who: NARRATOR, text: "Le pont, ou les saules ? L'eau ne t'attendra pas." }
reprompt_after: 30s
options:
  - { label: "Le vieux pont de bois", to: bridge }
  - { label: "Le chemin des saules", to: willows }
```

## scene bridge

[AMBIENCE pluie battante en plein air, vent | id=rain, vol=-20dB, fade=2s, en="heavy rain in open air, wind, night"]
[MUSIC nappe grave de violoncelle, tension lente | id=tension, vol=-28dB, fade=2s, en="slow low cello drone, suspense, sparse"]
[SFX grondement d'une rivière en crue | id=river, pos=below-near, loop, vol=-14dB, fade=2s, en="roaring flooded river, powerful rushing water"]
[SFX pas lents sur des planches de bois mouillées | pos=below-near, dur=5s, en="slow footsteps on wet wooden planks, close"]

Les planches gémissent sous tes pieds. L'eau passe à quelques centimètres, noire et rapide.

[SFX un tronc d'arbre emporté par le courant cogne contre les piliers du pont | from=left-mid, to=right-mid, dur=4s, wait, en="large log carried by a flood hitting wooden bridge pillars, passing by"]

Un tronc entier vient de passer sous le pont. Tout a tremblé.

Au milieu du pont, tu t'arrêtes. Là-bas, sur le chemin du marais, une petite lumière avance. Une lanterne. Qui peut bien marcher là-bas, par une nuit pareille ?

[SFX chien qui aboie au loin | pos=back-right-far, en="dog barking far away at night"]

Tu ne t'attardes pas. L'écluse est juste devant toi.

@set clue_lantern
-> lock

## scene willows

[AMBIENCE pluie filtrée par les feuillages, grosses gouttes sur les feuilles | id=rain, vol=-20dB, fade=2s, en="rain under willow trees, heavy drops on leaves, night"]
[MUSIC nappe grave de violoncelle, tension lente | id=tension, vol=-28dB, fade=2s, en="slow low cello drone, suspense, sparse"]
[SFX grondement d'une rivière en crue | id=river, pos=left-far, loop, vol=-22dB, fade=2s, en="roaring flooded river, powerful rushing water"]

Sous les saules, la pluie se fait plus douce. Tu passes devant la maison de la mère Joubert. Une seule fenêtre est encore allumée.

[SING JOUBERT fredonne une berceuse lente, sans paroles | id=lullaby, pos=right-near, occluded, dur=10s, en="old woman humming a slow lullaby, no words"]

Derrière la vitre, elle fredonne. Tu reconnais cette berceuse : c'est celle que Bastien chantait à sa fille, Lise, quand elle était petite.

[STOP lullaby | fade=1.5s]

JOUBERT (inquiète, derrière la vitre): La petite Lise est passée tout à l'heure, avec sa lanterne. Elle allait au moulin, par le marais. Par un temps pareil…

Tu lui fais un signe de la main, et tu presses le pas.

@set clue_lullaby
-> lock

## scene lock

[AMBIENCE pluie battante et vent fort, en plein air | id=rain, vol=-18dB, fade=2s, en="heavy rain and strong wind, open air, night"]
[MUSIC nappe grave de violoncelle, tension lente | id=tension, vol=-30dB, fade=2s, en="slow low cello drone, suspense, sparse"]
[SFX eau qui se fracasse contre une grande vanne de fer | id=gate, pos=left-near, loop, vol=-14dB, fade=2s, en="flood water crashing against a large iron sluice gate"]

L'écluse. L'eau frappe la grande vanne de fer comme un poing contre une porte.

Bastien est là, sous l'auvent de la maison éclusière, une main posée sur la manivelle. Il ne la tourne pas.

BASTIEN (dur, épuisé): Je sais pourquoi tu viens. La réponse est non. La vanne reste fermée.

-> bastien

## talk bastien

```yaml
character: BASTIEN
goal: "Convaincre Bastien d'ouvrir la vanne."
hidden_need: "Sa fille Lise est partie au moulin par le chemin du marais. Si Bastien ouvre la vanne, le marais sera noyé et Lise ne pourra pas rentrer. Il accepte dès qu'on lui propose de mettre Lise à l'abri avant d'ouvrir."
max_turns: 3
thinking: { text: "Hmm…", style: "souffle, hésite" }
not_understood: { text: "Quoi ? Parle plus fort, avec ce vacarme !", style: "crie pour couvrir la pluie" }
idle: { text: "Alors ? Tu comptes rester sous la pluie toute la nuit ?", style: "bourru", after: 25s }
intents:
  - id: order
    description: "Le joueur ordonne, exige, menace ou insiste, sans chercher à comprendre Bastien."
    examples: ["Ouvre cette vanne, tout de suite !", "Tu vas le regretter si tu n'ouvres pas.", "Arrête de discuter et tourne cette manivelle."]
    reply: r_order
  - id: village
    description: "Le joueur rappelle le danger pour le village ou pour les voisins, sans parler de ce qui retient Bastien."
    examples: ["Le village va être noyé !", "Pense aux enfants de la rue basse."]
    reply: r_village
  - id: open_question
    description: "Le joueur cherche à comprendre Bastien : pourquoi il refuse, ce qui le retient, ce qui l'inquiète, ce qui se passe pour lui."
    examples: ["Qu'est-ce qui te retient ?", "Tu as l'air inquiet. Qu'est-ce qui se passe ?", "Pourquoi tu refuses ?"]
    reply: r_reveal
    set: [need_found]
  - id: clue
    description: "Le joueur parle de Lise, de la lanterne aperçue sur le chemin du marais, ou de la berceuse de la mère Joubert."
    examples: ["J'ai vu une lanterne sur le chemin du marais.", "La mère Joubert m'a dit que Lise était partie au moulin."]
    requires: "clue_lantern || clue_lullaby"
    else: off_topic
    reply: r_clue
    set: [need_found]
  - id: fit_proposal
    description: "Le joueur propose un moyen concret de mettre Lise, ou la personne sur le marais, à l'abri avant d'ouvrir la vanne : la prévenir, aller la chercher, sonner la cloche du moulin."
    examples: ["On sonne la cloche du moulin pour prévenir Lise, et après tu ouvres.", "Je vais chercher ta fille. Ouvre quand tu me vois revenir.", "Préviens d'abord la personne qui est sur le marais."]
    requires: "need_found || clue_lantern || clue_lullaby"
    else: generic_proposal
    reply: r_accept
    set: [need_found]
    outcome: success
    critical: true
  - id: generic_proposal
    description: "Le joueur propose quelque chose qui ne protège pas Lise : de l'argent, prendre la responsabilité, une promesse vague."
    examples: ["Je prends tout sur moi.", "Je te paierai ce qu'il faut.", "Fais-moi confiance, tout ira bien."]
    reply: r_generic
replies:
  r_order: { text: "Je ne reçois pas d'ordres. Pas ce soir.", style: "sec" }
  r_village: { text: "Le village… Tu crois que je n'y pense pas ? J'y pense depuis trois heures.", style: "las, la voix qui se serre" }
  r_reveal: { text: "Ce qui me retient ? Lise. Ma fille. Elle est partie au moulin par le marais. Si j'ouvre, le chemin disparaît sous l'eau.", style: "la voix qui se brise" }
  r_clue: { text: "Alors tu sais. C'est Lise, sur le chemin du marais. Si j'ouvre, elle ne pourra jamais rentrer.", style: "bouleversé" }
  r_accept: { text: "Tu as raison. On la prévient d'abord. La cloche de l'écluse : Lise connaît ce signal, elle montera au grenier du moulin, au sec. Ensuite, aide-moi à tourner cette manivelle.", style: "soulagé, décidé" }
  r_generic: { text: "Ta responsabilité ne ramènera personne.", style: "amer" }
  r_off_topic: { text: "Je n'ai pas le temps pour ça. L'eau monte.", style: "agacé" }
off_topic_reply: r_off_topic
end_rules:
  - { if: "need_found", outcome: partial }
  - { outcome: failure }
outcomes:
  success: end-success
  partial: end-partial
  failure: end-failure
tap_options:
  - { label: "Lui ordonner d'ouvrir la vanne", intent: order }
  - { label: "Lui rappeler que le village va être noyé", intent: village, if: "!clue_lantern && !clue_lullaby && !need_found" }
  - { label: "Lui demander ce qui le retient", intent: open_question, if: "!need_found" }
  - { label: "Lui parler de la lanterne sur le marais", intent: clue, if: "clue_lantern && !need_found" }
  - { label: "Lui dire que Lise est passée chez la mère Joubert", intent: clue, if: "clue_lullaby && !need_found" }
  - { label: "Lui promettre de tout prendre sur toi", intent: generic_proposal, if: "need_found" }
  - { label: "Lui proposer de prévenir Lise avant d'ouvrir", intent: fit_proposal, if: "need_found" }
debrief:
  success: "Tu as compris ce qui retenait Bastien et tu lui as proposé de mettre Lise à l'abri d'abord. Une question au bon moment vaut mieux qu'un ordre."
  partial: "Tu as découvert que Lise était sur le marais, sans proposer de la mettre à l'abri. Bastien avait besoin d'une solution, pas d'un argument."
  failure: "Bastien cachait une raison : sa fille Lise était sur le chemin du marais. Une seule question ouverte l'aurait révélée."
```

## scene end-success

[AMBIENCE pluie battante et vent fort, en plein air | id=rain, vol=-20dB, fade=2s, en="heavy rain and strong wind, open air, night"]
[SFX eau qui se fracasse contre une grande vanne de fer | id=gate, pos=left-near, loop, vol=-14dB, fade=1s, en="flood water crashing against a large iron sluice gate"]

Bastien tire trois fois sur la corde de la cloche de l'écluse.

[SFX cloche de bronze, trois coups, tout près | pos=above-near, wait, en="bronze bell ringing three times, close"]
[SFX petite cloche de moulin qui répond, trois coups, très loin | pos=right-far, at=+0.8s, wait, en="small mill bell answering three times, very far away"]

Au loin, la cloche du moulin répond. Lise a entendu. Alors seulement, Bastien tourne la manivelle.

[STOP gate | fade=4s]
[SFX grande manivelle de fer, chaînes, puis la vanne qui s'ouvre et l'eau qui s'engouffre | pos=left-near, dur=7s, wait, en="large iron crank turning, chains, sluice gate opening, water rushing away"]

L'eau s'engouffre vers le marais, loin des maisons. Ce soir, Vaulx dormira au sec.

-> END

## scene end-partial

[AMBIENCE pluie battante et vent fort, en plein air | id=rain, vol=-20dB, fade=2s, en="heavy rain and strong wind, open air, night"]
[SFX eau qui se fracasse contre une grande vanne de fer | id=gate, pos=left-near, loop, vol=-14dB, fade=1s, en="flood water crashing against a large iron sluice gate"]

Bastien hésite encore. Longtemps. Trop longtemps. Puis il pose ses deux mains sur la manivelle, en murmurant le nom de sa fille.

[STOP gate | fade=4s]
[SFX grande manivelle de fer, chaînes, puis la vanne qui s'ouvre et l'eau qui s'engouffre | pos=left-near, dur=7s, wait, en="large iron crank turning, chains, sluice gate opening, water rushing away"]

La vanne s'ouvre enfin. Mais l'eau a déjà gagné la rue basse. Demain, il faudra vider les caves. Le village tiendra.

-> END

## scene end-failure

[AMBIENCE pluie battante et vent fort, en plein air | id=rain, vol=-20dB, fade=2s, en="heavy rain and strong wind, open air, night"]
[SFX eau qui se fracasse contre une grande vanne de fer | id=gate, pos=left-near, loop, vol=-14dB, fade=1s, en="flood water crashing against a large iron sluice gate"]

BASTIEN (sans te regarder): Rentre chez toi.

[SFX porte de bois qui claque | pos=front-mid, en="wooden door slamming shut"]

Tu cours jusqu'à l'église et tu sonnes le tocsin, de toutes tes forces.

[STOP gate | fade=3s]
[SFX tocsin, cloche d'église qui sonne à toute volée | pos=back-far, dur=8s, wait, en="church bell ringing an alarm, fast and loud"]

Les fenêtres s'allument une à une. Le village sera évacué à temps. Mais avant l'aube, les maisons du bas seront sous l'eau. Et tu ne sauras jamais ce qui retenait Bastien.

-> END
