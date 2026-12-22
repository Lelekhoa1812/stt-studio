"""A minimal Word document writer: styled paragraphs in a .docx file, using the standard library only.

A .docx file is a zip of XML parts. This writes the four parts Word needs plus styles and a title, which avoids a
third-party dependency for a document that is only headings and text.
"""
from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape

_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)  # the same transcript always gives the same bytes
# XML 1.0 refuses these characters outright, and Word then calls the whole file corrupt.
_ILLEGAL = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


@dataclass(frozen=True)
class Paragraph:
    style: str
    runs: list[tuple[str, str | None]]  # (text, character style)


def _text(value: str) -> str:
    return escape(_ILLEGAL.sub("", value))


def _right_to_left(text: str) -> bool:
    """Whether the first letter with a direction runs right to left, the rule browsers use for dir="auto"."""
    return next((kind != "L" for kind in map(unicodedata.bidirectional, text) if kind in ("L", "R", "AL")), False)


def _paragraph(item: Paragraph) -> str:
    # Word orders numbers and full stops by the paragraph's direction, and marks each right-to-left run as well.
    bidi = "<w:bidi/>" if _right_to_left("".join(text for text, _ in item.runs)) else ""
    runs = "".join(
        f'<w:r><w:rPr>{f"<w:rStyle w:val={chr(34)}{style}{chr(34)}/>" if style else ""}'
        f'{"<w:rtl/>" if _right_to_left(text) else ""}</w:rPr>'
        f'<w:t xml:space="preserve">{_text(text)}</w:t></w:r>'
        for text, style in item.runs)
    return f'<w:p><w:pPr><w:pStyle w:val="{item.style}"/>{bidi}</w:pPr>{runs}</w:p>'


def _paragraph_style(style_id: str, name: str, properties: str = "", run: str = "", default: bool = False) -> str:
    based_on = "" if default else '<w:basedOn w:val="Normal"/>'
    return (f'<w:style w:type="paragraph" {"w:default=" + chr(34) + "1" + chr(34) if default else ""} w:styleId="{style_id}">'
            f'<w:name w:val="{name}"/>{based_on}<w:qFormat/><w:pPr>{properties}</w:pPr><w:rPr>{run}</w:rPr></w:style>')


_STYLES = (
    f'{_HEADER}<w:styles xmlns:w="{_WORD}">'
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>'
    '<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>'
    + _paragraph_style("Normal", "Normal", '<w:spacing w:after="160" w:line="276" w:lineRule="auto"/>', default=True)
    + _paragraph_style("Title", "Title", '<w:spacing w:after="240"/>', '<w:b/><w:bCs/><w:sz w:val="36"/><w:szCs w:val="36"/>')
    + _paragraph_style("Heading1", "heading 1",
                       '<w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/>',
                       '<w:b/><w:bCs/><w:sz w:val="28"/><w:szCs w:val="28"/>')
    + _paragraph_style("SpeakerLine", "Speaker Line", '<w:keepNext/><w:spacing w:before="120" w:after="20"/>')
    + _paragraph_style("Note", "Note", run="<w:i/><w:iCs/>")
    + '<w:style w:type="character" w:styleId="SpeakerName"><w:name w:val="Speaker Name"/><w:rPr><w:b/><w:bCs/></w:rPr></w:style>'
      '<w:style w:type="character" w:styleId="Timestamp"><w:name w:val="Timestamp"/>'
      '<w:rPr><w:color w:val="595959"/><w:sz w:val="18"/></w:rPr></w:style></w:styles>')

_CONTENT_TYPES = (
    f'{_HEADER}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '</Types>')

_RELATIONS = "http://schemas.openxmlformats.org/package/2006/relationships"
_ROOT_RELATIONS = (
    f'{_HEADER}<Relationships xmlns="{_RELATIONS}">'
    '<Relationship Id="rId1" Target="word/document.xml" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
    '<Relationship Id="rId2" Target="docProps/core.xml" '
    'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"/></Relationships>')
_DOCUMENT_RELATIONS = (
    f'{_HEADER}<Relationships xmlns="{_RELATIONS}"><Relationship Id="rId1" Target="styles.xml" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"/></Relationships>')


def build_docx(paragraphs: list[Paragraph], *, title: str) -> bytes:
    document = (f'{_HEADER}<w:document xmlns:w="{_WORD}"><w:body>{"".join(map(_paragraph, paragraphs))}'
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" '
                'w:gutter="0"/></w:sectPr></w:body></w:document>')
    core = (f'{_HEADER}<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{_text(title)}</dc:title></cp:coreProperties>')
    parts = {"[Content_Types].xml": _CONTENT_TYPES, "_rels/.rels": _ROOT_RELATIONS, "word/document.xml": document,
             "word/_rels/document.xml.rels": _DOCUMENT_RELATIONS, "word/styles.xml": _STYLES, "docProps/core.xml": core}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in parts.items():
            entry = zipfile.ZipInfo(name, _FIXED_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, content.encode("utf-8"))
    return buffer.getvalue()
