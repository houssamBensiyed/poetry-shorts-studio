# Poetry Shorts Studio

Turn a brief into an illustrated vertical reel with narration, word-by-word captions and optional publishing through Buffer.

## Five poetry reels

[**Download the five reels together with sound** · 720p · 78 seconds · 35.8 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/five-reels.mp4)

[![Opening frames from The Long Way, The Blue Stitch, Two Trees, Warm Windows and The Shell](preview/collection.jpg)](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/five-reels.mp4)

Each individual MP4 plays at 1080 × 1920 and 30 fps, with a young British narrator and an [original piano score](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/examples/audio/an-hour-early.flac). Expand a title below for a silent 15 fps preview.

| Start | Reel | Narrator | MP4 with sound | Script and prompts |
| --- | --- | --- | --- | --- |
| 00:00.0 | The Long Way | Male | [Download · 16.2 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/long-way.mp4) | [Open](examples/prompts/long-way.json) |
| 00:15.4 | The Blue Stitch | Female | [Download · 16.1 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/blue-stitch.mp4) | [Open](examples/prompts/blue-stitch.json) |
| 00:30.9 | Two Trees | Male | [Download · 16.4 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/two-trees.mp4) | [Open](examples/prompts/two-trees.json) |
| 00:46.6 | Warm Windows | Female | [Download · 16.7 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/warm-windows.mp4) | [Open](examples/prompts/warm-windows.json) |
| 01:02.6 | The Shell | Male | [Download · 15.8 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/seashell.mp4) | [Open](examples/prompts/seashell.json) |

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

A daughter remembers why her father always drove her to the station an hour early. The original paintings now accompany her own account, read by the same female narrator as *The Blue Stitch*.

[Download with sound · 1080p · 20.5 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/an-hour-early.mp4) · [Script and reconstructed prompts](examples/prompts/an-hour-early.json)

<details>
<summary>Preview An Hour Early without sound</summary>

![An Hour Early with animated captions](preview/an-hour-early.webp)

</details>

## Agent workflow

Each command runs one stage and returns a JSON result. Footage and voice both read the script. Rendering joins their outputs in scene order. Publishing takes the finished MP4.

## Run a reel

Use Linux or macOS, Python 3.10+, FFmpeg with libass and libx264, ffprobe, and Liberation Mono Bold Italic (Open Sans Bold for the optional pop preset). Run commands from the directory containing `reels/`. Install PocketSphinx for the Gemini voice workflow and set `GEMINI_API_KEY` and `OPENAI_API_KEY` in the environment.

```bash
python3 -m pip install pocketsphinx==5.0.4
python3 -m reels --job jobs/eclipse script --brief "Write a quiet twenty-second poem about a solar eclipse. Use plain spoken English and spell out numbers."
python3 -m reels --job jobs/eclipse footage
python3 -m reels --job jobs/eclipse voice --gemini
python3 -m reels --job jobs/eclipse render --handle @poetryshorts --music examples/audio/an-hour-early.flac
python3 -m reels --job jobs/eclipse publish --organization ORG_ID --channel CHANNEL_ID --instagram-reel --mode draft
```

| Workflow | Inputs and configuration | Output inside the job |
| --- | --- | --- |
| Script | Brief, audience, duration. Set `OPENAI_API_KEY`. Optional `SCRIPT_MODEL`. | `script/script.json` with title, narrator, social caption and ordered scenes containing `voice` and `content`. |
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
| `male` | `en-gb-storyteller-1` | Young Bristol voice, calm and conversational with a hint of a smile |
| `female` | `en-gb-commercial-9` | Young southern English voice, warm and intimate |

The [directions](reels/gemini.py) give ordinary details room to land and ask for a gentle ending. Set `GEMINI_VOICE` or `GEMINI_DIRECTION` to override them. The voice workflow records the selection in `voice/performance.json`. Google applies the billing tier of the key's project.

PocketSphinx uses the English script to locate words in the recording locally. The workflow checks its dictionary before generation. Spell out numbers and use phonetic equivalents for unfamiliar names. Scene boundaries follow the recording. The last caption holds for a second after the final word.

## Bring a different voice API

Use `voice --adapter /absolute/path/to/executable`. The CLI invokes it once per scene. It receives JSON on stdin with `text` and an absolute `output_wav` path. The adapter calls your provider, writes the WAV, and prints JSON of the form below. Supply provider credentials through its environment. Use the original spoken script words, preserving punctuation. If the provider omits word timings, the adapter needs to align the audio before returning.

```json
{"words":[{"text":"Look","start":0.12,"end":0.36},{"text":"closer.","start":0.36,"end":0.8}]}
```

## Sound and transitions

The [piano cue](examples/audio/an-hour-early.flac) was composed for *An Hour Early*. It layers synthesized notes with slightly detuned harmonics and a fading resonance. Pass it to `render --music` or supply another audio file. The renderer loops music as needed, keeps it below the voice and fades it out. Omit the option for narration alone. The demo of *The Long Way* uses an 11% slower reading, aligned after the tempo change.

The renderer joins the voice samples without adding silence between scenes. It centres a six-frame dissolve on each scene boundary and applies the grain and captions over the continuous timeline. Very short shots use a shorter transition. Run `python3 -m unittest discover -s tests` to check casting and render timing offline.

## Captions and film texture

Set `--handle @yourchannel` or `CHANNEL_HANDLE` to show a small bottom-centered credit throughout the reel. Omit both to hide it. The renderer applies moving grain to the artwork before adding the credit and the word-by-word captions. Use `render --captions pop` to show one word at a time in Open Sans Bold.

To layer film texture, run `python3 -m reels --job jobs/eclipse render --film-overlay film.mp4`. The overlay loops continuously across cuts and the voice track supplies the audio. For a black-backed dust or scratch plate, use the default screen blend. For a neutral gray texture use `--overlay-mode softlight`, or use `--overlay-mode alpha` for a transparent clip. Set `--overlay-opacity` between 0 and 1 (default 0.25).

## Refresh the GitHub preview

Copy the completed MP4 to `preview/` and generate its silent animation from the same file. For example, to refresh *An Hour Early* after a new render, run the following commands.

```bash
cp jobs/an-hour-early/render/reel.mp4 preview/an-hour-early.mp4
ffmpeg -i preview/an-hour-early.mp4 -vf 'fps=15,scale=288:512:flags=lanczos' -c:v libwebp_anim -quality 78 -loop 0 -y preview/an-hour-early.webp
```
