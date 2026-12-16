# Making reels for Lyrune

Work from this repository's root. Read the current brief first. If the user asks for a preview, produce the requested samples and respect any approval boundary before recording more. Keep unpublished plans, scripts, media, names and credentials outside the public checkout. Give the user local links to private files. Publishing to Buffer or pushing private artifacts to GitHub requires a separate explicit request.

## Write and plan

1. Create a unique private sibling directory for the batch. Write original scripts there in `plan.json`, a JSON array. Use `examples/prompts` for format and `examples/audio/library.json` for music choices. Use one stable string `id` per reel and add `title` and `description`. Write an individual description followed by up to five relevant hashtags. The exported `reels.json` contains exactly these three fields per item.
2. Give each script a `narrator` of `male` or `female`, `performance_direction`, `piano_cue`, and ordered `scenes` with `voice` and `content`. Use different situations, characters, first images and endings. Vary the piano with the emotion of each ending. Cast the protagonist as instructed. Keep the British voice presets unless the brief says otherwise.
3. Write for the ear. Let an everyday detail build towards a specific emotional turn. Let the opening flow, choose a word where the narrator almost stops, and leave the listener space before the last line. Put acting directions outside spoken text. Use `speech_pauses` sparingly. Check every script for repetition, pronunciation, visual continuity and whether its ending earns the silence.
4. Run `python3 -m reels.batch "$BATCH" plan` to validate the complete list, prepare jobs and export metadata without API calls. Never count a plan or a recording as a finished reel. Use a new batch directory to change an already prepared plan.

## Generate and check

- Run `python3 -m reels.batch "$BATCH" voice --ids ID1 ID2` to use Gemini with the current project. Honour any free-tier restriction. Supply API keys through the environment only. Stop at a quota error and report the affected ID and completed count. Never log or commit keys.
- For short poems with a shared performance direction, the voice stage accepts `--take-size 2` through `--take-size 20`. Read the grouped recording instructions in README.md. Check a sample from each voice and listen at poem boundaries. Resume cached takes with the same arguments. Keep individual takes for bespoke acting directions.
- Run `python3 -m reels.batch "$BATCH" footage --ids ID1 ID2`. With local art, supply a `plate` filename in every scene of a script, under `$BATCH/plates/`. With no plate names this invokes the configured image API. Use the saved style reference and template, changing only the scene content. Inspect generated pictures for lettering, outlines, inconsistent characters and drift. Keep captions, the handle and moving grain in rendering.
- Run `python3 -m reels.batch "$BATCH" render --ids ID1 ID2`. The default handle is `@Lyrune`. Keep direct cuts, word timing, moving grain and the piano response in the pauses. Check exported clips with ffprobe and inspect representative frames and speech. Check that the last word is intact. Confirm titles, unique IDs and no more than five hashtags in every description.
- For an authorized full run, omit `--ids`. The `all` stage runs voice, footage, and render per reel and resumes completed stages. Verify the output count in `$BATCH/reels/` against `reels.json`. Report any missing IDs. No batch stage uploads media.
- After changing the workflow, run `python3 -m unittest discover -s tests -v` and `git diff --check`. Stage reusable code, tests and documentation explicitly.
