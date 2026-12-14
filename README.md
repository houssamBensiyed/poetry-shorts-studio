# Poetry Shorts Studio

Turn a brief into an illustrated vertical reel with narration, word-by-word captions and optional publishing through Buffer.

## An Hour Early

A daughter remembers why her father always drove her to the station an hour early.

[Download the 1080p MP4 with narration and piano · 33.5 MB](https://github.com/houssamBensiyed/poetry-shorts-studio/raw/refs/heads/main/preview/an-hour-early.mp4) · [Open the silent preview](preview/an-hour-early.gif)

![An Hour Early, a 23-second illustrated story about a father and daughter at a railway station](preview/an-hour-early.gif)

The preview loops through all six scenes. The MP4 includes synthetic narration, an original score and subtle moving grain.

## Agent workflow

Each command runs one stage and returns a JSON result. Footage and voice both read the script. Rendering joins their outputs in scene order. Publishing takes the finished MP4.

## Run a reel

Use Linux or macOS, Python 3.10+, FFmpeg with libass and libx264, ffprobe, and URW Bookman Light Italic (Open Sans Bold for the optional pop preset). Run commands from the directory containing `reels/`. The CLI uses the Python standard library.

```bash
python3 -m reels --job jobs/eclipse script --brief "Explain a solar eclipse to teens in 20 seconds. End with the corona."
python3 -m reels --job jobs/eclipse footage
python3 -m reels --job jobs/eclipse voice
python3 -m reels --job jobs/eclipse render
python3 -m reels --job jobs/eclipse publish --organization ORG_ID --channel CHANNEL_ID --instagram-reel --mode draft
```

| Workflow | Inputs and configuration | Output inside the job |
| --- | --- | --- |
| Script | Brief, audience, duration. Set `OPENAI_API_KEY`. Optional `SCRIPT_MODEL`. | `script/script.json` with title, social caption and ordered scenes containing `voice` and `content`. |
| Footage | Script, style JSON, `OPENAI_API_KEY`. Optional `IMAGE_MODEL`. | `footage/` with a PNG per scene, exact prompts, model and style snapshot. |
| Voice | Script, `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`. Optional `VOICE_MODEL`. Or supply a custom adapter. | `voice/` with audio per scene and a manifest of word text, start and end in seconds relative to that scene. |
| Render | Script, footage and voice manifests. | `render/reel.mp4`, 1080 × 1920 at 30 fps, H.264/AAC, with burned-in captions. |
| Publish | MP4, social caption, `BUFFER_API_KEY`, organization and channel IDs. Single-file uploads up to 100 MiB. | Buffer draft by default. Use `--mode queue` for the channel’s next queue slot. A local receipt records the post ID. |

For Buffer, use a token with asset and post write access. Supply `--instagram-reel` for an Instagram Reel. Each publish invocation targets one connected channel. A repeated invocation for the same video and channel returns its existing post receipt, including its original mode. To queue an existing draft, use Buffer. An interrupted submission leaves a receipt for reconciliation before a retry. [Buffer media uploads](https://developers.buffer.com/guides/hosting-media) · [Video posts](https://developers.buffer.com/examples/create-video-post)

The CLI serializes operations within a job. Completed stages persist. Failed generation can be retried, with possible provider charges for repeated requests. Use a fresh job for revisions and copy in any completed upstream stages you want to reuse.

## Calibrate a footage style

The default `examples/reel/style.json` pairs a fixed prompt with a clean lighting reference. Keep lighting.jpg beside the JSON. The images/edits request uses it for every scene. Supply subject, gesture, framing and the entire background in the content slot. Check for stray lettering and borrowed scenery before rendering. See `examples/reel/scenes.json` for scene examples. See [the station illustration](examples/reel/station.png) for the result before captions.

1. Take several frames with different subjects, excluding overlays where possible. Describe the repeated properties of the medium, line or surface texture, palette, lighting, contrast, framing and perspective.
2. Put those properties in the template. Keep a single literal `{{CONTENT}}` slot for the subject, action and setting. Keep subject-specific nouns out of the fixed style text.
3. Generate a candidate against a reference scene. Each invocation saves a new sample directory with its PNG and exact prompt.

   ```bash
   python3 -m reels --job jobs/calibration sample --content "A cyclist waits at an empty intersection in the rain"
   ```

4. Compare candidate and reference side by side. Record concrete differences, change the fixed style description, then rerun the identical content. Repeat until the reviewer accepts the match. Check at least two different subjects with the same template to catch style drift.
5. Give the accepted template to the footage workflow. The template remains identical across scene requests. The image model can still vary its output.

## Bring a different voice API

Use `voice --adapter /absolute/path/to/executable`. The CLI invokes it once per scene. It receives JSON on stdin with `text` and an absolute `output_wav` path. The adapter calls your provider, writes the WAV, and prints JSON of the form below. Supply provider credentials through its environment. Use the original spoken script words, preserving punctuation. If the provider omits word timings, the adapter needs to align the audio before returning.

```json
{"words":[{"text":"Look","start":0.12,"end":0.36},{"text":"closer.","start":0.36,"end":0.8}]}
```

## Captions and film texture

The default renderer adds a light layer of animated luminance grain, then reveals each word at its final position as the narrator speaks. Use `render --captions pop` to show one word at a time in Open Sans Bold.

To layer film texture, run `python3 -m reels --job jobs/eclipse render --film-overlay film.mp4`. The overlay loops continuously across cuts and the voice track supplies the audio. For a black-backed dust or scratch plate, use the default screen blend. For a neutral gray texture use `--overlay-mode softlight`, or use `--overlay-mode alpha` for a transparent clip. Set `--overlay-opacity` between 0 and 1 (default 0.25).
