# CleoCuts TikTok videos (Remotion)

Faceless 9:16 ads for TikTok (1080x1920, 30 fps), built in code. Nobody from
the company is on camera: the videos are kinetic text, UI mock-ups, phone
frames and the landing page's stock clips.

```bash
npm i
npm run dev                                        # Studio preview
npm run frames -- CleoCutDemo --count=24 --cols=8  # contact sheet of a video
npx remotion render CleoCutDemo out/cleo-cut-demo.mp4
```

## Layout

- `src/theme.ts`: brand tokens, fonts, easing curves, TikTok safe area.
- `src/components/`: `Background`, `Phone`, `CommandChip`, `LogoMark`.
- `src/scenes/`: scenes shared between videos (`EndCard`) and the first pilot's scenes.
- `src/videos/<Name>/`: one folder per video, with everything only that video needs.
- `src/Root.tsx`: registers every video as a `<Composition>`.
- `public/video/`: the landing's stock clips (one creator, MART PRODUCTION on Pexels, 540x960, no audio). `hero-raw.mp4` is the ungraded 16.8 s take, `hero.mp4` the graded 6 s result.
- `scripts/frames.mjs`: renders frames and tiles them into one sheet.

## Rules for every video

Brand (`.claude/skills/cleocuts-brand`):

- Dark violet world from `theme.ts`; magenta only as a gradient partner.
- Voice commands always in their fixed colour and in curly quotes: “Cleo cut” red, “Cleo keep” green, “Cleo start” blue, “Cleo finish” purple, “Cleo stop” / “Cleo go” amber. Use `CommandChip`.
- Spelling: CleoCuts. Logo only through `LogoMark`. The only link is cleocuts.com.
- Copy voice: short, creator to creator, leads with the voice mechanic, honest, no buzzwords.

Honesty (`PRODUCT.md`):

- Claim only what ships today. No invented numbers, speeds, user counts, ratings, prices, testimonials or comparisons with other editors.
- The man in the stock clips is never presented as a customer and never "says" a recommendation.
- The commands are recognised after the upload, not live. A video may illustrate what a command will do, but must not claim that the app cuts while the camera is running.

TikTok:

- First frame readable: it is the thumbnail and the hook.
- Keep key content inside `SAFE` (top 150, bottom 360, sides 80 px); TikTok's own caption and buttons cover the bottom and the right edge.
- Main text 84 px or larger, supporting text 44 px or larger.
- Videos carry no music: a sound is added in the TikTok app when posting (business accounts may only use the Commercial Music Library).

Remotion:

- Animate with `useCurrentFrame()` and `interpolate()` only; CSS transitions and animations do not render.
- Timing in frames at 30 fps; easing curves from `theme.ts` (`OUT` for entrances, `MOVE` for travel, `LINEAR` for playheads and fades out).
- After a change, render a contact sheet and look at it.
