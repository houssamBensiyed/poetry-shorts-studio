# Channel productions

Tell Codex the channel, subject, number of videos, format, duration and any creative or spending limits. For example, ask it to “Make 270 fifteen-second poetry reels for @Lyrune. Use a fresh illustration for each beat and the approved studio style.” For a second channel, try “Plan 270 ten-minute landscape videos for @FieldNotes about observable changes in nature. Use daylight photography, a clear British narrator and no music. Estimate the work before generation.”

Create one private production per format and duration. The examples below are editable starting points. A production only spends provider quota when generation stages are invoked. No stage publishes media.

| Example brief | Each video | Output | Script calls¹ | Prompt calls¹ | New images |
| --- | --- | --- | ---: | ---: | ---: |
| [270 reels](examples/channels/reels.json) | 15 seconds, 4 shots | 1080 × 1920 | 30 | 30 | 1,080 |
| [270 long videos](examples/channels/long.json) | 10 minutes, 40 shots | 1920 × 1080 | 270 | 270 | 10,800 |

¹ Estimates exclude retries. The second example is 45 hours of video. Allow about **125 GB for MP4s alone** at the configured bitrate cap, plus images, recordings and working space. Use a large volume or several smaller productions with distinct ID prefixes. Keeping those productions under the same parent preserves the channel's duplicate checks. The minimum image count is one per scene. Doubling the second example's shot spacing to 30 seconds cuts that count to 5,400.

## Prepare

Use Python 3.10+, FFmpeg with libass and libx264, ffprobe and Liberation Mono Bold Italic. The optional pop caption style uses Open Sans Bold. Work from this checkout. The Gemini path uses English alignment. Supply a Gemini project with the required billing tier and access to Gemini 3.8 Flash TTS for narration. The provider controls billing and model availability.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
BATCH="$(mktemp -d ../production-XXXXXXXX)"
cp examples/channels/reels.json "$BATCH/brief.json"
# Edit brief.json before the first write.
python3 -m reels.studio "$BATCH" estimate
```

Reuse the virtual environment once installed. In a fresh shell, activate it again and restore the absolute `BATCH` path. The estimate reads the brief locally. It includes writer requests, image slots, total duration, free disk space and approximate video storage at the rate cap. Record the actual batch path for resuming. A new batch defaults to 270 items. Set `count` to 1 or 2 for an inexpensive test. A cloud workspace can run out of disk or expire. Keep private checkpoints on persistent storage before moving to another workspace.

| Setting | Meaning |
| --- | --- |
| `channel`, `handle`, `brief` | Required channel identity, bottom credit and editorial direction. Include the intended audience, topic constraints and supplied facts. |
| `format`, `duration_seconds` | Required `reel` or `long`, and a whole number of seconds from 3 upwards. Use two briefs to request both. |
| `prefix`, `count` | Stable output IDs and number of episodes. Use a new prefix for a new season. |
| `shot_seconds` | Target spacing. The shot count is duration divided by spacing, rounded up. Actual cuts follow the voice. Defaults are 4 for reels and 12 for landscape. |
| `words_per_minute`, `writer_group` | Target speech pace and maximum episodes per Astra call. The planner reduces group size as episodes grow. Very long episodes get an outline and separately saved sections. |
| `style` | `studio` uses the approved painted reference. Alternatively give an object with a `template`, one `{{CONTENT}}` slot, optional `{{ASPECT}}` and optional `references` array of JPEG filenames beside the brief. See the landscape example. |
| `image_source`, `quality` | `codex` uses GPT Image through the image agent. `api` uses the GPT Image 1.5 API with `low`, `medium` or `high` quality. The API defaults to low. Tool settings depend on the available Codex image tool. |
| `take_size`, `voice_direction` | Default 1 for separate acting notes. For poetry with a shared delivery, group 2–20 readings per narrator within 300 seconds of target duration. Use 1 for long videos and custom voice direction. |
| `music`, `captions` | Choose `auto` or `none` and `reference` or `pop`. Short scores follow narration. Longer videos loop the selected track with a final fade. |

## Write the entire batch

### Codex Web

The active model runs the following command from the checkout. The user can request the production in ordinary language.

```bash
python3 -m reels.studio "$BATCH" write-cloud
```

On `waiting_for_astra`, read the returned `agent` name and follow [AGENTS.md](AGENTS.md). The command prepares the request. Codex performs the delegation.

1. [script_writer](.codex/agents/script_writer.toml) writes the narration and metadata for the entire batch. Each scene contains only a `voice` line. The studio checks the words, titles and casting, then records the script hashes in `scripted.json`.
2. [prompt_writer](.codex/agents/prompt_writer.toml) receives narration beats with stable shot IDs. It returns just an ID and `content` for each. The studio checks the IDs and rejects duplicate descriptions, then inserts each accepted description into the fixed style template. A retry requests only outstanding work.

Each request has its own private `astra/<hash>/request.json` containing a prompt and JSON schema. Only the delegated writer should save `answer.json` beside it. Run `write-cloud` again to validate and advance. The same command resumes after interruptions and leaves completed scripts and long-form sections in place. The model selection comes from Codex. An answer file alone cannot authenticate its author.

Use `status` for separate `scripts`, `prompts` and `images` counts. For a writing-only test, stop when the command returns `"writing_complete": true`. For production, start `images-cloud` after that point. A missing model or a missing shared folder blocks cloud writing. No additional Codex login or OpenAI API key is needed for this route.

### Standalone CLI

For a shell-driven production, use an authenticated Codex CLI with access to `gpt-6.3-astra`.

```bash
codex login status
python3 -m reels.studio "$BATCH" write
python3 -m reels.studio "$BATCH" status
```

This starts short-lived, read-only Codex sessions pinned to GPT-6.3 Astra. Use `write --limit 1` to bound one invocation to a single writer call. Rerun without the limit to finish.

### Shared checks

Both routes save scripts under `scripts/`, visual descriptions under `visuals/` and merged episodes under `writing/`. A completed production plan contains optional `outlines/`, `plan.json`, `image-prompts.json`, `written.json` and the posting metadata in `reels.json`. Freeze the brief, references and repository path after starting. Keep new revisions in fresh directories. Verify factual claims against sources before generating art.

## Generate separate images

For a previous generation outside this workflow, optionally index a directory of originals before the first image. This is local and reads PNGs and JPEGs recursively.

```bash
python3 -m reels.studio "$BATCH" remember --file /path/to/older/illustrations
```

For the default Codex route, the orchestrator requests one to four pending shots at a time.

```bash
python3 -m reels.studio "$BATCH" images-cloud --limit 1
```

On `waiting_for_gpt_image`, delegate the returned `request` path to [image_generator](.codex/agents/image_generator.toml). The worker inherits the current Codex model and uses the GPT Image tool to generate each shot. It inspects the references, uses the saved prompts verbatim and runs `accept-image` for each PNG. Wait for the worker to finish. Review the results, then repeat until the preview limit or `images_complete`. A missing image tool stops this route. Never automatically switch to a paid API.

For manual inspection or recovery, these commands show the same pending shots and import one result. Replace the sample ID and path with the actual result.

```bash
python3 -m reels.studio "$BATCH" next-images --limit 4
python3 -m reels.studio "$BATCH" accept-image --shot REEL-001-0001 --file /path/to/result.png
```

For authorised API production, set `image_source` to `api` before writing and supply `OPENAI_API_KEY` through the environment. Use `images --limit 4` for at most four new image requests, then `images` to finish. Already accepted shots are skipped.

The studio saves individual PNGs and matching prompt receipts under `images/<video-id>/`. It compares file and pixel hashes, then checks perceptual hashes of normal and mirrored compositions. It rejects a match within five bits of the 63-bit fingerprint. A shared `.studio-*.sqlite3` file beside sibling batches records fingerprints by channel handle. Keep it with the private batches. On a rejected result, regenerate only the pending shot. Neither a renamed file nor a deliberate horizontal flip is a new scene. Similar subjects can evade the test, and distinct images can occasionally match. Review the artwork. No automated check can guarantee platform reach or monetisation.

## Finish in the workspace

Supply `GEMINI_API_KEY` through the environment. Gemini readings longer than 300 words are split at scene boundaries. Raw recordings are cached before alignment. Put extra PocketSphinx pronunciations in `pronunciations.json` in the private production directory. The original audio and images are retained for recovery.

```bash
python3 -m reels.studio "$BATCH" voice
python3 -m reels.studio "$BATCH" render
python3 -m reels.studio "$BATCH" verify
```

After the image queue is complete, use `--ids REEL-001 REEL-002` on these commands for selected items. Keep the same selection when resuming grouped readings. For authorised unattended runs, `python3 -m reels.studio "$BATCH" run` proceeds in the same order. In Codex image mode it returns the next pending tool request and waits for imports on subsequent invocations. In API mode it requests every missing image. Use explicit stages for a limited run.

FFmpeg assembles one continuous narration, adjusts tempo without pitch shifting, and moves word timings and direct cuts together. If a recording needs a tempo factor outside 0.70–1.40, rendering stops to protect intelligibility. Check the recording and word counts. To replace a failed reading, move that item's voice folder and cached take aside before requesting a new reading. Recheck the delivery and last word. A fresh brief with adjusted speech pace is appropriate for a persistent mismatch.

The studio links source files instead of duplicating them. Keep the batch on one filesystem with hard-link support. Each finished `videos/<id>.mp4` must pass the H.264/AAC, geometry, duration and frame-count checks. `verify` checks images and encoded streams again. The array in `reels.json` has exactly `id`, `title` and `description` per item, with at most five hashtags. It covers all planned items, so use `status` and `verify` to confirm delivery.
