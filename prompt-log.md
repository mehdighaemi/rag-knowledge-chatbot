# Prompt log — RAG Knowledge Chatbot

No AI image, video, or TTS generation was used in this project. The
architecture diagram and cover were generated with code
(`docs/build_assets.py`, Python + Pillow; SVG written directly).

| Output | Tool | Dimensions | SHA-256 |
|---|---|---|---|
| `docs/architecture.svg` | `docs/build_assets.py` (code) | 1070×430 | `0b6423d16e267c6dc9435557d69af92f1a2c82c318610e6ad496d3be5b471bed` |
| `docs/architecture.png` | `docs/build_assets.py` (Pillow) | 1070×430 | `7d48e21e1cda931eec3e1560b9df327a259a17aa2355a79819d99e4faaeffb48` |
| `docs/cover.png` | `docs/build_assets.py` (Pillow) | 1200×630 | `b666ef62b3a9dd13d8c4bc74f2afa02460dcc5230faa88faa80c4bf674377928` |

- Exact prompt: NOT APPLICABLE — no generation model was called.
- Negative prompt / seed / model settings: NOT APPLICABLE.
- Input/reference files: none; layout and text are defined in
  `docs/build_assets.py` (BOXES/ARROWS constants).
- Regeneration: `python3 docs/build_assets.py` prints fresh hashes; if they
  differ from this table, the script changed and this log must be updated in
  the same commit.

The only "prompt" in the product is the LLM system prompt in
`app/chatbot.py`, documented verbatim in `docs/prompts.md`. The LLM is a
deterministic local mock; no live model was called.

## Regeneration 2026-12-25 (GitHub day-2 wording audit)
- Reason: replace over-apologetic "spec sample / mock-proven" asset wording
  with "reference implementation / contract-tested"; evidence status unchanged
  (still not live-tested, stated in README).
- Tool: Python + Pillow via `docs/build_assets.py`; prompt / negative prompt /
  seed / model: NOT APPLICABLE (code-drawn, no generation).
- Outputs: architecture.svg 5000 B sha256 0faf7972bdae5a34cc4e5fb1489eb5b422d13ada0c1104460e8be8e844b711e2;
  architecture.png 41873 B sha256 2fcd48adce0e672ceb3845cf20b50d5c4bd44466e099a0c415bb15710ee8f268;
  cover.png 51610 B sha256 87caea7508a570bfb5fcdc8ca48d145749fc8200e91aa672a27a796c729926c7.
