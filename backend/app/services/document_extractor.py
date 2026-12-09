import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader


def extract_pdf_text(file_path: Path) -> str:
    # Extract text from all PDF pages.
    reader = PdfReader(str(file_path))

    pages = []

    for page in reader.pages:
        page_text = page.extract_text() or ""
        if page_text.strip():
            pages.append(page_text)

    return "\n\n".join(pages)


def extract_docx_text(file_path: Path) -> str:
    # Extract text from DOCX paragraphs and tables.
    document = Document(str(file_path))

    content = []

    for paragraph in document.paragraphs:
        if paragraph.text.strip():
            content.append(paragraph.text)

    for table in document.tables:
        for row in table.rows:
            row_content = [
                cell.text.strip()
                for cell in row.cells
                if cell.text.strip()
            ]

            if row_content:
                content.append(" | ".join(row_content))

    return "\n\n".join(content)


def extract_txt_text(file_path: Path) -> str:
    # Read plain text files with UTF-8 encoding.
    return file_path.read_text(
        encoding="utf-8-sig",
        errors="replace",
    )


def extract_text(file_path: str) -> str:
    # Validate the file path before extraction.
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"Document not found: {path}")

    if not path.is_file():
        raise ValueError("Provided path is not a file.")

    extension = path.suffix.lower()

    # Select the appropriate extraction method.
    if extension == ".pdf":
        extracted_text = extract_pdf_text(path)

    elif extension == ".docx":
        extracted_text = extract_docx_text(path)

    elif extension in [".txt", ".md", ".markdown"]:
        extracted_text = extract_txt_text(path)

    else:
        raise ValueError(
            f"Unsupported document format: {extension}"
        )

    # Reject files that contain no extractable text.
    extracted_text = extracted_text.strip()

    if not extracted_text:
        raise ValueError(
            "No extractable text found in the document."
        )

    return extracted_text


def extract_text_structure(file_path: str) -> list[dict]:
    # Validate the document path.
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"Document not found: {path}")

    if not path.is_file():
        raise ValueError("Provided path is not a file.")

    extension = path.suffix.lower()
    sections = []

    if extension == ".pdf":
        # Extract PDF content while preserving page boundaries.
        reader = PdfReader(str(path))

        for page_number, page in enumerate(reader.pages, start=1):
            content = (page.extract_text() or "").strip()

            if content:
                sections.append({
                    "type": "page",
                    "title": None,
                    "content": content,
                    "page_number": page_number,
                })

    elif extension == ".docx":
        # Preserve headings, paragraphs and tables in document order.
        document = Document(str(path))
        current_heading = None

        for element in document.iter_inner_content():
            element_type = element.__class__.__name__

            if element_type == "Paragraph":
                content = element.text.strip()

                if not content:
                    continue

                style_name = element.style.name if element.style else ""

                if style_name.startswith("Heading"):
                    current_heading = content

                    sections.append({
                        "type": "heading",
                        "title": content,
                        "content": content,
                        "page_number": None,
                    })
                else:
                    sections.append({
                        "type": "paragraph",
                        "title": current_heading,
                        "content": content,
                        "page_number": None,
                    })

            elif element_type == "Table":
                rows = []

                for row in element.rows:
                    row_content = [
                        cell.text.strip()
                        for cell in row.cells
                        if cell.text.strip()
                    ]

                    if row_content:
                        rows.append(" | ".join(row_content))

                if rows:
                    sections.append({
                        "type": "table",
                        "title": current_heading,
                        "content": "\n".join(rows),
                        "page_number": None,
                    })

    elif extension in [".txt", ".md", ".markdown"]:
        # Preserve Markdown headings and paragraph boundaries.
        content = path.read_text(
            encoding="utf-8-sig",
            errors="replace",
        )

        current_heading = None

        for block in re.split(r"\n\s*\n", content):
            block = block.strip()

            if not block:
                continue

            if re.match(r"^#{1,6}\s+", block):
                current_heading = re.sub(
                    r"^#{1,6}\s+",
                    "",
                    block,
                ).strip()

                sections.append({
                    "type": "heading",
                    "title": current_heading,
                    "content": current_heading,
                    "page_number": None,
                })
            else:
                sections.append({
                    "type": "paragraph",
                    "title": current_heading,
                    "content": block,
                    "page_number": None,
                })

    else:
        raise ValueError(
            f"Unsupported document format: {extension}"
        )

    if not sections:
        raise ValueError("No extractable content found.")

    return sections
