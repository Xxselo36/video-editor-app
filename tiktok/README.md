# CleoCuts TikTok videos (Remotion)

Faceless 9:16 ads for TikTok (1080x1920, 30 fps), built in code: kinetic
text, UI mock-ups, phone frames and a drawn stand-in for the creator. No
person, no footage and no music is baked in.

```bash
npm i
npm run dev                                        # Studio preview
npm run frames -- CleoCutDemo --count=24 --cols=8  # contact sheet of a video
npx remotion render CleoCutDemo out/cleo-cut-demo.mp4
```

## Layout

- `src/theme.ts`: brand tokens, fonts, easing curves, TikTok safe area, the 0.5 s beat.
- `src/components/`: shared pieces.
  - `Background`: the dark violet page.
  - `BrandTag`: logo and name in the top left, from the first frame of every video.
  - `EndCard`: logo, one line, cleocuts.com; 2 s after a trend twist.
  - `Phone`: a generic phone frame. `Creator`: the head-and-shoulders stand-in for a person filming.
  - `CommandChip`: a voice command in its fixed colour.
  - `Sfx`: one sound effect at a frame (CC0 files in `public/sfx/`).
  - `LogoMark`.
- `src/videos/<Name>/`: one folder per video, with everything only that video needs.
- `src/Root.tsx`: registers every video as a `<Composition>`.
- `scripts/frames.mjs`: renders frames and tiles them into one sheet.

## Rules for every video

Brand (`.claude/skills/cleocuts-brand`):

- Dark violet world from `theme.ts`; magenta only as a gradient partner.
- Voice commands always in their fixed colour and in curly quotes: “Cleo cut” red, “Cleo keep” green, “Cleo start” blue, “Cleo finish” purple, “Cleo stop” / “Cleo go” amber. Use `CommandChip`.
- Spelling: CleoCuts. Logo only through `LogoMark`. The only link is cleocuts.com.
- Copy voice: short, creator to creator, leads with the voice mechanic, honest, no buzzwords. Sell saying the command, not "AI".

Honesty (`PRODUCT.md`):

- Claim only what ships today. No invented numbers, speeds, user counts, ratings, prices, testimonials or comparisons with other editors, not even as a joke. Joke numbers about an obviously fictional creator's pain ("take 14") are fine.
- The commands are recognised after the upload, not live. A video may illustrate what a command will do, but must not claim that the app cuts while the camera is running.
- “Cleo cut” throws away the take that just went wrong; the creator then says the sentence again while the camera keeps rolling.

Legal and platform (researched 2026-12-28; research, not legal advice):

- No identifiable person: no stock clip or photo of a person. A stock licence does not clear the person's consent to appear in an advertisement, and words put next to a real person make it seem they said them. Use `Creator`.
- The sender is recognisable from the first second: `BrandTag` in every video. No "mystery brand" reveal.
- No third-party material: no songs, no other users' sounds, no film, TV or game clips, no characters, no logos, no imitation of a named company's interface or of TikTok's own. Interface mock-ups are generic own designs.
- No fake testimonials, comments, notifications or tappable-looking buttons.
- Sound: only the CC0 effects in `public/sfx/` (`LICENSES.md` logs every origin). Music is added in the TikTok app from the Commercial Music Library. A trend that needs one specific commercial song is closed to us.
- When posting: turn on "Disclose commercial content" > "Your brand" on every post.

TikTok:

- First frame readable: it is the thumbnail and the hook. One native-looking line, a specific creator situation.
- Keep key content between `CONTENT_TOP` (250) and `CONTENT_BOTTOM` (1560) and 80 px from the sides; TikTok's own caption and buttons cover the bottom and the right edge, and the brand tag owns the row above.
- Main text 84 px or larger, supporting text 44 px or larger. A text stays at least 0.35 s per word plus 0.4 s.
- Cuts on the 0.5 s grid (`BEAT`, 15 frames), so a 120 BPM library track lines up.
- A trend twist runs 6 to 14 s plus a 2 s end card; a product demo 15 to 30 s.

Remotion:

- Animate with `useCurrentFrame()` and `interpolate()` only; CSS transitions and animations do not render.
- Easing curves from `theme.ts` (`OUT` for entrances, `MOVE` for travel, `LINEAR` for playheads and fades out).
- After a change, render a contact sheet and look at it.
