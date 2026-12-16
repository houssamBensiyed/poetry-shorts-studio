# Running the studio from Codex

Use `python3 -m reels.studio` from this checkout for every new production. Read [the production guide](STUDIO.md) first. The current Codex model orchestrates the stages. Delegate every script and scene prompt to GPT-6.3 Astra. If the writer cannot run, surface the error and preserve the checkpoints. Never substitute hand-written scripts, another model, or old artwork to finish the count.

If you are a delegated agent, follow only your assigned role under [.codex/agents](.codex/agents/) and the private request. Do not start a production or spawn another agent.

## Brief and resources

Check the Python environment and dependencies in [Prepare](STUDIO.md#prepare) before running any studio command. Reuse the environment for subsequent commands.

1. Use the user's channel, handle, topic, format, count and duration. If an essential value is missing, ask for it. Convert the requested duration to seconds. Make a separate, fresh private sibling directory for each channel, duration and format. Keep batches for the same handle under a common parent so they share the image history. Start from `examples/channels/reels.json` or `examples/channels/long.json`. Select music, style, narration and shot spacing for this brief. Preserve the approved painting, piano and UK poetry defaults for Lyrune.
2. Set `BATCH` to that directory, save `brief.json`, then run `python3 -m reels.studio "$BATCH" estimate`. Report the image count and flag disk or quota constraints. Respect preview and spending limits. Use the Codex GPT Image tool by default. Enable API image generation only when authorised. Supply credentials through the environment. Keep keys, private media, scripts and prompt queues out of Git.
3. When previous originals are available, index them before this batch's first image with `remember --file /path/to/previous/plates`. Keep the shared fingerprint database. Use one original PNG per requested scene with no writing baked into it.

## One assignment per stage in Codex Web

Run `python3 -m reels.studio "$BATCH" cloud` to find the first unfinished stage. For a preview of just the first N images, use `cloud --limit N` once. The cap is absolute and persists. Raise it only when the user authorises more images. The dispatcher itself makes no provider calls.

1. On `delegate`, start the indicated specialist **once for the whole batch**. Pass only the returned absolute `job` path and role instructions. Wait for that worker to finish all pages. Never spawn per script, prompt, image or page. Do not copy scripts, prompts or artwork into the parent conversation.
2. Start each stage with a fresh context. If named agents are unavailable use `spawn_agent` with `fork_turns="none"` and the matching TOML developer instructions. Both writers and the story reviewer require `model="gpt-6.3-astra"` and `reasoning_effort="low"`. The image agent inherits the current model and uses native GPT Image. Stop if the role, model, shared folder or tool is unavailable.
3. On `rewrite`, resume the script writer for the rejected IDs only, then resume the reviewer. After `stage_complete`, rerun `cloud` to verify the handoff and pass the next job. Stop at the user's requested milestone. If an interruption leaves the same job pending, resume the same agent when available. If the agent is gone, resume that role from its saved job. Never run two workers on the same queue. On a quota or billing issue report the blocker and stop.

| Stage | Single assignment | Handoff |
| --- | --- | --- |
| 1 | [script_writer](.codex/agents/script_writer.toml) | Draft scripts and short story descriptions |
| 1b | [story_reviewer](.codex/agents/story_reviewer.toml) | Compare summaries, then flagged pairs only. Lock approved scripts in `scripted.json` |
| 2 | [prompt_writer](.codex/agents/prompt_writer.toml) | All unique scene descriptions combined with the style in `image-prompts.json` |
| 3 | [image_generator](.codex/agents/image_generator.toml) | All approved PNGs and receipts in `images/` |
| 4 | [gemini_narrator](.codex/agents/gemini_narrator.toml) | Gemini 3.8 Flash TTS and timed tracks under `jobs/*/voice/` |

Only workers use `work-cloud`. Python returns one page after validating the last reply. Default to ten short scripts, then one locked script per prompt page, then one GPT Image request at a time. Do not load an entire season into context. If context is lost, reload the current guide and page. The prompt writer marks dependent shots and Python attaches the verified previous frame. For narration confirm the authorised project tier and supply GEMINI_API_KEY only through the environment. Stop before narration on an image-only request. Keep story review in stage 1 only. Never edit a locked script or add prompt or image review agents. A request for writing only ends after stage 2. On `preview_complete`, show the requested preview and stop. For explicitly authorised API image mode, `api_images` replaces stage 3. Run `images` within the approved budget and check `cloud` again.

## Finish the batch

- On `ready_to_finish` for a full production, run `python3 -m reels.studio "$BATCH" finish` once for rendering and verification. On `complete`, return the existing exports. Respect the user's billing limits. For selected video previews use the separate `voice`, `render` and `verify` commands with the same `--ids` each time. Check the opening, direct cuts, word timing, last syllable, handle and music in sample exports.
- Return the verified MP4s in `videos/` and `reels.json` with exactly id, title and description. Distinguish written, illustrated, voiced and rendered totals. Keep the user informed of missing IDs or unresolved quality checks. Publishing to Buffer or uploading to GitHub needs a separate user request.
- For an interrupted production, use the same directory, config, model and selection. Resume from the first incomplete stage. The old `reels.batch` CLI is for previously prepared plans. Never run it over a studio directory.
- Treat `status` as file counts. Use `verify` for integrity. On a changed input or a legacy export without checksums, preserve the existing files and follow [recovery guidance](STUDIO.md#recover-or-verify-an-existing-production). Resolve missing pronunciations in the private dictionary without editing locked narration.

## Repository changes

Run `python3 -m unittest discover -s tests -v` and `git diff --check`. Stage reusable code, tests and documentation explicitly. Keep tests offline with synthetic fixtures and provider mocks.
