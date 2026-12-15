# Earscape

Interactive audio stories for headphones. You listen, you choose with a tap, or you talk to the characters.

**Status:** in design. The product requirements are in [PRD.md](PRD.md). The first episode, *La crue*, is a draft in [stories/ep00-la-crue](stories/ep00-la-crue/).

## How it works

- An author writes a story as a partition: text, branches and sound cues in one Markdown file.
- The `immerscore` engine renders it offline with open models: one voice per character, sound effects, ambiences, music, and 3D sound for headphones.
- A web player plays it on a phone. At a choice, you tap. In a talk scene, you speak to a character and it answers.

## Related

- [book2audio](https://github.com/alexandre-darmon/book2audio): ebooks to natural audiobooks on a Mac. Earscape reuses its voice engine.
