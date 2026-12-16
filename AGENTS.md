# Running the studio from Codex

Use `python3 -m reels.studio` from this checkout for every new production. Read [the production guide](STUDIO.md) first. The Codex model in the current conversation orchestrates the stages. GPT-6.3 Astra writes every new script and scene prompt. Keep the model assignment in `reels/astra.py` fixed. If the writer cannot run, surface the error and preserve the checkpoints. Never substitute hand-written scripts, another model, or old artwork to finish the count.

## Brief and resources

1. Use the user's channel, handle, topic, format, count and duration. If an essential value is missing, ask for it. Convert the requested duration to seconds. Make a separate, fresh private sibling directory for each channel, duration and format. Keep batches for the same handle under a common parent so they share the image history. Start from `examples/channels/reels.json` or `examples/channels/long.json`. Select music, style, narration and shot spacing for this brief. Preserve the approved painting, piano and UK poetry defaults for Lyrune.
2. Set `BATCH` to that directory, save `brief.json`, then run `python3 -m reels.studio "$BATCH" estimate`. Report the image count and flag disk or quota constraints. Respect preview and spending limits. Use the Codex GPT Image tool by default. Enable API image generation only when authorised. Supply credentials through the environment. Keep keys, private media, scripts and prompt queues out of Git.
3. When previous originals are available, index them before this batch's first image with `remember --file /path/to/previous/plates`. Keep the shared fingerprint database. Use one original PNG per requested scene with no writing baked into it.

## Ordered stages

- Run `python3 -m reels.studio "$BATCH" write`. Astra writes the entire batch in bounded groups. Use `status` to check progress. If validation fails, retry only the missing work using the same command. Check a sample of scripts against the brief. Resolve factual, casting or style problems before generating images. Wait for `writing_complete` before requesting any artwork.
- With `image_source: codex`, use `next-images --limit 4` to read a small group. For each returned ID call GPT Image with the exact saved prompt and the listed style references. Inspect references before use. Save each output through `accept-image --shot ID --file /absolute/path/to/output.png`. Repeat until the queue is empty. With `image_source: api`, run the `images` stage. Never pass the full queue into chat. A rejected duplicate needs a fresh generation for that same slot. Check for repeated compositions, inconsistent people, borders, illegible details or text. An orientation check and a perceptual hash cannot replace a visual review.
- Once all images are accepted, run `voice`, `render`, then `verify`. Use `--ids` for a selected preview after the image stage. Review the opening, direct cuts, word timing, last syllable, handle and music in actual exports. A grouped voice take uses one shared delivery per narrator. Inspect its boundaries. A production with custom acting or a long-form brief uses separate readings. Honour free-tier restrictions. Stop on a quota or billing issue and report progress without exposing keys.
- Return the verified MP4s in `videos/` and `reels.json` with exactly id, title and description. Distinguish written, illustrated, voiced and rendered totals. Keep the user informed of missing IDs or unresolved quality checks. Publishing to Buffer or uploading to GitHub needs a separate user request.
- For an interrupted production, use the same directory, config, model and selection. Resume from the first incomplete stage. The old `reels.batch` CLI is for previously prepared plans. Never run it over a studio directory.

## Repository changes

Run `python3 -m unittest discover -s tests -v` and `git diff --check`. Stage reusable code, tests and documentation explicitly. Keep tests offline with synthetic fixtures and provider mocks.
