#!/usr/bin/env python3
"""
repair_and_dewikify.py

Repairs damaged links and strips erroneous wikification inside:
- ## Contents
- ## MBRAS Sources
- ## References

Handles:
1. Nested links in slugs: [Title](./slug-[word](./word.md).md)
2. Severed link artifacts: Text.md)
3. Partial/isolated links in ## Contents (e.g. Hikayat [Ahmad](./ahmad.md) Muhammad, [Index](./index.md))
4. Stray concept links in ## MBRAS Sources and ## References.
"""

from __future__ import annotations

import argparse
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any
import yaml

TARGET_SECTIONS = ("## MBRAS Sources", "## References", "## Contents")

VALID_TARGET_TYPES = {
    "publication",
    "article",
    "monograph",
    "reprint_volume",
    "journal_issue",
    "issue",
    "person",
    "author",
}


def read_frontmatter(path: Path) -> tuple[dict[str, Any], str]:
    content = path.read_text(encoding="utf-8")
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            try:
                fm = yaml.safe_load(parts[1]) or {}
                return fm, parts[2]
            except Exception:
                pass
    return {}, content


def write_file_atomic(file_path: Path, frontmatter: dict[str, Any], body: str) -> None:
    dumped_yaml = yaml.dump(
        frontmatter,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).strip()

    body_clean = body.lstrip("\r\n")
    serialized = f"---\n{dumped_yaml}\n---\n\n{body_clean}" if body_clean else f"---\n{dumped_yaml}\n---\n"

    with tempfile.NamedTemporaryFile("w", dir=file_path.parent, delete=False, encoding="utf-8") as tf:
        tf.write(serialized)
        temp_name = tf.name

    os.replace(temp_name, file_path)


def index_wiki_entities(wiki_dir: Path) -> dict[str, str]:
    """Indexes all wiki files to categorize them as 'legitimate_ref' or 'concept'."""
    registry = {}
    for md_path in wiki_dir.glob("*.md"):
        slug = md_path.stem
        fm, _ = read_frontmatter(md_path)
        doc_type = str(fm.get("type", "")).lower()
        is_contributor = fm.get("is_contributor", False)

        # Explicitly guard against generic pages being classified as legitimate citation targets
        if slug in {"index", "bibliography", "contents", "preface", "appendix"}:
            registry[slug] = "concept"
        elif is_contributor or doc_type in VALID_TARGET_TYPES:
            registry[slug] = "legitimate_ref"
        else:
            registry[slug] = "concept"
    return registry


def fix_nested_and_severed_links(text: str) -> str:
    """
    Repairs nested links where wikify inserted an inner link into an outer link's URL.
    Example:
      [Achin piracy](./achin-[piracy](./piracy.md).md) -> [Achin piracy](./achin-piracy.md)
    And cleans up severed dangling endings like:
      The Malay Language and Literature.md) -> The Malay Language and Literature
    """
    # 1. Un-nest inner link inside outer link target: [Text](url-[inner](...).md)
    nested_url_pattern = re.compile(
        r"\[(?P<outer_text>[^\]]+)\]\((?P<pre_url>[^\s\)]*?)\[(?P<inner_text>[^\]]+)\]\([^)]+\)(?P<post_url>[^\s\)]*?)\)"
    )
    while nested_url_pattern.search(text):
        text = nested_url_pattern.sub(
            r"[\g<outer_text>](\g<pre_url>\g<inner_text>\g<post_url>)", text
        )

    # 2. Fix cases where outer anchor was severed, leaving ".md)" at end of plain text line:
    # e.g., "1. The Malay Language and Literature.md)" -> "1. The Malay Language and Literature"
    text = re.sub(r"(?m)(^[\s\d\.\-\*]+[^\[\]\(\)\n]+?)\.md\)\s*$", r"\1", text)

    return text


def clean_contents_section(text: str) -> str:
    """
    Specialized cleaner for ## Contents.
    Only preserve links if the entire item is an article link (e.g. `* [Title](./slug.md)`).
    Strips inline links that were injected onto individual words inside chapter titles.
    """
    lines = text.splitlines(keepends=True)
    cleaned_lines = []

    for line in lines:
        stripped = line.strip()

        # If the line is an authentic Table of Contents link:
        # e.g., "* [Chapter Title](./slug.md)" or "1. [Chapter Title](./slug.md) — Author"
        is_canonical_entry = bool(
            re.match(r"^[\s\d\.\-\*]+\s*\[[^\]]+\]\(\.?/[^)]+?\.md\)(?:\s*—.*|\s*\(pp\..*)?$", stripped)
        )

        if is_canonical_entry:
            # Leave legitimate TOC link intact
            cleaned_lines.append(line)
        else:
            # Strip any partial words that got linked in this line:
            # e.g. "Hikayat [Ahmad](./ahmad.md) Muhammad" -> "Hikayat Ahmad Muhammad"
            # e.g. "- [Index](./index.md)" -> "- Index"
            cleaned_line = re.sub(r"\[(?P<anchor>[^\]]+)\]\(\.?/[^)]+?\.md\)", r"\g<anchor>", line)
            cleaned_lines.append(cleaned_line)

    return "".join(cleaned_lines)


def clean_sources_and_references(text: str, entity_registry: dict[str, str]) -> str:
    """
    Cleans ## MBRAS Sources and ## References.
    Preserves links to legitimate publications and authors, but strips links to concepts.
    """
    link_pattern = re.compile(r"\[(?P<text>[^\]]+)\]\(\.?/?(?P<slug>[^)]+?)\.md\)")

    def _replace_link(match: re.Match) -> str:
        anchor_text = match.group("text")
        slug = match.group("slug")

        # Keep if target is an author or publication stub
        if entity_registry.get(slug) == "legitimate_ref":
            return match.group(0)

        # Otherwise strip link syntax
        return anchor_text

    return link_pattern.sub(_replace_link, text)


def process_markdown_body(
    body: str,
    entity_registry: dict[str, str],
) -> tuple[str, bool]:
    # First repair any syntax deformities (nested links and trailing .md) artifacts)
    repaired_body = fix_nested_and_severed_links(body)

    lines = repaired_body.splitlines(keepends=True)
    new_lines = []
    current_target_sec: str | None = None
    current_buffer: list[str] = []

    def flush_buffer():
        if not current_buffer:
            return
        buf_str = "".join(current_buffer)
        if current_target_sec == "## Contents":
            cleaned = clean_contents_section(buf_str)
            new_lines.append(cleaned)
        elif current_target_sec in ("## MBRAS Sources", "## References"):
            cleaned = clean_sources_and_references(buf_str, entity_registry)
            new_lines.append(cleaned)
        else:
            new_lines.append(buf_str)
        current_buffer.clear()

    for line in lines:
        stripped = line.strip()

        # Check for section boundaries
        if stripped.startswith("## ") and not stripped.startswith("###"):
            flush_buffer()
            current_target_sec = None
            for sec in TARGET_SECTIONS:
                if stripped.startswith(sec):
                    current_target_sec = sec
                    break

        current_buffer.append(line)

    flush_buffer()
    final_body = "".join(new_lines)
    changed = final_body != body
    return final_body, changed


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scrub erroneous wikification and repair damaged links in Contents, Sources, and References."
    )
    parser.add_argument(
        "--wiki-dir",
        type=Path,
        default=Path("wiki"),
        help="Path to the flat wiki directory.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Apply modifications in-place to markdown files on disk.",
    )
    args = parser.parse_args()

    wiki_dir = args.wiki_dir.resolve()
    if not wiki_dir.exists():
        print(f"Error: Directory '{wiki_dir}' does not exist.")
        return

    print("Indexing wiki entity types...")
    entity_registry = index_wiki_entities(wiki_dir)
    print(f"Indexed {len(entity_registry)} total wiki nodes.")

    files = sorted(list(wiki_dir.glob("*.md")))
    modified_files = 0

    print(f"\nProcessing {len(files)} files ({'EXECUTE' if args.execute else 'DRY RUN'})...\n")
    t0 = time.perf_counter()

    for f in files:
        fm, body = read_frontmatter(f)
        new_body, changed = process_markdown_body(body, entity_registry)

        if changed:
            modified_files += 1
            if args.execute:
                write_file_atomic(f, fm, new_body)

    elapsed = time.perf_counter() - t0
    print("=" * 60)
    print(f"Mode           : {'EXECUTE' if args.execute else 'DRY RUN'}")
    print(f"Files Modified : {modified_files} / {len(files)}")
    print(f"Elapsed Time   : {elapsed:.2f}s")
    print("=" * 60)


if __name__ == "__main__":
    main()