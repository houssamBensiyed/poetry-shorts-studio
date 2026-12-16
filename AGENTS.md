# Running the studio from Codex

Use `python3 -m reels.studio` from this checkout for every new production. Read [the production guide](STUDIO.md) first. The current Codex model orchestrates the stages. Delegate every script and scene prompt to GPT-6.3 Astra. If the writer cannot run, surface the error and preserve the checkpoints. Never substitute hand-written scripts, another model, or old artwork to finish the count.

If you are a delegated agent, follow only your assigned role under [.codex/agents](.codex/agents/) and the private request. Do not start a production or spawn another agent.

## Brief and resources

Check the Python environment and dependencies in [Prepare](STUDIO.md#prepare) before running any studio command. Reuse the environment for subsequent commands.

1. Use the user's channel, handle, topic, format, count and duration. If an essential value is missing, ask for it. Convert the requested duration to seconds. Make a separate, fresh private sibling directory for each channel, duration and format. Keep batches for the same handle under a common parent so they share the image history. Start from `examples/channels/reels.json` or `examples/channels/long.json`. Select music, style, narration and shot spacing for this brief. Preserve the approved painting, piano and UK poetry defaults for Lyrune.
2. Set `BATCH` to that directory, save `brief.json`, then run `python3 -m reels.studio "$BATCH" estimate`. Report the image count and flag disk or quota constraints. Respect preview and spending limits. Use the Codex GPT Image tool by default. Enable API image generation only when authorised. Supply credentials through the environment. Keep keys, private media, scripts and prompt queues out of Git.
3. When previous originals are available, index them before this batch's first image with `remember --file /path/to/previous/plates`. Keep the shared fingerprint database. Use one original PNG per requested scene with no writing baked into it.

## Ordered stages

### Codex Web and Cloud writing

1. Run `python3 -m reels.studio "$BATCH" write-cloud`. This creates a private request or validates the last answer. Keep the chat focused on progress and file paths.
2. On `waiting_for_astra`, delegate the absolute `request` path to the role specified by `agent`. The [script_writer](.codex/agents/script_writer.toml) handles narration, metadata, outlines and sections for the whole batch. The [prompt_writer](.codex/agents/prompt_writer.toml) then turns the locked scripts into unique shot descriptions. Both roles require GPT-6.3 Astra. Each worker reads only its packet and saves its answer privately.
3. For each role use a fresh context. Where named roles are unavailable, use `spawn_agent` with `fork_turns="none"` and the matching TOML developer instructions. For either writer explicitly select `model="gpt-6.3-astra"` and `reasoning_effort="low"`. Check availability and stop if the required agent, model, tool or shared folder is unavailable.
4. Wait for the answer. Run `write-cloud` again to validate it and get the next assignment. On error, resume with the same command so accepted work is skipped. Return a rejected answer to its original role for repair if it still fails. Never write or edit answers yourself. Check sample scripts and prompts before artwork. Only `writing_complete: true` releases images. Use `write` or the writing phase of `run` only for explicit standalone CLI productions.

### Image agent, sound and export

- With `image_source: codex`, run `python3 -m reels.studio "$BATCH" images-cloud --limit 4` or use a smaller limit for a preview. On `waiting_for_gpt_image`, delegate the returned request path to [image_generator](.codex/agents/image_generator.toml). This worker inherits the orchestration model and calls the native GPT Image tool. Keep prompts and references in the private packet. Wait for its imports before requesting more. Never dispatch overlapping packets. Verify accepted IDs, inspect the results and retry missing shots only within the user's budget. Stop at the preview limit or when the stage is `images_complete`. With explicitly authorised `image_source: api`, use `images` instead.
- Once all images are accepted, run `voice`, `render`, then `verify`. Use `--ids` for a selected preview after the image stage. Review the opening, direct cuts, word timing, last syllable, handle and music in actual exports. A grouped voice take uses one shared delivery per narrator. Inspect its boundaries. A production with custom acting or a long-form brief uses separate readings. Honour free-tier restrictions. Stop on a quota or billing issue and report progress without exposing keys.
- Return the verified MP4s in `videos/` and `reels.json` with exactly id, title and description. Distinguish written, illustrated, voiced and rendered totals. Keep the user informed of missing IDs or unresolved quality checks. Publishing to Buffer or uploading to GitHub needs a separate user request.
- For an interrupted production, use the same directory, config, model and selection. Resume from the first incomplete stage. The old `reels.batch` CLI is for previously prepared plans. Never run it over a studio directory.

## Repository changes

Run `python3 -m unittest discover -s tests -v` and `git diff --check`. Stage reusable code, tests and documentation explicitly. Keep tests offline with synthetic fixtures and provider mocks.
