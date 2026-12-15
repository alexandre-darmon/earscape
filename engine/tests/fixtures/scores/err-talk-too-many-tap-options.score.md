---
id: err-talk-too-many-tap-options
title: "Fixture"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: [need_found]
---

## scene intro

[AMBIENCE pluie | id=rain, en="rain"]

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
    requires: "need_found"
    outcome: success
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
  - { label: "Lui demander ce qui se passe", intent: ask }
  - { label: "Lui proposer de prévenir sa fille", intent: propose }
  - { label: "Lui crier dessus", intent: order }
debrief:
  success: "Tu as trouvé la bonne solution."
  partial: "Tu as compris, sans proposer de solution."
  failure: "Bastien cachait une raison."
```

## scene end-good

Bastien ouvre la vanne.

-> END

## scene end-bad

Bastien ferme la porte.

-> END
