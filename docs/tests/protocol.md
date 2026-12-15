# Test protocol

How to run Test 1 and Test 2 with listeners, and how to read the results (PRD 2.2, 6, 14.5, 16.3 and 17.4). The technical setup comes first: [docs/setup.md](../setup.md), sections 1 to 9.

Messages to testers are in French. Words in « » are the exact words of the player's screens.

## What each test measures

| Test | Measures | Talk scenes | When |
| --- | --- | --- | --- |
| Test 1 | H1 (the rich version is clearly preferred) and H2 (listeners want the next episode); completion; H5 from the owner log | Tap only | As soon as M4 is done (PRD D11) |
| Test 2 | H3 (listeners talk instead of tapping) and H4 (the intent mapping feels fair); H1 and H2 again | Voice, text or tap | After M5 |

Both tests use the same blind A/B flow: each tester hears the whole story twice, once in each version, labeled only « Version 1 » and « Version 2 ». The order alternates between testers. Never tell a tester what differs between the two versions, or which one is new.

## Who to recruit

- 10 people aged 18 to 40 who speak French and own earphones or headphones. Adults only: the consent screen asks testers to confirm they are 18 or older (PRD 17.4).
- At least 4 who listen to podcasts every week.
- At least 3 on Android; the others on iPhone.
- Prefer people who do not know the project in detail: someone who knows that one version has sound design can guess which one it is.
- Test 2 recruits new people when possible, so they do not already know the story (PRD 21, Q8).

Keep the recruiting list outside the repository, in a private note: name, tester label (`T01` to `T10` for Test 1, `T11` to `T20` for Test 2), phone (iPhone or Android), weekly podcast listener (yes or no). Only the label goes into `TEST_TOKENS` and into the database.

## Recruiting message (Test 1)

Send it privately, for example on WhatsApp:

> Salut ! Je teste un petit projet perso : une histoire audio interactive, à écouter au casque sur ton téléphone. Ça prend une dizaine de minutes : tu écoutes deux fois la même courte histoire, en deux versions, tu fais quelques choix en touchant l'écran, puis tu réponds à quelques questions. Il faut avoir 18 ans ou plus et un casque ou des écouteurs. Ça te dit ? Si oui, je t'envoie ton lien personnel. Je proposerai peut-être à certains un appel de 10 minutes après, sans obligation.

## Instructions for testers (Test 1)

Send them with the link, in the same message:

> Voici ton lien personnel : <lien>
>
> Quelques conseils avant de commencer :
> - Mets un casque ou des écouteurs, filaires ou Bluetooth. L'histoire est faite pour les deux oreilles.
> - Prévois une dizaine de minutes d'un seul coup, au calme ou dans les transports.
> - Ouvre le lien sur ton téléphone, dans Safari ou Chrome, et garde l'écran allumé pendant l'écoute.
> - Monte le son avant d'appuyer sur « Commencer ». Un petit test vérifie que tu entends bien à gauche et à droite.
> - Tu écoutes l'histoire deux fois, « Version 1 » puis « Version 2 ». Tu peux faire d'autres choix la deuxième fois.
> - Si un appel ou une autre application coupe le son, appuie sur « Reprendre ».
> - Ce lien est à toi : merci de ne pas le partager, et de ne pas parler du test avec d'autres personnes qui le font avant la fin de la semaine.
>
> Tes réponses sont enregistrées sous un numéro de testeur, jamais sous ton nom. Merci !

After spike S1, adjust the line about the screen if the phones showed something else to tell listeners.

## The links

- `immerscore publish` prints one link per tester, `https://<project>.vercel.app/test/<token>`, sorted by label (setup, sections 7 and 8). Send each link to one person, in a private message, never in a group.
- A link opens the test as many times as the tester wants. A reload starts again from the beginning with the same version order; the report then lists that tester with more than one session. Ask testers to listen in one go.
- Links whose label starts with `EVAL` are the owner's dry runs. They stay out of the report and out of the A/B balance.
- To close a link (a tester who shared it, for example), remove its token from `TEST_TOKENS` and redeploy: it then answers « Lien introuvable ».

## During the test

- Send every link on the same day. Plan a window of about 5 days.
- Do not publish a new version of the story during the window.
- See who has listened, by label: `npm run report -- --test 1 --since <first day>` in `web/` (the Sessions table), or `psql "$DATABASE_URL" -c "select tester, count(*) from sessions group by tester"`.
- After 2 or 3 days, one reminder to those who have not listened:

  > Petit rappel pour l'histoire audio : ton lien marche toujours, et ça prend une dizaine de minutes au casque. Pas de souci si tu n'as pas le temps.

- Answer practical questions only (a link that does not open, no sound). Do not explain the versions until every tester has listened.
- A request to delete data: delete that tester's sessions by label (setup, section 10). The consent screen tells testers to ask the person who sent the link.

## Follow-up calls

Three calls of 10 minutes, each within 2 days of the tester's listening (owner task O5). Choose three testers who finished both versions, with different answers if possible: for example one who preferred the rich version, one who preferred the plain version or had no preference, and one on Android.

- Do not record the call. Take notes with the tester's label only, and keep them outside the repository. A short summary without names can go into `docs/tests/decision.md`.
- Say at the start: « L'appel n'est pas enregistré. Je prends juste quelques notes, sans ton nom. »
- Do not explain the difference between the two versions until every tester has listened.

**1. Ce dont tu te souviens**

- « Raconte-moi l'histoire en quelques phrases, comme à quelqu'un qui ne l'a pas écoutée. »
- « Qu'est-ce qui t'a le plus marqué : un moment, une voix, un son ? »
- « Tu te souviens de tes choix ? Pourquoi tu les as faits ? »
- « Dans la scène avec Bastien, qu'est-ce que tu lui as dit, et comment il a réagi ? »

**2. Quand tu l'écouterais**

- « Si un nouvel épisode de 15 minutes sortait, à quel moment de ta journée tu l'écouterais ? »
- « Où, et avec quoi : casque, écouteurs, haut-parleur ? »
- « Qu'est-ce qui pourrait t'empêcher de l'écouter jusqu'au bout ? »

**3. Ce pour quoi tu paierais**

- « Tu paies déjà pour des podcasts, des livres audio ou de la musique ? Lesquels ? »
- « Pour ce genre d'histoire, qu'est-ce qui vaudrait la peine de payer, et qu'est-ce qui devrait rester gratuit ? »
- « Quel prix te paraîtrait normal, et pour quoi exactement ? »

End with: « Tu as une question pour moi ? »

## Reading the report

After the last tester, in `web/`: `npm run report -- --test 1 --since <first day of the test>`. It writes `docs/tests/test-1-results.md` (setup, section 10). Read the free-text answers and remove anything personal before committing the page.

### Definitions the report uses

- A session is **complete** when it answered Q3 « Laquelle préfères-tu ? ».
- « Version 1 » and « Version 2 » are mapped to plain and rich with each session's A/B order.
- A **clear preference** is Q3 on the rich version with Q4 « À quel point ? » at 3 or more (PRD 14.5).
- Sessions of `EVAL` testers are left out. Every other complete session counts, even a second one from the same tester; the report names those testers (PRD 21, Q40).
- With fewer than 10 complete sessions, the page says the sample is too small and still computes everything, as a direction at most.

### Hypotheses and thresholds

The first section, Verdicts, judges each hypothesis of PRD 2.2 against its threshold, and lists any kill criterion of PRD 6 that is met.

| ID | Hypothesis | Pass (PRD 2.2) | Kill criterion (PRD 6) | Where to read it |
| --- | --- | --- | --- | --- |
| H1 | A rich sound mix makes listeners clearly prefer the story over a plain narrated version | At least 7 of 10 complete sessions clearly prefer the rich version | Fewer than 6 of 10: stop work on the sound pipeline | Verdicts; Preference (Q3 and Q4) |
| H2 | Listeners want the next episode | At least 5 of 10 leave an email | | Verdicts; Email opt-ins (Q7), a count only |
| H3 | Given the choice, listeners talk to characters instead of tapping | At least 40% of talk turns are spoken (Test 2) | Fewer than 20%: voice becomes optional, talk scenes stay tap-first | Verdicts; Talk scenes |
| H4 | The intent mapping feels fair | Mean of Q8 at least 4 of 5, and the golden set at 90% or more with 0 critical errors (Test 2) | | Verdicts (Q8 only); the golden set is in `docs/tests/talk-eval-<date>.md` |
| H5 | One person can produce an episode fast | A new 3-minute scene goes from partition to test link in 1 day (8 hours) of owner time or less | More than 2 days (16 hours): simplify the pipeline before episode 1 | Verdicts; Production (H5), from `docs/tests/owner-log.md` |

Other targets of PRD 6: at least 8 of 10 started sessions reach Q3 (Sessions section); in Test 2, talk latency from the end of speech to the reply at most 2.5 s at p50 and 4 s at p95 (Talk latency).

### What to look at beyond the verdicts

- **Order effect.** Ratings per version (Q1 and Q2) are shown per variant and per order. If testers prefer whichever version they heard second, or first, whatever its variant, the preference is linked to the order rather than to the sound (PRD 19).
- **Headphone check.** A session marked `fail` listened anyway, maybe with swapped earphones or mono audio. Look at its preference with that in mind.
- **Listening context (Q6).** Where and with what testers listened. A rich version heard on a speaker is not the test the PRD describes.
- **Drop-off per node** and **Player errors.** Where sessions stopped, and whether audio files failed to load.
- **Choices.** How the listeners split at each choice, and how long they took.
- **Free-text answers (Q5).** Whether testers talk about the sound or about the story. If the story is mentioned less than the sound, writing may be the real bottleneck (PRD 19).
- **Follow-up calls.** Add what the three testers remembered and when they would listen.

After both tests, write `docs/tests/decision.md` (M6): a verdict per hypothesis and one next step, episode 1, pivot or stop. Ten listeners give a direction, not a proof.

## Test 2 differences

- **Testers.** New people when possible, with the same criteria and labels `T11` to `T20`. New tokens (setup, section 11).
- **Settings.** `TEST_PHASE=2`, the Mistral key and the two model ids in Vercel; spike S4 done; the golden set passed against the deployment (setup, section 11).
- **What testers see.** The same A/B flow, plus:
  - On the consent screen, a sentence saying that what they say in the talk scene is sent to Mistral AI to be transcribed and understood, and that the sound of their voice is never kept; and the unticked box « J'accepte que ce que je dis aux personnages soit conservé pour améliorer le jeu ».
  - In the talk scene, « Appuie pour parler » (tap again to stop, 20 seconds at most), « Écrire plutôt » and « Je ne peux pas parler ». The phone asks for access to the microphone the first time.
  - At the end, Q8 « La réaction de Bastien t'a paru juste ? », after Q6.
- **Keep the messages neutral about voice.** H3 measures whether listeners choose to speak. Say that they can answer the character as they like; do not ask them to speak or to find a place where they can.
- **Recruiting message (Test 2):**

  > Salut ! Je teste un petit projet perso : une histoire audio interactive, à écouter au casque sur ton téléphone. Ça prend une dizaine de minutes : tu écoutes deux fois la même courte histoire, en deux versions, et à un moment tu réponds à un personnage, comme tu veux : à voix haute, par écrit ou en choisissant une réponse. Ensuite, quelques questions. Il faut avoir 18 ans ou plus et un casque ou des écouteurs. Ça te dit ? Si oui, je t'envoie ton lien personnel.

- **Instructions (Test 2):** the Test 1 instructions, with two more lines before the last one:

  > - Dans une scène, tu réponds à un personnage : tu peux lui parler, lui écrire ou choisir une réponse. Si tu lui parles, autorise le micro quand le téléphone te le demande.
  > - Ce que tu dis au personnage est envoyé à Mistral AI pour être compris. Le son de ta voix n'est jamais conservé.

- **Data.** No audio is ever stored. What testers say or type is kept in `transcripts` only when they ticked the box (PRD 17.4, D10). The owner labels 20 of those transcripts for the golden set after Test 2 (O6); keep them out of the public repository until PRD 21, Q38 is decided.
- **Report.** `npm run report -- --test 2 --since <first day of Test 2>` writes `docs/tests/test-2-results.md`, with H3, H4, talk modes, fallbacks and latency. H3 counts every talk turn, including those of testers whose microphone was refused or missing, so it is a lower bound (PRD 21, Q39).
