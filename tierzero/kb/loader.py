"""Read Markdown articles with YAML front matter."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from tierzero.kb.models import Article

FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
FICTION_NOTE = re.compile(r"\n+---\n+\*Quillhaven Freight is a fictional company\.[^\n]*\*\s*\Z")


def parse_article(text: str) -> Article:
    match = FRONT_MATTER.match(text)
    if match is None:
        raise ValueError("article has no front matter")
    meta = yaml.safe_load(match.group(1))
    # The "fictional company" footer is for people browsing the files. Indexing it 78 times is noise.
    return Article(body=FICTION_NOTE.sub("", match.group(2)).strip(), **meta)


def load_articles(directory: Path) -> list[Article]:
    articles: dict[str, Article] = {}
    for path in sorted(directory.glob("*.md")):
        try:
            article = parse_article(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ValueError(f"{path.name}: {e}") from e
        if article.id in articles:
            raise ValueError(f"{path.name}: duplicate id {article.id}")
        articles[article.id] = article
    return list(articles.values())
