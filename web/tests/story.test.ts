import { describe, expect, it } from "vitest";
import type { Manifest } from "@/lib/runtime/manifest";
import { checkManifest, resolveClip, StoryError, StoryRuntime, type Action } from "@/lib/runtime/story";
import { fixtureManifest, freshManifest } from "./fixtures/ep00-mini.manifest";

function runtime(manifest: Manifest = freshManifest(), variant: "plain" | "rich" = "rich"): StoryRuntime {
  return new StoryRuntime(manifest, variant);
}

/** Start and play the intro, the path choice and the chosen scene, up to the talk with Bastien. */
function toTalk(path: "bridge" | "willows"): { story: StoryRuntime; actions: Action[] } {
  const story = runtime();
  story.start();
  story.segmentEnded("intro");
  story.choose(path === "bridge" ? 0 : 1);
  story.segmentEnded(path);
  return { story, actions: story.segmentEnded("lock") };
}

/** Tap the visible option whose intent matches, as the player would. */
function tap(story: StoryRuntime, actions: Action[], intent: string): Action[] {
  const shown = actions.find((action) => action.kind === "showTapOptions");
  if (shown?.kind !== "showTapOptions") throw new Error("no tap options shown");
  const option = shown.options.find((candidate) => candidate.intent === intent);
  if (option === undefined) throw new Error(`'${intent}' is not a visible tap option`);
  return story.talkInput(option.intent, "tap");
}

describe("StoryRuntime: scenes and choices", () => {
  it("starts by playing the start scene", () => {
    expect(runtime().start()).toEqual([{ kind: "playSegment", node: "intro" }]);
  });

  it("shows the choice with its visible options when the intro ends", () => {
    const story = runtime();
    story.start();
    expect(story.segmentEnded("intro")).toEqual([
      {
        kind: "showChoice",
        node: "path",
        options: [
          { index: 0, label: "Le vieux pont de bois", to: "bridge" },
          { index: 1, label: "Le chemin des saules", to: "willows" },
        ],
      },
    ]);
  });

  it.each([
    ["bridge", 0, ["clue_lantern"]],
    ["willows", 1, ["clue_lullaby"]],
  ] as const)("goes to %s and sets its flag when the scene ends", (scene, index, flags) => {
    const story = runtime();
    story.start();
    story.segmentEnded("intro");
    expect(story.choose(index)).toEqual([{ kind: "playSegment", node: scene }]);
    expect(story.snapshot().flags).toEqual([]);
    expect(story.segmentEnded(scene)).toEqual([{ kind: "playSegment", node: "lock" }]);
    expect(story.snapshot()).toEqual({ node: "lock", flags, turn: 0 });
  });

  it("starts the talk with its tap options when the lock scene ends", () => {
    const { actions } = toTalk("bridge");
    expect(actions).toEqual([
      { kind: "startTalk", node: "bastien" },
      {
        kind: "showTapOptions",
        node: "bastien",
        options: [
          { index: 0, label: "Lui ordonner d'ouvrir la vanne", intent: "order" },
          { index: 2, label: "Lui demander ce qui le retient", intent: "open_question" },
          { index: 3, label: "Lui parler de la lanterne sur le marais", intent: "clue" },
        ],
      },
    ]);
  });

  it("works the same in the plain variant", () => {
    const story = runtime(freshManifest(), "plain");
    expect(story.variant).toBe("plain");
    expect(story.start()).toEqual([{ kind: "playSegment", node: "intro" }]);
  });
});

describe("StoryRuntime: talk scene and endings", () => {
  it("bridge, question then proposal: success", () => {
    const { story, actions } = toTalk("bridge");
    const afterQuestion = tap(story, actions, "open_question");
    expect(afterQuestion).toEqual([
      { kind: "playClip", node: "bastien", clip: "reply:r_reveal" },
      {
        kind: "showTapOptions",
        node: "bastien",
        options: [
          { index: 0, label: "Lui ordonner d'ouvrir la vanne", intent: "order" },
          { index: 5, label: "Lui promettre de tout prendre sur toi", intent: "generic_proposal" },
          { index: 6, label: "Lui proposer de prévenir Lise avant d'ouvrir", intent: "fit_proposal" },
        ],
      },
    ]);
    expect(story.snapshot()).toEqual({ node: "bastien", flags: ["clue_lantern", "need_found"], turn: 1 });

    expect(tap(story, afterQuestion, "fit_proposal")).toEqual([
      { kind: "playClip", node: "bastien", clip: "reply:r_accept" },
      { kind: "playSegment", node: "end-success" },
    ]);
    expect(story.snapshot()).toEqual({
      node: "end-success",
      flags: ["clue_lantern", "need_found"],
      turn: 0,
      outcome: "success",
    });
    expect(story.segmentEnded("end-success")).toEqual([
      { kind: "ending", node: "end-success", outcome: "success" },
      { kind: "end" },
    ]);
    expect(story.snapshot().node).toBe("END");
  });

  it("willows, lullaby clue then proposal: success", () => {
    const { story, actions } = toTalk("willows");
    const afterClue = tap(story, actions, "clue");
    expect(afterClue[0]).toEqual({ kind: "playClip", node: "bastien", clip: "reply:r_clue" });
    expect(tap(story, afterClue, "fit_proposal").at(-1)).toEqual({ kind: "playSegment", node: "end-success" });
  });

  it("three orders: failure, with its debrief", () => {
    const { story, actions } = toTalk("willows");
    let next = tap(story, actions, "order");
    next = tap(story, next, "order");
    expect(story.snapshot().turn).toBe(2);
    expect(tap(story, next, "order")).toEqual([
      { kind: "playClip", node: "bastien", clip: "reply:r_order" },
      { kind: "playSegment", node: "end-failure" },
    ]);
    expect(story.segmentEnded("end-failure")).toEqual([
      { kind: "ending", node: "end-failure", outcome: "failure" },
      { kind: "end" },
    ]);
    expect(story.debrief()).toEqual({
      node: "bastien",
      outcome: "failure",
      text: "Bastien cachait une raison : sa fille Lise était sur le chemin du marais.",
    });
  });

  it("need found but no proposal: partial", () => {
    const { story, actions } = toTalk("bridge");
    let next = tap(story, actions, "order");
    next = tap(story, next, "open_question");
    expect(tap(story, next, "generic_proposal").at(-1)).toEqual({ kind: "playSegment", node: "end-partial" });
    expect(story.segmentEnded("end-partial")[0]).toEqual({ kind: "ending", node: "end-partial", outcome: "partial" });
    expect(story.debrief()?.outcome).toBe("partial");
  });

  it("exposes the last talk step for the talk_turn event", () => {
    const { story, actions } = toTalk("bridge");
    expect(story.lastTalkStep).toBeNull();
    tap(story, actions, "order");
    expect(story.lastTalkStep).toEqual({
      node: "bastien",
      source: "tap",
      input: "order",
      intent: "order",
      else_applied: false,
      reply: "r_order",
      outcome: null,
      ended: false,
      next: null,
      turn: 1,
      flags: ["clue_lantern"],
    });
  });

  it("applies else to voice and text inputs", () => {
    const { story } = toTalk("bridge");
    expect(story.talkInput("village", "voice")[0]).toEqual({ kind: "playClip", node: "bastien", clip: "reply:r_village" });
    story.talkInput("not_understood", "voice");
    expect(story.lastTalkStep).toMatchObject({ intent: "not_understood", turn: 1, source: "voice" });
    const actions = story.talkInput("not_understood", "text");
    expect(actions[0]).toEqual({ kind: "playClip", node: "bastien", clip: "reply:r_off_topic" });
    expect(story.lastTalkStep).toMatchObject({ intent: "off_topic", turn: 2, source: "text" });
  });

  it("plays the not_understood clip without using a turn", () => {
    const { story } = toTalk("bridge");
    const actions = story.talkInput("not_understood", "voice");
    expect(actions[0]).toEqual({ kind: "playClip", node: "bastien", clip: "not_understood" });
    expect(actions[1]?.kind).toBe("showTapOptions");
    expect(story.snapshot().turn).toBe(0);
  });

  it("tells an author reply named not_understood from the built-in not_understood clip", () => {
    // Reply ids are free snake_case: only intent ids reserve not_understood (PRD 11.9).
    const manifest = JSON.parse(JSON.stringify(freshManifest()).replaceAll('"r_order"', '"not_understood"')) as Manifest;
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    story.choose(0);
    story.segmentEnded("bridge");
    const actions = story.segmentEnded("lock");
    expect(tap(story, actions, "order")[0]).toEqual({ kind: "playClip", node: "bastien", clip: "reply:not_understood" });
    expect(resolveClip(manifest, "bastien", "reply:not_understood")?.text).toBe("Je ne reçois pas d'ordres. Pas ce soir.");
    expect(story.talkInput("not_understood", "voice")[0]).toEqual({ kind: "playClip", node: "bastien", clip: "not_understood" });
  });

  it("ends without outcome when no talk scene was played", () => {
    const manifest = freshManifest();
    const intro = manifest.nodes.intro;
    if (intro?.type !== "scene") throw new Error("fixture changed");
    intro.next = [{ to: "END", if: null }];
    const story = runtime(manifest);
    story.start();
    expect(story.segmentEnded("intro")).toEqual([{ kind: "ending", node: "intro" }, { kind: "end" }]);
    expect(story.debrief()).toBeNull();
    expect(story.snapshot()).toEqual({ node: "END", flags: [], turn: 0 });
  });
});

/**
 * Walk every path a listener can take by tapping, as the player would, and check each one ends
 * on the ending that matches the talk outcome.
 */
describe("StoryRuntime: every tap path", () => {
  interface Path {
    taps: string[];
    ending: Action;
  }

  /** Play segments to their end, as the player would, until the story waits for the listener. */
  function drain(story: StoryRuntime, actions: Action[]): Action[] {
    let last = actions.at(-1);
    while (last?.kind === "playSegment") {
      actions = story.segmentEnded(last.node);
      last = actions.at(-1);
    }
    return actions;
  }

  function explore(): Path[] {
    const paths: Path[] = [];
    const walk = (replay: (string | number)[]): void => {
      const story = runtime();
      let actions = drain(story, story.start());
      for (const input of replay) {
        actions = drain(story, typeof input === "number" ? story.choose(input) : story.talkInput(input, "tap"));
      }
      const last = actions.at(-1);
      if (last?.kind === "end") {
        const ending = actions.find((action) => action.kind === "ending");
        if (ending === undefined) throw new Error("end without ending");
        paths.push({ taps: replay.map(String), ending });
      } else if (last?.kind === "showChoice") {
        for (const option of last.options) walk([...replay, option.index]);
      } else if (last?.kind === "showTapOptions") {
        for (const option of last.options) walk([...replay, option.intent]);
      } else {
        throw new Error(`unexpected action ${JSON.stringify(last)}`);
      }
    };
    walk([]);
    return paths;
  }

  const paths = explore();

  it("reaches END on every path, with the ending that matches the outcome", () => {
    expect(paths.length).toBeGreaterThan(10);
    for (const { ending } of paths) {
      if (ending.kind !== "ending") throw new Error("not an ending");
      expect(ending.node).toBe(`end-${ending.outcome}`);
    }
  });

  it("reaches all three endings from both paths", () => {
    for (const first of ["0", "1"]) {
      const outcomes = new Set(
        paths.filter((path) => path.taps[0] === first).map((path) => (path.ending.kind === "ending" ? path.ending.outcome : "")),
      );
      expect([...outcomes].sort()).toEqual(["failure", "partial", "success"]);
    }
  });
});

describe("StoryRuntime: flags, conditions and option indexes", () => {
  it("takes the first true transition", () => {
    const manifest = freshManifest();
    const lock = manifest.nodes.lock;
    if (lock?.type !== "scene") throw new Error("fixture changed");
    lock.next = [
      { to: "end-partial", if: "clue_lantern && clue_lullaby" },
      { to: "end-success", if: "clue_lullaby" },
      { to: "bastien", if: null },
    ];
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    story.choose(1);
    story.segmentEnded("willows");
    expect(story.segmentEnded("lock")).toEqual([{ kind: "playSegment", node: "end-success" }]);
  });

  it("applies a scene's set before unset", () => {
    const manifest = freshManifest();
    const intro = manifest.nodes.intro;
    if (intro?.type !== "scene") throw new Error("fixture changed");
    intro.set = ["need_found", "clue_lantern"];
    intro.unset = ["need_found"];
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    expect(story.snapshot().flags).toEqual(["clue_lantern"]);
  });

  it("hides options whose condition is false, keeps original indexes, and applies the option's flags", () => {
    const manifest = freshManifest();
    const intro = manifest.nodes.intro;
    const path = manifest.nodes.path;
    if (intro?.type !== "scene" || path?.type !== "choice") throw new Error("fixture changed");
    intro.set = ["clue_lantern"];
    path.options = [
      { label: "Caché", to: "bridge", set: [], unset: [], if: "!clue_lantern" },
      { label: "Le vieux pont de bois", to: "bridge", set: ["need_found"], unset: ["clue_lantern"], if: null },
      { label: "Le chemin des saules", to: "willows", set: [], unset: [], if: "clue_lantern" },
    ];
    const story = runtime(manifest);
    story.start();
    const [shown] = story.segmentEnded("intro");
    expect(shown).toEqual({
      kind: "showChoice",
      node: "path",
      options: [
        { index: 1, label: "Le vieux pont de bois", to: "bridge" },
        { index: 2, label: "Le chemin des saules", to: "willows" },
      ],
    });
    expect(() => story.choose(0)).toThrow(/not visible/);
    story.choose(1);
    expect(story.snapshot().flags).toEqual(["need_found"]);
  });

  it.each([
    [1, [null, "need_found"]],
    [4, [null, null, null, null]],
  ])("throws when %i options are visible", (count, conditions) => {
    const manifest = freshManifest();
    const path = manifest.nodes.path;
    if (path?.type !== "choice") throw new Error("fixture changed");
    path.options = conditions.map((condition, i) => ({ label: `Option ${i}`, to: "bridge", set: [], unset: [], if: condition }));
    const story = runtime(manifest);
    story.start();
    expect(() => story.segmentEnded("intro")).toThrow(`choice 'path' shows ${count} options; 2 or 3 must be visible`);
  });

  it("throws when fewer than 2 tap options are visible", () => {
    const manifest = freshManifest();
    const talk = manifest.nodes.bastien;
    if (talk?.type !== "talk") throw new Error("fixture changed");
    talk.tap_options = talk.tap_options.slice(0, 2).map((option) => ({ ...option, if: "need_found" }));
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    story.choose(0);
    story.segmentEnded("bridge");
    expect(() => story.segmentEnded("lock")).toThrow(/talk 'bastien' shows 0 options/);
  });
});

describe("StoryRuntime: reprompt and idle", () => {
  it("plays the reprompt once per visit of the choice", () => {
    const story = runtime();
    story.start();
    expect(story.noInput()).toEqual([]);
    story.segmentEnded("intro");
    expect(story.noInput()).toEqual([{ kind: "playClip", node: "path", clip: "reprompt" }]);
    expect(story.noInput()).toEqual([]);
  });

  it("plays the idle line once per talk", () => {
    const { story, actions } = toTalk("bridge");
    expect(story.noInput()).toEqual([{ kind: "playClip", node: "bastien", clip: "idle" }]);
    tap(story, actions, "order");
    expect(story.noInput()).toEqual([]);
  });

  it("plays nothing when the node has no reprompt", () => {
    const manifest = freshManifest();
    const path = manifest.nodes.path;
    if (path?.type !== "choice") throw new Error("fixture changed");
    path.reprompt = null;
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    expect(story.noInput()).toEqual([]);
  });

  it("resolves every clip id to its text and audio", () => {
    expect(resolveClip(fixtureManifest, "path", "reprompt")?.text).toBe("Le pont, ou les saules ? L'eau ne t'attendra pas.");
    expect(resolveClip(fixtureManifest, "bastien", "reply:r_accept")?.audio.rich?.src).toBe("bastien.r_accept.rich.000000.m4a");
    expect(resolveClip(fixtureManifest, "bastien", "thinking")?.text).toBe("Hmm…");
    expect(resolveClip(fixtureManifest, "bastien", "not_understood")?.audio.plain?.duration).toBe(2);
    expect(resolveClip(fixtureManifest, "bastien", "idle")?.text).toMatch(/^Alors \?/);
    expect(resolveClip(fixtureManifest, "bastien", "reply:missing")).toBeNull();
    expect(resolveClip(fixtureManifest, "intro", "reprompt")).toBeNull();
  });
});

describe("StoryRuntime: wrong calls throw", () => {
  it("before start", () => {
    const story = runtime();
    expect(() => story.segmentEnded("intro")).toThrow(StoryError);
    expect(() => story.snapshot()).toThrow(/not started/);
    expect(() => story.noInput()).toThrow(/not started/);
  });

  it("when start is called twice", () => {
    const story = runtime();
    story.start();
    expect(() => story.start()).toThrow(/already started/);
  });

  it("when the node does not match the current node", () => {
    const story = runtime();
    story.start();
    expect(() => story.segmentEnded("lock")).toThrow(/not the current node/);
    expect(() => story.choose(0)).toThrow(/is a scene, not a choice/);
    expect(() => story.talkInput("order", "tap")).toThrow(/is a scene, not a talk/);
  });

  it("when a segment ends during a choice, or an option index is out of range", () => {
    const story = runtime();
    story.start();
    story.segmentEnded("intro");
    expect(() => story.segmentEnded("path")).toThrow(/is a choice, not a scene/);
    expect(() => story.choose(2)).toThrow(/not visible/);
    expect(() => story.choose(-1)).toThrow(/not visible/);
  });

  it("when the intent is unknown", () => {
    const { story } = toTalk("bridge");
    expect(() => story.talkInput("dance", "tap")).toThrow(/unknown intent/);
  });

  it("after the end", () => {
    const { story, actions } = toTalk("bridge");
    tap(story, tap(story, actions, "open_question"), "fit_proposal");
    story.segmentEnded("end-success");
    expect(() => story.segmentEnded("end-success")).toThrow(/has ended/);
    expect(() => story.talkInput("order", "tap")).toThrow(/has ended/);
  });

  it("when the variant was not rendered", () => {
    const manifest = freshManifest();
    manifest.variants = ["plain"];
    expect(() => new StoryRuntime(manifest, "rich")).toThrow(/variant 'rich'/);
  });
});

describe("checkManifest", () => {
  it("accepts the fixture", () => {
    expect(() => checkManifest(freshManifest())).not.toThrow();
  });

  it("rejects bad expressions, unknown flags, targets and replies", () => {
    const manifest = freshManifest();
    const intro = manifest.nodes.intro;
    const talk = manifest.nodes.bastien;
    if (intro?.type !== "scene" || talk?.type !== "talk") throw new Error("fixture changed");
    intro.next = [{ to: "nowhere", if: "lise_safe" }, { to: "path", if: "a &&" }];
    const firstIntent = talk.intents[0];
    if (firstIntent === undefined) throw new Error("fixture changed");
    firstIntent.reply = "r_missing";
    talk.outcomes.success = "end-missing";
    const message = (() => {
      try {
        checkManifest(manifest);
        return "";
      } catch (error) {
        return (error as Error).message;
      }
    })();
    expect(message).toMatch(/unknown flag 'lise_safe'/);
    expect(message).toMatch(/unknown target 'nowhere'/);
    expect(message).toMatch(/expected a flag/);
    expect(message).toMatch(/unknown reply 'r_missing'/);
    expect(message).toMatch(/unknown outcome node 'end-missing'/);
  });

  it("rejects a missing start node", () => {
    const manifest = freshManifest();
    manifest.start = "prologue";
    expect(() => new StoryRuntime(manifest, "rich")).toThrow(/start node 'prologue'/);
  });
});

/** Error message of checkManifest, or "" when the manifest passes. */
function checkMessage(manifest: Manifest): string {
  try {
    checkManifest(manifest);
    return "";
  } catch (error) {
    return (error as Error).message;
  }
}

function sceneOf(manifest: Manifest, id: string) {
  const node = manifest.nodes[id];
  if (node?.type !== "scene") throw new Error("fixture changed");
  return node;
}

function choiceOf(manifest: Manifest, id: string) {
  const node = manifest.nodes[id];
  if (node?.type !== "choice") throw new Error("fixture changed");
  return node;
}

function talkOf(manifest: Manifest, id = "bastien") {
  const node = manifest.nodes[id];
  if (node?.type !== "talk") throw new Error("fixture changed");
  return node;
}

describe("StoryRuntime: sequencing edge cases", () => {
  it("ends the story when a choice option points to END, after applying the option's flags", () => {
    const manifest = freshManifest();
    choiceOf(manifest, "path").options[1] = { label: "Rentrer chez toi", to: "END", set: ["need_found"], unset: [], if: null };
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    expect(story.choose(1)).toEqual([{ kind: "ending", node: "intro" }, { kind: "end" }]);
    expect(story.snapshot()).toEqual({ node: "END", flags: ["need_found"], turn: 0 });
  });

  it("ends the story when a talk outcome points to END, with the outcome and its debrief", () => {
    const manifest = freshManifest();
    talkOf(manifest).outcomes.failure = "END";
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    story.choose(0);
    story.segmentEnded("bridge");
    story.segmentEnded("lock");
    story.talkInput("order", "tap");
    story.talkInput("order", "tap");
    expect(story.talkInput("order", "tap")).toEqual([
      { kind: "playClip", node: "bastien", clip: "reply:r_order" },
      { kind: "ending", node: "lock", outcome: "failure" },
      { kind: "end" },
    ]);
    expect(story.debrief()?.outcome).toBe("failure");
    expect(story.snapshot()).toMatchObject({ node: "END", outcome: "failure", turn: 0 });
  });

  it("ends on the intent outcome when it comes on the last turn", () => {
    const { story, actions } = toTalk("bridge");
    const next = tap(story, actions, "order");
    const afterQuestion = tap(story, next, "open_question");
    expect(story.snapshot().turn).toBe(2);
    expect(tap(story, afterQuestion, "fit_proposal").at(-1)).toEqual({ kind: "playSegment", node: "end-success" });
    expect(story.debrief()?.outcome).toBe("success");
  });

  it("starts a talk afresh when the story comes back to it", () => {
    const manifest = freshManifest();
    sceneOf(manifest, "end-failure").next = [{ to: "lock", if: null }];
    const { story, actions } = (() => {
      const s = runtime(manifest);
      s.start();
      s.segmentEnded("intro");
      s.choose(0);
      s.segmentEnded("bridge");
      return { story: s, actions: s.segmentEnded("lock") };
    })();
    expect(story.noInput()).toEqual([{ kind: "playClip", node: "bastien", clip: "idle" }]);
    story.talkInput("not_understood", "voice");
    let next = tap(story, actions, "order");
    next = tap(story, next, "order");
    tap(story, next, "order");
    story.segmentEnded("end-failure");
    expect(story.segmentEnded("lock")[0]).toEqual({ kind: "startTalk", node: "bastien" });
    expect(story.snapshot()).toMatchObject({ node: "bastien", turn: 0, outcome: "failure" });
    expect(story.noInput()).toEqual([{ kind: "playClip", node: "bastien", clip: "idle" }]);
    expect(story.talkInput("not_understood", "voice")[0]).toEqual({ kind: "playClip", node: "bastien", clip: "not_understood" });
  });

  it("plays the reprompt again on a new visit of the same choice", () => {
    const manifest = freshManifest();
    sceneOf(manifest, "bridge").next = [{ to: "intro", if: null }];
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    expect(story.noInput()).toHaveLength(1);
    story.choose(0);
    story.segmentEnded("bridge");
    story.segmentEnded("intro");
    expect(story.noInput()).toEqual([{ kind: "playClip", node: "path", clip: "reprompt" }]);
  });

  it("gives no debrief when the outcome has no debrief text", () => {
    const manifest = freshManifest();
    delete talkOf(manifest).debrief.failure;
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    story.choose(0);
    story.segmentEnded("bridge");
    story.segmentEnded("lock");
    for (let i = 0; i < 3; i += 1) story.talkInput("order", "tap");
    expect(story.debrief()).toBeNull();
    expect(story.snapshot().outcome).toBe("failure");
  });

  it("ignores a late no-input timer once the story has ended", () => {
    const manifest = freshManifest();
    choiceOf(manifest, "path").options[0] = { label: "Rentrer chez toi", to: "END", set: [], unset: [], if: null };
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    story.choose(0);
    expect(story.noInput()).toEqual([]);
  });
});

describe("StoryRuntime: calls in the wrong state throw", () => {
  it("during a choice", () => {
    const story = runtime();
    story.start();
    story.segmentEnded("intro");
    expect(() => story.talkInput("order", "tap")).toThrow(/is a choice, not a talk/);
  });

  it("during a talk", () => {
    const { story } = toTalk("bridge");
    expect(() => story.choose(0)).toThrow(/is a talk, not a choice/);
    expect(() => story.segmentEnded("bastien")).toThrow(/is a talk, not a scene/);
    expect(() => story.segmentEnded("lock")).toThrow(/not the current node/);
  });

  it("after the end", () => {
    const manifest = freshManifest();
    choiceOf(manifest, "path").options[0] = { label: "Rentrer chez toi", to: "END", set: [], unset: [], if: null };
    const story = runtime(manifest);
    story.start();
    story.segmentEnded("intro");
    story.choose(0);
    expect(() => story.choose(0)).toThrow(/has ended/);
    expect(() => story.start()).toThrow(/already started/);
  });

  it("when a tap option is not an intent id", () => {
    const { story } = toTalk("bridge");
    expect(() => story.talkInput("Lui ordonner d'ouvrir la vanne", "tap")).toThrow(/unknown intent/);
    expect(story.snapshot()).toEqual({ node: "bastien", flags: ["clue_lantern"], turn: 0 });
  });
});

describe("checkManifest: problems that would break a session", () => {
  it("rejects an outcome that has no node", () => {
    const fromEndRule = freshManifest();
    delete talkOf(fromEndRule).outcomes.partial;
    expect(checkMessage(fromEndRule)).toMatch(/bastien: outcome 'partial' has no node in outcomes/);

    const fromIntent = freshManifest();
    delete talkOf(fromIntent).outcomes.success;
    expect(checkMessage(fromIntent)).toMatch(/bastien: outcome 'success' has no node in outcomes/);
  });

  it("rejects an else cycle", () => {
    const manifest = freshManifest();
    const talk = talkOf(manifest);
    talk.intents = talk.intents.map((intent) =>
      intent.id === "generic_proposal" ? { ...intent, requires: "clue_lantern", else: "fit_proposal" } : intent,
    );
    expect(checkMessage(manifest)).toMatch(/bastien: 'else' cycle from intent 'fit_proposal'/);
  });

  it("does not take inherited object properties for nodes, replies or intents", () => {
    const manifest = freshManifest();
    sceneOf(manifest, "intro").next = [{ to: "constructor", if: null }];
    const talk = talkOf(manifest);
    talk.off_topic_reply = "constructor";
    const first = talk.intents[0];
    if (first === undefined) throw new Error("fixture changed");
    first.reply = "tostring";
    talk.outcomes.failure = "constructor";
    const message = checkMessage(manifest);
    expect(message).toMatch(/intro: unknown target 'constructor'/);
    expect(message).toMatch(/unknown off_topic_reply 'constructor'/);
    expect(message).toMatch(/unknown outcome node 'constructor'/);
    expect(resolveClip(fixtureManifest, "bastien", "reply:constructor")).toBeNull();
    expect(resolveClip(fixtureManifest, "constructor", "reprompt")).toBeNull();
  });

  it("rejects a manifest without audio for the chosen variant", () => {
    const manifest = freshManifest();
    delete sceneOf(manifest, "bridge").audio.rich;
    const reply = talkOf(manifest).replies.r_accept;
    if (reply === undefined) throw new Error("fixture changed");
    delete reply.audio.rich;
    expect(() => new StoryRuntime(manifest, "rich")).toThrow(/bridge: no rich audio.*bastien reply r_accept: no rich audio/);
    expect(() => new StoryRuntime(manifest, "plain")).not.toThrow();
  });

  it("checks the reprompt, idle, thinking and not_understood clips of the variant", () => {
    const manifest = freshManifest();
    const reprompt = choiceOf(manifest, "path").reprompt;
    const talk = talkOf(manifest);
    if (reprompt === null || talk.idle === null) throw new Error("fixture changed");
    delete reprompt.audio.plain;
    delete talk.idle.audio.plain;
    delete talk.thinking.audio.plain;
    delete talk.not_understood.audio.plain;
    const message = (() => {
      try {
        new StoryRuntime(manifest, "plain");
        return "";
      } catch (error) {
        return (error as Error).message;
      }
    })();
    for (const where of ["path reprompt", "bastien idle", "bastien thinking", "bastien not_understood"]) {
      expect(message).toContain(`${where}: no plain audio`);
    }
  });

  it("accepts a plain-only manifest for the plain variant", () => {
    const manifest = freshManifest();
    manifest.variants = ["plain"];
    for (const node of Object.values(manifest.nodes)) {
      if (node.type === "scene") delete node.audio.rich;
    }
    expect(() => new StoryRuntime(manifest, "plain")).not.toThrow();
  });
});
