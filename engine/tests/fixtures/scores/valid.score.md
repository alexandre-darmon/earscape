---
id: valid
title: "Fixture"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: [clue, need_found]
proper_nouns: [Bastien]
defaults:
  line_gap: 0.35s
  room: outdoor-rain
variants:
  plain:
    voice: NARRATOR
---

Text before the first node is an author note.

## scene intro

<!-- An HTML comment
on two lines -->
// A note line.
### A note heading

[AMBIENCE pluie battante, vent | id=rain, vol=-20dB, fade=4s, en="heavy rain, wind"]
[MUSIC violoncelle grave | id=tension, vol=-28dB, en="low cello drone"]

Il pleut depuis trois jours.
La rivière gronde.

[SFX tonnerre lointain | pos=right-far, at=+0.4s, en="distant thunder, rolling"]
[PAUSE 500ms]

BASTIEN (dur | pos=front-mid, vol=-2dB): Je sais pourquoi tu viens.

Quel chemin prends-tu ?

-> path

## choice path

```yaml
prompt: "Quel chemin prends-tu ?"
reprompt: { who: NARRATOR, text: "Le pont, ou les saules ?" }
reprompt_after: 30s
options:
  - { label: "Le vieux pont", to: bridge, set: [clue] }
  - { label: "Les saules", to: willows }
```

## scene bridge

[AMBIENCE pluie en plein air | id=rain]
[SFX rivière en crue | id=river, pos=below-near, loop, en="flooded river"]
[SFX tronc qui passe sous le pont | from=left-mid, to=right-mid, dur=4s, wait]
[MOVE river | to=left-far, dur=2s]

Le pont tremble.

[STOP river | fade=1s]

-> lock

## scene willows

[AMBIENCE pluie sous les saules | id=rain]
[SING NARRATOR fredonne | id=hum, pos=right-near, occluded, dur=6s]

Sous les saules, une berceuse.

[STOP hum]

-> lock

## scene lock

[AMBIENCE pluie et vent | id=rain]

BASTIEN: La réponse est non.

-> bastien

## talk bastien

```yaml
character: BASTIEN
goal: "Convaincre Bastien d'ouvrir la vanne."
hidden_need: "Sa fille est sur le marais."
max_turns: 2
thinking: { text: "Hmm.", style: "hésite" }
not_understood: { text: "Quoi ?" }
intents:
  - id: order
    description: "Ordonner."
    examples: ["Ouvre !", "Tout de suite !"]
    reply: r_order
  - id: ask
    description: "Demander ce qui se passe."
    examples: ["Pourquoi ?", "Qu'est-ce qui se passe ?"]
    reply: r_ask
    set: [need_found]
  - id: propose
    description: "Proposer de prévenir sa fille."
    examples: ["On la prévient.", "Je vais la chercher."]
    reply: r_yes
    requires: "need_found || clue"
    else: order
    outcome: success
    critical: true
replies:
  r_order: { text: "Non." }
  r_ask: { text: "Ma fille est sur le marais." }
  r_yes: { text: "D'accord." }
  r_off: { text: "Pas le temps." }
off_topic_reply: r_off
end_rules:
  - { if: need_found, outcome: partial }
  - { outcome: failure }
outcomes:
  success: end-good
  partial: end-good
  failure: end-bad
tap_options:
  - { label: "Lui ordonner d'ouvrir", intent: order }
  - { label: "Lui demander ce qui se passe", intent: ask, if: "!need_found" }
  - { label: "Lui proposer de prévenir sa fille", intent: propose, if: "need_found" }
debrief:
  success: "Tu as trouvé la bonne solution."
  partial: "Tu as compris, sans proposer de solution."
  failure: "Bastien cachait une raison."
```

## scene end-good

[AMBIENCE pluie | id=rain]

Bastien ouvre la vanne.

-> END

## scene end-bad

[AMBIENCE pluie | id=rain]

Bastien ferme la porte.

-> END
