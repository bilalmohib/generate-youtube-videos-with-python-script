Master Plan — Urdu Story Video Factory

Goal: feed in a written Urdu story, get out a finished 1080p narrated video (AI backgrounds + Urdu voiceover + slow motion + captions + music) — at essentially zero cost.

The pipeline (5 stages)

Every story flows through the same five stages, each handled by a free tool:

Segment — the story is split into short scenes, and each scene gets a cinematic English image prompt. → free LLM (Pollinations text API).
Illustrate — one AI background image per scene. → Pollinations image API, flux model, free, no key.
Narrate — each scene's Urdu text becomes a voiceover clip. → edge-tts, voices ur-PK-UzmaNeural (female) / ur-PK-AsadNeural (male), free.
Animate + caption — slow Ken-Burns zoom on each image, burned-in Urdu subtitle, timed to the voice. → ffmpeg.
Assemble — stitch all scenes, mix background music under the narration, export final MP4. → ffmpeg.
Cost

Zero on the default setup. Pollinations, edge-tts, ffmpeg, and (if used) self-hosted n8n are all free with no API keys. The only place spending ever helps is the voice — a few dollars of ElevenLabs later if you want studio-grade emotion — but it's fully optional.

Two ways to run it (same engine underneath)
Python route (simplest): one script, make_video.py. Install ffmpeg + edge-tts once, run python3 make_video.py story.txt, get the MP4. Best for you personally cranking out videos.
n8n route (automation): the Docker + n8n-workflow.json setup. Same pipeline as a visual workflow you can trigger, schedule, or hook to a Google Sheet / form. Best when you want it hands-off or producing in batches.

Both are already built, and the fragile part (the ffmpeg assembly) is tested and verified working.

Rollout plan
Phase 1 — Prove it: run the included sample-story.txt through make_video.py, confirm images + Urdu voice + captions come out right on your machine. Lock in the voice and caption font you like.
Phase 2 — Produce: feed your real stories, tune scene length and speaking rate, add a background music track.
Phase 3 — Polish: intro title card + outro, channel-consistent look, optional character consistency via fixed image seeds.
Phase 4 — Scale: move to the n8n route, queue many stories from a spreadsheet, and schedule automatic renders.