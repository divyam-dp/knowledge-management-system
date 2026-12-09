import re

DEFAULT_CHUNK_SIZE = 1000
DEFAULT_CHUNK_OVERLAP = 150

def clean_text(text: str) -> str:
    # Normalize line endings and unnecessary whitespace.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()

def split_oversized_content(
    content: str,
    chunk_size: int,
    chunk_overlap: int,
) -> list[str]:
    # Split oversized content while preferring natural text boundaries.
    content = clean_text(content)

    if not content:
        return []

    if len(content) <= chunk_size:
        return [content]

    chunks = []
    start = 0

    while start < len(content):
        end = min(start + chunk_size, len(content))

        if end < len(content):
            # Prefer paragraph, sentence and word boundaries.
            boundaries = [
                content.rfind("\n\n", start, end),
                content.rfind("\n", start, end),
                content.rfind(". ", start, end),
                content.rfind(" ", start, end),
            ]

            boundary = max(boundaries)

            if boundary > start:
                end = boundary + 1

        chunk = content[start:end].strip()

        if chunk:
            chunks.append(chunk)

        if end >= len(content):
            break

        next_start = max(start + 1, end - chunk_overlap)
        start = next_start

    return chunks

def structure_aware_chunk(
    sections: list[dict],
    document_id: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[dict]:
    # Validate chunk configuration.
    if chunk_size < 1:
        raise ValueError("chunk_size must be at least 1")

    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError(
            "chunk_overlap must be between 0 and chunk_size - 1"
        )

    chunks = []
    current_heading = None
    current_page = None
    current_parts = []

    def flush_current_section():
        # Convert accumulated section content into chunks.
        if not current_parts:
            return

        content = "\n\n".join(current_parts)

        split_chunks = split_oversized_content(
            content,
            chunk_size,
            chunk_overlap,
        )

        for chunk in split_chunks:
            chunks.append({
                "document_id": document_id,
                "chunk_index": len(chunks),
                "content": chunk,
                "section_title": current_heading,
                "page_number": current_page,
                "chunk_size": len(chunk),
                "metadata": {
                    "source_type": "document",
                },
            })

    for section in sections:
        section_type = section.get("type")
        content = clean_text(section.get("content", ""))

        if not content:
            continue

        if section_type == "heading":
            # A new heading starts a new logical section.
            flush_current_section()

            current_heading = section.get("title") or content
            current_page = section.get("page_number")
            current_parts = []

        elif section_type == "page":
            # Preserve PDF page boundaries.
            flush_current_section()

            current_page = section.get("page_number")
            current_parts = [content]

            flush_current_section()
            current_parts = []

        elif section_type in ["paragraph", "list", "table"]:
            # Preserve the current section heading as chunk context.
            if section.get("title"):
                current_heading = section["title"]

            if section.get("page_number") is not None:
                current_page = section["page_number"]

            current_parts.append(content)

            current_length = len("\n\n".join(current_parts))

            if current_length >= chunk_size:
                flush_current_section()
                current_parts = []

        else:
            # Preserve content from other recognized section types.
            if current_page is None:
                current_page = section.get("page_number")

            current_parts.append(content)

    # Flush the final section.
    flush_current_section()

    return chunks
