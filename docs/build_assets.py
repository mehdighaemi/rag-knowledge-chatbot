"""Generate architecture diagram (SVG+PNG) and cover PNG with code only.

    python3 docs/build_assets.py

No AI image generation is used; prompt-log.md records the hashes.
"""
import hashlib
import pathlib

from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
BG, INK, MUTED = "#0f172a", "#f8fafc", "#94a3b8"
BOX, ACCENT, WARN, GOOD = "#1e293b", "#38bdf8", "#f59e0b", "#34d399"

# (x, y, w, h, title, subtitle, color)
BOXES = [
    (40, 90, 210, 86, "WhatsApp / Web", "HMAC-signed webhook\nidempotency key", ACCENT),
    (300, 90, 210, 86, "Injection scan", "question + ingest\npoisoned chunk quarantined", WARN),
    (560, 90, 210, 86, "BM25 retrieval", "section chunks\nscore + coverage gates", ACCENT),
    (820, 90, 210, 86, "Draft + grounding", "LLM contract checked\nsentence must be in source", ACCENT),
    (820, 270, 210, 86, "Answer + citations", "extractive sentences\n[Doc — Section] sources", GOOD),
    (560, 270, 210, 86, "Refuse / clarify", "no source, ambiguous,\nout of scope — no guessing", WARN),
    (300, 270, 210, 86, "Human handoff", "ticket + redacted context\nclaim / resolve", WARN),
    (40, 270, 210, 86, "Knowledge base", "6 docs, section chunks\neval: 47 labeled Qs", ACCENT),
]
ARROWS = [((250, 133), (300, 133)), ((510, 133), (560, 133)),
          ((770, 133), (820, 133)), ((925, 176), (925, 270)),
          ((820, 313), (770, 313)), ((560, 313), (510, 313)),
          ((145, 270), (145, 176)), ((665, 270), (665, 176))]


def font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if pathlib.Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw_png(path, width=1070, height=430):
    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)
    d.text((40, 30), "RAG Knowledge Chatbot — architecture (reference implementation)",
           font=font(24, True), fill=INK)
    for (x1, y1), (x2, y2) in ARROWS:
        d.line([x1, y1, x2, y2], fill=MUTED, width=3)
        d.ellipse([x2 - 5, y2 - 5, x2 + 5, y2 + 5], fill=MUTED)
    for x, y, w, h, title, subtitle, color in BOXES:
        d.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=BOX,
                            outline=color, width=3)
        d.text((x + 16, y + 14), title, font=font(18, True), fill=INK)
        for i, line in enumerate(subtitle.split("\n")):
            d.text((x + 16, y + 44 + i * 20), line, font=font(13), fill=MUTED)
    d.text((40, height - 36),
           "n8n orchestrates channel/handoff/alerts · Python service does retrieval + grounding · no live LLM/channel tested",
           font=font(13), fill=MUTED)
    img.save(path)


def draw_svg(path):
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1070" height="430" '
             f'viewBox="0 0 1070 430">',
             f'<rect width="1070" height="430" fill="{BG}"/>',
             f'<text x="40" y="52" font-family="sans-serif" font-size="24" '
             f'font-weight="bold" fill="{INK}">RAG Knowledge Chatbot — '
             f'architecture (reference implementation)</text>']
    for (x1, y1), (x2, y2) in ARROWS:
        parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
                     f'stroke="{MUTED}" stroke-width="3"/>')
        parts.append(f'<circle cx="{x2}" cy="{y2}" r="5" fill="{MUTED}"/>')
    for x, y, w, h, title, subtitle, color in BOXES:
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" '
                     f'fill="{BOX}" stroke="{color}" stroke-width="3"/>')
        parts.append(f'<text x="{x + 16}" y="{y + 34}" font-family="sans-serif" '
                     f'font-size="18" font-weight="bold" fill="{INK}">{title}</text>')
        for i, line in enumerate(subtitle.split("\n")):
            parts.append(f'<text x="{x + 16}" y="{y + 60 + i * 20}" '
                         f'font-family="sans-serif" font-size="13" '
                         f'fill="{MUTED}">{line}</text>')
    parts.append(f'<text x="40" y="406" font-family="sans-serif" font-size="13" '
                 f'fill="{MUTED}">n8n orchestrates channel/handoff/alerts · '
                 f'Python service does retrieval + grounding · no live '
                 f'LLM/channel tested</text></svg>')
    path.write_text("\n".join(parts) + "\n")


def draw_cover(path):
    img = Image.new("RGB", (1200, 630), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1200, 14], fill=ACCENT)
    d.text((70, 90), "RAG Knowledge Chatbot", font=font(64, True), fill=INK)
    d.text((70, 175), "Answers only from your documents — with citations.",
           font=font(32), fill=ACCENT)
    lines = [
        "No source? It refuses and hands off to a human instead of guessing.",
        "Prompt injection in questions and documents is scanned and blocked.",
        "47-question labeled eval harness · 61 local tests · n8n workflows",
        "",
        "Reference implementation — contract-tested locally, not live-tested.",
    ]
    for i, line in enumerate(lines):
        d.text((70, 270 + i * 52), line, font=font(28),
               fill=MUTED if i < 4 else WARN)
    img.save(path)


def main():
    draw_svg(HERE / "architecture.svg")
    draw_png(HERE / "architecture.png")
    draw_cover(HERE / "cover.png")
    for name in ["architecture.svg", "architecture.png", "cover.png"]:
        data = (HERE / name).read_bytes()
        print(name, len(data), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
