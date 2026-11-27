#!/usr/bin/env python3
"""
populate_mbras_publication_tables.py

Crawls wiki/*.md for files with frontmatter `sku` (or `reprints[].sku`),
categorizes them into Monographs (M), Reprints (R), and Other Publications (O),
and inserts Markdown tables under their respective headings in
`malaysian-branch-of-the-royal-asiatic-society.md`.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml


def parse_frontmatter(content: str) -> tuple[Dict[str, Any], str]:
    """Splits frontmatter YAML and markdown body."""
    if not content.startswith("---"):
        return {}, content
    parts = content.split("---", 2)
    if len(parts) < 3:
        return {}, content
    try:
        fm = yaml.safe_load(parts[1]) or {}
        return fm, parts[2]
    except Exception:
        return {}, content


def format_authors(authors: Any) -> str:
    """Formats author/editor lists into a clean readable string."""
    if not authors:
        return "—"
    if isinstance(authors, list):
        clean = [str(a).strip() for a in authors if str(a).strip()]
        return ", ".join(clean) if clean else "—"
    return str(authors).strip() or "—"


def extract_sort_key(sku: str) -> tuple[str, int, str]:
    """Sorts alphabetically by prefix, then numerically by publication ID."""
    sku_clean = (sku or "").strip().upper()
    m = re.match(r"^([A-Z]+)(\d+)(.*)$", sku_clean)
    if m:
        prefix, num, suffix = m.groups()
        return (prefix, int(num), suffix)
    return (sku_clean, 9999, "")


def generate_table(items: List[Dict[str, Any]]) -> str:
    """Generates a GitHub-flavored Markdown table for publication rows."""
    if not items:
        return "*No publications recorded.*"

    # Sort numerically by publication ID (e.g., M1 before M2, R01 before R09)
    items_sorted = sorted(items, key=lambda x: extract_sort_key(x["sku"]))

    lines = [
        "| Publication ID | Title | Author(s) / Editor(s) | Year |",
        "| :--- | :--- | :--- | :--- |",
    ]

    for item in items_sorted:
        sku = item["sku"]
        slug = item["slug"]
        title = item["title"].replace("|", "\\|")
        linked_title = f"[{title}](./{slug}.md)"
        authors = item["authors"].replace("|", "\\|")
        year = str(item["year"]) if item.get("year") else "—"

        lines.append(f"| **{sku}** | {linked_title} | {authors} | {year} |")

    return "\n".join(lines)


def crawl_publications(wiki_dir: Path) -> dict[str, List[Dict[str, Any]]]:
    """Scans all .md files in the wiki directory for SKU records."""
    categories: dict[str, List[Dict[str, Any]]] = {
        "M": [],
        "R": [],
        "O": [],
    }

    seen_entries: set[tuple[str, str]] = set()

    for file_path in wiki_dir.glob("*.md"):
        # Skip the central society page itself
        if file_path.name == "malaysian-branch-of-the-royal-asiatic-society.md":
            continue

        raw = file_path.read_text(encoding="utf-8")
        fm, _ = parse_frontmatter(raw)
        if not fm:
            continue

        slug = file_path.stem
        base_title = fm.get("title") or fm.get("canonical_name") or slug
        base_authors = format_authors(fm.get("authors") or fm.get("editors"))
        base_year = fm.get("year") or fm.get("nominal_year")

        # 1. Check direct top-level frontmatter sku
        direct_sku = fm.get("sku")
        if direct_sku:
            sku_str = str(direct_sku).strip()
            prefix = sku_str[:1].upper()
            if prefix in categories and (prefix, sku_str) not in seen_entries:
                seen_entries.add((prefix, sku_str))
                categories[prefix].append({
                    "sku": sku_str,
                    "title": base_title,
                    "slug": slug,
                    "authors": base_authors,
                    "year": base_year,
                })

        # 2. Check nested reprints list frontmatter: reprints: [{sku: R09, ...}]
        reprints_list = fm.get("reprints")
        if isinstance(reprints_list, list):
            for rep in reprints_list:
                if isinstance(rep, dict) and "sku" in rep:
                    r_sku = str(rep["sku"]).strip()
                    r_prefix = r_sku[:1].upper()
                    if r_prefix in categories and (r_prefix, r_sku) not in seen_entries:
                        seen_entries.add((r_prefix, r_sku))
                        r_title = rep.get("title") or base_title
                        r_year = rep.get("year") or base_year
                        categories[r_prefix].append({
                            "sku": r_sku,
                            "title": r_title,
                            "slug": slug,
                            "authors": base_authors,
                            "year": r_year,
                        })

    return categories


def update_society_page(page_path: Path, categories: dict[str, List[Dict[str, Any]]], dry_run: bool = False) -> None:
    content = page_path.read_text(encoding="utf-8")

    monographs_table = generate_table(categories["M"])
    reprints_table = generate_table(categories["R"])
    other_table = generate_table(categories["O"])

    # Regex targeting headings and replacing any existing content between them
    # ### Monographs ... (up to next ### or ##)
    section_patterns = [
        (
            r"(###\s+Monographs\s*\n)(?:[\s\S]*?)(?=(?:\n###|\n##|\Z))",
            f"\\1\n{monographs_table}\n",
        ),
        (
            r"(###\s+Reprints\s*\n)(?:[\s\S]*?)(?=(?:\n###|\n##|\Z))",
            f"\\1\n{reprints_table}\n",
        ),
        (
            r"(###\s+Other Publications\s*\n)(?:[\s\S]*?)(?=(?:\n###|\n##|\Z))",
            f"\\1\n{other_table}\n",
        ),
    ]

    updated = content
    for pattern, replacement in section_patterns:
        updated, count = re.subn(pattern, replacement, updated, count=1)
        if count == 0:
            print(f"Warning: Heading for pattern '{pattern[:25]}...' not found in target file.")

    if dry_run:
        print("\n=== DRY RUN OUTPUT PREVIEW ===")
        print(f"Found {len(categories['M'])} Monographs (M)")
        print(f"Found {len(categories['R'])} Reprints (R)")
        print(f"Found {len(categories['O'])} Other Publications (O)")
        print("\nSample Generated Markdown Section:\n")
        print(f"### Monographs\n\n{monographs_table}\n")
    else:
        page_path.write_text(updated, encoding="utf-8")
        print(f"Successfully updated {page_path.name}:")
        print(f"  - Injected {len(categories['M'])} monographs")
        print(f"  - Injected {len(categories['R'])} reprints")
        print(f"  - Injected {len(categories['O'])} other publications")


def main():
    parser = argparse.ArgumentParser(
        description="Populate Monographs, Reprints, and Other Publications tables."
    )
    parser.add_argument(
        "--wiki-dir",
        type=Path,
        default=Path("wiki"),
        help="Path to wiki directory containing markdown files.",
    )
    parser.add_argument(
        "--target-file",
        type=Path,
        default=Path("wiki/malaysian-branch-of-the-royal-asiatic-society.md"),
        help="Path to malaysian-branch-of-the-royal-asiatic-society.md",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview output without writing changes.",
    )
    args = parser.parse_args()

    wiki_path = args.wiki_dir
    target_path = args.target_file

    if not target_path.exists():
        if Path("malaysian-branch-of-the-royal-asiatic-society.md").exists():
            target_path = Path("malaysian-branch-of-the-royal-asiatic-society.md")
            wiki_path = Path(".")
        else:
            raise FileNotFoundError(f"Target file not found: {target_path}")

    pub_data = crawl_publications(wiki_path)
    update_society_page(target_path, pub_data, dry_run=args.dry_run)


if __name__ == "__main__":
    main()