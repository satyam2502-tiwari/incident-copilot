"""Split incident write-ups into small pieces we can search."""

from pathlib import Path


def load_chunks(knowledge_dir) -> list[dict]:
    """Read every markdown file and return one chunk per section.

    A chunk is easier to search than a whole file. The doc title is kept
    on every chunk so "Fix" still says which incident it belongs to.
    """
    chunks = []

    for path in sorted(Path(knowledge_dir).glob("*.md")):
        lines = path.read_text(encoding="utf-8").splitlines()
        title = ""
        sections = []
        current_heading = None
        current_body = []

        for line in lines:
            # "# " is the doc title. "## " is a section. "## " does not
            # start with "# " because the character after the first # is another #.
            if line.startswith("# ") and title == "":
                title = line[2:].strip()
            elif line.startswith("## "):
                if current_heading is not None:
                    sections.append((current_heading, current_body))
                current_heading = line[3:].strip()
                current_body = []
            elif current_heading is not None:
                current_body.append(line)

        if current_heading is not None:
            sections.append((current_heading, current_body))

        for heading, body_lines in sections:
            body = "\n".join(body_lines).strip()
            chunks.append(
                {
                    "source": path.name,
                    "text": f"{title} - {heading}\n{body}",
                }
            )

    return chunks
