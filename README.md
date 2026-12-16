# Poetry Shorts Studio

Produce private batches of vertical reels or landscape videos for a channel and duration you choose. GPT-6.3 Astra writes the scripts and image prompts first. GPT Image illustrates the finished plan. Codex manages the saved images, narration, captions, music and FFmpeg exports.

## Codex Web

Open this repository on `main` in Codex Web. Give Codex one brief for the entire batch.

> Make 270 fifteen-second reels for @Lyrune about small acts of love. Use the approved style and review the scripts for repeated stories. Show the estimate before generation.

[AGENTS.md](AGENTS.md) directs your current model to start each specialist once. The next agent receives a file path to the complete output of the previous stage.

| Agent | Model or tool | Output |
| --- | --- | --- |
| [script_writer](.codex/agents/script_writer.toml) | GPT-6.3 Astra | All scripts, casting, acting notes and metadata |
| [story_reviewer](.codex/agents/story_reviewer.toml) | GPT-6.3 Astra | Checks summaries and compares likely repeats before locking the scripts |
| [prompt_writer](.codex/agents/prompt_writer.toml) | GPT-6.3 Astra | A unique scene description for every locked narration beat |
| [image_generator](.codex/agents/image_generator.toml) | Native GPT Image tool | All unique PNGs and import receipts |
| [gemini_narrator](.codex/agents/gemini_narrator.toml) | Gemini 3.8 Flash TTS | Narration and word alignment |

The [cloud workflow](STUDIO.md#codex-web) keeps the scripts, prompts and artwork in a shared private folder. Python releases the next page only after the current result passes validation. For 270 reels the writer drafts 27 groups of ten. The reviewer compares short descriptions first. Confirmed repeats return to the writer before the script lock. Prompting then proceeds one script at a time, followed by one GPT Image call per shot and Gemini narration. The main model then runs rendering and verification with one `finish` command. The environment must offer GPT-6.3 Astra as a subagent and the native image tool to the image agent.

To try the workflow on a small budget, request two reels and ask Codex to generate just the first image before stopping for review.

## Start a new channel batch

Follow the **[production guide](STUDIO.md)** or give Codex a channel, topic, format, count and duration. Use the [15-second reel example](examples/channels/reels.json) or the [10-minute landscape example](examples/channels/long.json). Both default to 270 videos. Each scene gets a separate image, with duplicate checks across sibling productions of the same channel.

```bash
BATCH="$(mktemp -d ../production-XXXXXXXX)"
cp examples/channels/reels.json "$BATCH/brief.json"
# Set the channel, duration and budget in the copied brief.
python3 -m reels.studio "$BATCH" estimate
```

The estimate makes no AI requests. The [Codex instructions](AGENTS.md) describe how to run the stages, resume a partial batch and keep unreleased work private. A batch never publishes to social media.

## Existing Lyrune projects

Use the following compatibility commands only for older private folders that already contain a `plan.json` with local plates or image API scenes. This older runner accepts reused plates and does not enforce the new writing and image checks. It outputs vertical video at the recorded voice length.

```bash
python3 -m reels.batch "$BATCH" plan
python3 -m reels.batch "$BATCH" all --ids LYR-001 LYR-002
python3 -m reels.batch "$BATCH" all
```

The first command only validates and writes the private job folders and `reels.json`. The next two are generation commands for selected IDs and the whole plan respectively. Substitute IDs from your plan. Run `voice`, `footage` or `render` in place of `all` to run just that step. The default batch handle is `@Lyrune`. Use the same handle for the entire run. Completed stages persist on disk. HTTP 429 stops the run. Resume with the same command when capacity is available. Provider charges depend on the projects configured in your environment.

The catalog includes every planned item with exactly `id`, `title` and `description`. Finished videos appear as `reels/<id>.mp4`. Keep the batch on one filesystem as the video links share storage with job masters. No batch command publishes or pushes files.

### Recording short poems together

When several poems share a delivery, the voice stage can group up to 20 short poems by narrator. This reduces the number of requests. Each group uses one common performance direction with the British voice preset. Pause marks inside each poem still apply. Use the default single recording per poem when individual acting notes are important. Start with a small group and check the recordings before requesting more.

```sh
python3 -m reels.batch "$BATCH" voice --take-size 10
python3 -m reels.batch "$BATCH" footage
python3 -m reels.batch "$BATCH" render
```

Each recording is cached under `$BATCH/takes/` before alignment. Keep the same selection, narrator settings and group size to resume after an interruption. The workflow stops on an HTTP error. The project's billing settings and provider limits still apply.

- To teach the aligner an unfamiliar English word, place its lowercase spelling and space-separated ARPAbet pronunciation in `$BATCH/pronunciations.json`, for example `{"colour": "K AH L ER"}`. Grouped recordings check the vocabulary before sending each request.
- If a boundary is unclear, listen to the saved `take.wav` alongside `request.json` and `alignment.json` in the reported folder. Save a reviewed pause there as `boundaries.json`, for example `{"example-002": [11.25, 12.4]}`. The two times are the end of the preceding poem and the start of the incoming ID, in seconds from the start of the take. Rerun the same voice command. It reuses the recording and writes `checked.json` with the adjusted word times.
- Check each poem against its audio, especially the first and last words. Forced alignment can fit the expected words to an imperfect recording. Completed voice folders are preserved.

## Five poetry reels

[**Download all five reels with sound** · 720p · 103 seconds · 36.3 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/five-reels.mp4)

[![Opening frames from the five stories](preview/collection.jpg)](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/five-reels.mp4)

[**Compare the earlier and revised opening of The Blue Stitch** · 11 seconds · 7.6 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/blue-stitch-comparison.mp4)

The new reading starts at 4.5 seconds. Listen for the pause after “one blue stitch” and watch the grain move across the wall. [See the grain side by side](#captions-and-film-texture).

Each story has its own [piano piece](examples/audio). Use the narration links below to hear the performances on their own.

| Start | Reel | Narration | Piano | 1080p with sound | Script and prompts |
| --- | --- | --- | --- | --- | --- |
| 00:00.0 | The Long Way | [Male · voice only](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/voice/long-way.mp3) | [Rain Waltz](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/rain-waltz.flac) | [MP4 · 32.3 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/long-way.mp4) | [Open](examples/prompts/long-way.json) |
| 00:20.9 | The Blue Stitch | [Female · voice only](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/voice/blue-stitch.mp3) | [Blue Thread](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/blue-thread.flac) | [MP4 · 32.1 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/blue-stitch.mp4) | [Open](examples/prompts/blue-stitch.json) |
| 00:41.7 | Two Trees | [Male · voice only](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/voice/two-trees.mp3) | [August](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/august.flac) | [MP4 · 29.5 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/two-trees.mp4) | [Open](examples/prompts/two-trees.json) |
| 01:00.8 | Warm Windows | [Female · voice only](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/voice/warm-windows.mp3) | [Lamplight](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/lamplight.flac) | [MP4 · 32.5 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/warm-windows.mp4) | [Open](examples/prompts/warm-windows.json) |
| 01:21.9 | The Shell | [Male · voice only](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/voice/seashell.mp3) | [Low Tide](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/low-tide.flac) | [MP4 · 32.4 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/seashell.mp4) | [Open](examples/prompts/seashell.json) |

Gemini recorded *The Blue Stitch*, *Warm Windows* and *An Hour Early* in one take with the same low British alto. Each poem has its own acting notes, pauses and caption timings. The three male readings use the Bristol narrator.

[Voice prompts, timing cues and full female session](examples/performances.json) · [Two Trees, brighter alternate](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/voice/two-trees-alt.mp3)

<details>
<summary>Preview The Long Way without sound</summary>

![The Long Way with animated captions](preview/long-way.webp)

</details>

<details>
<summary>Preview The Blue Stitch without sound</summary>

![The Blue Stitch with animated captions](preview/blue-stitch.webp)

</details>

<details>
<summary>Preview Two Trees without sound</summary>

![Two Trees with animated captions](preview/two-trees.webp)

</details>

<details>
<summary>Preview Warm Windows without sound</summary>

![Warm Windows with animated captions](preview/warm-windows.webp)

</details>

<details>
<summary>Preview The Shell without sound</summary>

![The Shell with animated captions](preview/seashell.webp)

</details>

## An Hour Early

A daughter remembers why her father always drove her to the station an hour early. The original paintings and piano theme accompany the new reading. The daughter pauses before asking for “one more hour of nothing.”

[Download with sound · 1080p · 36.6 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/an-hour-early.mp4) · [Voice only](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/voice/an-hour-early.mp3) · [Script and reconstructed prompts](examples/prompts/an-hour-early.json)

<details>
<summary>Preview An Hour Early without sound</summary>

![An Hour Early with animated captions](preview/an-hour-early.webp)

</details>

## Agent workflow

Each command runs one stage and returns a JSON result. Footage and voice both read the script. Rendering joins their outputs in scene order. Publishing takes the finished MP4.

## Run a reel

Use Linux or macOS, Python 3.10+, FFmpeg with libass and libx264, ffprobe, and Liberation Mono Bold Italic (Open Sans Bold for the optional pop preset). Run commands from the directory containing `reels/`. Sign in to the Codex CLI with access to GPT-6.3 Astra for writing. Set `GEMINI_API_KEY` for speech and `OPENAI_API_KEY` for this single-job image API command.

```bash
python3 -m pip install -r requirements.txt
python3 -m reels --job jobs/eclipse script --brief "Write a quiet twenty-second poem about a solar eclipse. Use plain spoken English and spell out numbers."
python3 -m reels --job jobs/eclipse footage
python3 -m reels --job jobs/eclipse voice --gemini
python3 -m reels --job jobs/eclipse render --handle @poetryshorts
python3 -m reels --job jobs/eclipse publish --organization ORG_ID --channel CHANNEL_ID --instagram-reel --mode draft
```

| Workflow | Inputs and configuration | Output inside the job |
| --- | --- | --- |
| Script | Brief, audience, duration. Codex CLI with `gpt-6.3-astra`. | `script/script.json` with title, narrator, performance direction, piano cue, social caption and ordered scenes containing `voice` and `content`. |
| Footage | Script, style JSON, `OPENAI_API_KEY`. Optional `IMAGE_MODEL`. | `footage/` with a PNG per scene, exact prompts, model and style snapshot. |
| Voice | Use `--gemini` with `GEMINI_API_KEY`. Without a provider flag, set `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` or pass `--adapter`. | `voice/` with audio per scene and a manifest of word text, start and end in seconds relative to that scene. |
| Render | Script, footage, voice and optional music and film overlay. | `render/reel.mp4`, 1080 × 1920 at 30 fps, H.264/AAC, with burned-in captions. |
| Publish | MP4, social caption, `BUFFER_API_KEY`, organization and channel IDs. Single-file uploads up to 100 MiB. | Buffer draft by default. Use `--mode queue` for the channel’s next queue slot. A local receipt records the post ID. |

For Buffer, use a token with asset and post write access. Supply `--instagram-reel` for an Instagram Reel. Each publish invocation targets one connected channel. A repeated invocation for the same video and channel returns its existing post receipt, including its original mode. To queue an existing draft, use Buffer. An interrupted submission leaves a receipt for reconciliation before a retry. [Buffer media uploads](https://developers.buffer.com/guides/hosting-media) · [Video posts](https://developers.buffer.com/examples/create-video-post)

The CLI serializes operations within a job. Completed stages persist. Failed generation can be retried, with possible provider charges for repeated requests. Use a fresh job for revisions and copy in any completed upstream stages you want to reuse.

## Reuse the artwork prompts

The [prompt archive](examples/prompts) includes the scripts, narration choices and full illustration prompts. The six prompts for *An Hour Early* combine its saved scene descriptions with the [approved template](examples/reel/style.json). The five newer stories each used two requests for pairs of adjacent shots. Each request uses the same [painted reference](examples/reel/lighting.jpg) and gives the left and right halves separate scene descriptions.

To reuse a story, copy its JSON file into a new job as `script/script.json`. Run the footage and voice stages. The footage CLI makes one vertical image per scene, filling only `{{CONTENT}}` from the script. The archived `image_prompts` field preserves the prompts for review. Keep lettering, grain and the placeholder handle `@poetryshorts` in the render stage.

## Calibrate a footage style

The default `examples/reel/style.json` pairs a fixed prompt with a painted reference for the color palette, soft edges and brushwork. Keep lighting.jpg beside the JSON. The images/edits request uses it for every scene. Supply subject, gesture, framing and the entire background in the content slot. Check for stray lettering and borrowed scenery before rendering. See `examples/reel/scenes.json` for scene examples. See [the station illustration](examples/reel/station.png) for the result before captions.

1. Take several frames with different subjects, excluding overlays where possible. Describe the repeated properties of the medium, line or surface texture, palette, lighting, contrast, framing and perspective.
2. Put those properties in the template. Keep a single literal `{{CONTENT}}` slot for the subject, action and setting. Keep subject-specific nouns out of the fixed style text.
3. Generate a candidate against a reference scene. Each invocation saves a new sample directory with its PNG and exact prompt.

   ```bash
   python3 -m reels --job jobs/calibration sample --content "A cyclist waits at an empty intersection in the rain"
   ```

4. Compare candidate and reference side by side. Record concrete differences, change the fixed style description, then rerun the identical content. Repeat until the reviewer accepts the match. Check at least two different subjects with the same template to catch style drift.
5. Give the accepted template to the footage workflow. The template remains identical across scene requests. The image model can still vary its output.

## Gemini narration

`voice --gemini` sends the script in a single reading to `gemini-3.8-flash-tts`. The script stage casts a female narrator for a female protagonist and a male narrator otherwise. An explicit choice in the brief takes precedence. Older scripts without a `narrator` field default to `male`.

| Script narrator | Gemini voice | Performance |
| --- | --- | --- |
| `male` | `en-gb-concierge-1` | Low, resonant Bristol voice, connected phrases and gently falling line endings |
| `female` | `en-gb-tutor-12` | Warm Winchester alto, slow connected phrases and a quiet fall in pitch |

The [voice workflow](reels/gemini.py) combines a fixed reading style with each script’s `performance_direction`. Use that field for acting notes. In *Two Trees*, the speaker’s fondness for the mismatched mugs gives way to the realisation that his childhood is over. The voice stage sends those notes as metadata and stores the voice, direction and marked transcript in `voice/performance.json`.

For a beat within a sentence, use `speech_pauses` in the scene. Quote a unique phrase exactly, including its punctuation. Use `short` to separate images and `linger` to let a thought hang. Leave the last word unmarked. The renderer uses the original words for captions. For example, this scene has two distinct beats.

```json
{
  "voice": "We divided the books, the records, even the mugs.",
  "content": "Two brothers packing a case of books and cups.",
  "speech_pauses": {"the books,": "short", "the records,": "short"}
}
```

The voice direction lets everyday details flow and asks the narrator to hesitate at the emotional turn. After alignment, the Gemini stage trims excess quiet in the early phrases and leaves a longer rest before the last line. It preserves spoken samples, then updates the word times. The female preset keeps the recording at its natural pitch. In *Warm Windows*, the narrator lets “this time” hang before the relief of “it was me”. The male preset also reduces bass from the close microphone and brings out consonants. Set `GEMINI_VOICE` or `GEMINI_DIRECTION` to override the default voice or full direction. Google applies the billing tier of the key’s project.

PocketSphinx uses the English script to locate words in the recording locally. The workflow checks its dictionary before generation. Spell out numbers and use phonetic equivalents for unfamiliar names. Scene boundaries follow the recording. The last caption holds for a second after the final word.

## Bring a different voice API

Use `voice --adapter /absolute/path/to/executable`. The CLI invokes it once per scene. It receives JSON on stdin with `text` and an absolute `output_wav` path. The adapter calls your provider, writes the WAV, and prints JSON of the form below. Supply provider credentials through its environment. Use the original spoken script words, preserving punctuation. If the provider omits word timings, the adapter needs to align the audio before returning.

```json
{"words":[{"text":"Look","start":0.12,"end":0.36},{"text":"closer.","start":0.36,"end":0.8}]}
```

## Sound and transitions

[Hear the six piano themes in 42 seconds](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/sampler.mp3) · [Download the individual FLAC tracks and see the scores](examples/audio)

The script chooses a `piano_cue` from the library by mood. Pass `--exclude-cue` once per previously used ID to the script stage to avoid repeats within a batch. For library cues the renderer fits the chord changes to the recorded phrases, lets the piano answer in the longer rests, and resolves near the last word. The individual notes keep their original pitch and decay. Custom audio files loop as needed. Override it with `render --music august`, supply a path to an audio file or use `render --music none` to mute the music.

The renderer joins the voice samples without adding silence between scenes. Every painting cuts directly to the next at the nearest video frame. Grain and word captions continue on the same timeline. Run `python3 -m unittest discover -s tests` to check casting, timing and grain motion after downscaling to phone size.

## Captions and film texture

The same shot from *The Long Way* plays twice side by side. The earlier export is on the left and the current export is on the right. Watch the sky above the roofs.

![Animated comparison of the old and new grain](preview/grain.webp)

[See the same change at full resolution](preview/grain.png)

The renderer adds fine paper texture at 1080 × 1920. It generates a separate monochrome grain layer at 432 × 768, scales and sharpens that layer, then blends it into the painting. Each grain pattern lasts two frames so it survives the 15 fps silent previews. The video runs at 30 fps with a new keyframe at each cut.

Set `--handle @yourchannel` or `CHANNEL_HANDLE` to show a small bottom-centered credit throughout the reel. Omit both to hide it. The renderer applies moving grain to the artwork before adding the credit and the word-by-word captions. Use `render --captions pop` to show one word at a time in Open Sans Bold.

To layer film texture, run `python3 -m reels --job jobs/eclipse render --film-overlay film.mp4`. The overlay loops continuously across cuts and the voice track supplies the audio. For a black-backed dust or scratch plate, use the default screen blend. For a neutral gray texture use `--overlay-mode softlight`, or use `--overlay-mode alpha` for a transparent clip. Set `--overlay-opacity` between 0 and 1 (default 0.25).

## Refresh the GitHub preview

Copy the completed MP4 to `preview/` and generate its silent animation from the same file. For example, to refresh *An Hour Early* after a new render, run the following commands.

```bash
cp jobs/an-hour-early/render/reel.mp4 preview/an-hour-early.mp4
ffmpeg -i preview/an-hour-early.mp4 -vf 'fps=15,scale=324:576:flags=lanczos' -c:v libwebp_anim -quality 64 -loop 0 -y preview/an-hour-early.webp
```
