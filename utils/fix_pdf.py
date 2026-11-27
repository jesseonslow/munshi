import sys
from pathlib import Path
import pymupdf


def render_ocr_layer_to_visible_pdf(input_pdf_path: str, output_pdf_path: str):
    src_doc = pymupdf.open(input_pdf_path)
    out_doc = pymupdf.open()

    for page_idx, page in enumerate(src_doc):
        # Create a new white page matching the exact source dimensions
        rect = page.rect
        new_page = out_doc.new_page(width=rect.width, height=rect.height)

        # Extract structured text spans with bounding boxes
        page_dict = page.get_text("dict")

        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:  # 0 = text block
                continue

            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span.get("text", "").strip()
                    if not text:
                        continue

                    # Baseline origin coordinate
                    origin = pymupdf.Point(span["origin"])
                    font_size = span.get("size", 10)

                    # Insert visible black text using standard clean fonts
                    new_page.insert_text(
                        origin,
                        span["text"],
                        fontsize=font_size,
                        fontname="helv",
                        color=(0, 0, 0),
                    )

    out_doc.save(output_pdf_path, deflate=True)
    out_doc.close()
    src_doc.close()
    print(f"Synthesised visible PDF saved to: {output_pdf_path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: uv run utils/fix_pdf.py <input.pdf> [output.pdf]")
        sys.exit(1)

    inp = sys.argv[1]
    out = (
        sys.argv[2]
        if len(sys.argv) > 2
        else str(Path(inp).with_stem(f"{Path(inp).stem}_visible"))
    )
    render_ocr_layer_to_visible_pdf(inp, out)