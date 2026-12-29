"""Read the numbered footer produced by article_generator._format_all_sources."""

import re

from pipeline.lyra.article_checklist import _body_without_sources


def parse_sources_from_content(content: str) -> list[dict]:
    footer = content[len(_body_without_sources(content)) :]
    sources = []
    for line in footer.splitlines():
        numbered = re.fullmatch(r"(\d+)\.\s+(.+)", line.strip())
        if not numbered:
            continue
        number, label = numbered.groups()
        link = re.fullmatch(r"\[(.*?)\]\((https?://\S+)\)", label)
        if link:
            label, url = link.groups()
            source_type = "youtube" if "youtu" in url else "news"
        else:
            url, source_type = "", "unknown"
        sources.append({"citation": int(number), "label": label, "url": url, "type": source_type})
    return sources
