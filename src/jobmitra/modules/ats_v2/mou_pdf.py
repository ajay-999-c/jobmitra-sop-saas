"""Render the supplied Jinja contract using the existing ReportLab PDF engine.

Contract prose is read from the hash-pinned template, never duplicated here.
Only the small, known template vocabulary is translated to PDF flowables.
"""

import base64
import hashlib
import io
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, StrictUndefined
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from . import proposal_pdf  # registers the existing redistributable font family
from .common import AtsError

TEMPLATE = Path(__file__).parents[2] / "templates" / "v12" / "mou-document.html"
TEMPLATE_SHA = "1f6ff7b74d00afbad4730a2f061816175203e74aa0cc8d28cb2e5d92ad9dd506"
pdfmetrics.registerFont(
    TTFont("MoURupee", str(proposal_pdf.ASSETS / "JobmitraProposal-Regular.ttf"))
)


def source():
    raw = TEMPLATE.read_bytes()
    # Git text conversion must not change the approved contract identity.
    raw = raw.replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != TEMPLATE_SHA:
        raise AtsError("Approved MoU template checksum mismatch. Nothing generated.", 503)
    return raw.decode("utf-8")


def html(values):
    return (
        Environment(autoescape=True, undefined=StrictUndefined).from_string(source()).render(values)
    )


class Node:
    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def all(self, tag):
        result = []
        for child in self.children:
            if isinstance(child, Node):
                if child.tag == tag:
                    result.append(child)
                result.extend(child.all(tag))
        return result

    def inline(self):
        result = ""
        for child in self.children:
            if isinstance(child, str):
                result += escape(child)
            elif child.tag == "br":
                result += "<br/>"
            elif child.tag == "strong":
                result += "<b>" + child.inline() + "</b>"
            else:
                result += child.inline()
        return result.strip().replace("₹", '<font name="MoURupee">₹</font>')


class Document(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]
        self.feed(value)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in {"img", "br", "meta", "link", "input"}:
            self.stack.append(node)

    def handle_endtag(self, tag):
        if self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_data(self, value):
        self.stack[-1].children.append(value)


def render(values):
    markup = html(values)
    supported = proposal_pdf.pdfmetrics.getFont("Terms").face.charWidths
    if any(ord(c) > 127 and ord(c) not in supported for c in values_text(values)):
        raise AtsError("MoU details contain characters unsupported by the approved PDF fonts.")
    tree = Document(markup).root
    output = io.BytesIO()
    width = A4[0] - 124.9
    base = ParagraphStyle("MoU", fontName="Terms", fontSize=11, leading=14.85, spaceAfter=5)
    styles = {
        "p": base,
        "date": ParagraphStyle("MoUDate", parent=base, fontSize=10.5, spaceAfter=9),
        "h1": ParagraphStyle(
            "MoUTitle",
            parent=base,
            fontName="Terms-Bold",
            fontSize=17,
            leading=20.06,
            spaceAfter=12,
            keepWithNext=True,
        ),
        "h2": ParagraphStyle(
            "MoUH2",
            parent=base,
            fontName="Terms-Bold",
            spaceBefore=8,
            spaceAfter=4,
            keepWithNext=True,
        ),
        "h3": ParagraphStyle(
            "MoUH3",
            parent=base,
            fontName="Terms-Bold",
            spaceBefore=7,
            spaceAfter=2,
            keepWithNext=True,
        ),
        "cell": ParagraphStyle("MoUCell", parent=base, fontSize=10.5, leading=12.6, spaceAfter=0),
    }

    def flow(node):
        items = []
        for child in node.children:
            if not isinstance(child, Node):
                continue
            if child.tag in {"p", "h1", "h2", "h3"}:
                style = styles.get(child.attrs.get("class"), styles[child.tag])
                items.append(Paragraph(child.inline(), style))
            elif child.tag == "table":
                rows = []
                for row in child.all("tr"):
                    rows.append(
                        [
                            Paragraph(
                                "<b>" + c.inline() + "</b>" if c.tag == "th" else c.inline(),
                                styles["cell"],
                            )
                            for c in row.children
                            if isinstance(c, Node) and c.tag in {"th", "td"}
                        ]
                    )
                table = Table(rows, colWidths=[width * 0.3, width * 0.7], hAlign="LEFT")
                table.setStyle(
                    TableStyle(
                        [
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d0d0d0")),
                            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f1f1")),
                            ("LEFTPADDING", (0, 0), (-1, -1), 5.5),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 5.5),
                            ("TOPPADDING", (0, 0), (-1, -1), 3.1),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.1),
                        ]
                    )
                )
                for index in range(0, len(rows), 2):
                    table.setStyle(
                        TableStyle(
                            [("BACKGROUND", (1, index), (1, index), colors.HexColor("#fcfcfc"))]
                        )
                    )
                items.extend([table, Spacer(1, 8)])
            elif child.tag == "ol":
                for index, item in enumerate(child.all("li")):
                    style = ParagraphStyle(
                        "MoUList", parent=base, leftIndent=16.5, firstLineIndent=0, bulletIndent=0
                    )
                    items.append(Paragraph(item.inline(), style, bulletText=chr(97 + index) + "."))
            elif child.attrs.get("class") == "signatures":
                cells = child.all("td")
                rows = []
                for index, cell in enumerate(cells):
                    column = []
                    for p in cell.all("p"):
                        small = p.attrs.get("class") == "computer-note"
                        style = ParagraphStyle(
                            "MoUSign",
                            parent=base,
                            spaceAfter=3,
                            fontName="Terms-Bold"
                            if p.attrs.get("class") == "signature-name"
                            else "Terms",
                            fontSize=9.5 if small else 11,
                            leading=12 if small else 14.85,
                            spaceBefore=9 if p.attrs.get("class") == "signature-line" else 0,
                            alignment=TA_RIGHT if index else 0,
                        )
                        column.append(Paragraph(p.inline(), style))
                    rows.append(column)
                signature = Table([rows], colWidths=[width / 2, width / 2])
                signature.setStyle(
                    TableStyle(
                        [
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LINEABOVE", (0, 0), (-1, -1), 0.5, colors.HexColor("#c9c9c9")),
                            ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("LEFTPADDING", (0, 0), (0, 0), 0),
                            ("RIGHTPADDING", (-1, 0), (-1, 0), 0),
                        ]
                    )
                )
                items.append(KeepTogether([Spacer(1, 12), signature]))
            else:
                if child.attrs.get("class") == "page-two":
                    items.append(PageBreak())
                items.extend(flow(child))
        return items

    logo = ImageReader(
        io.BytesIO(base64.b64decode(re.search(r'data:image/jpeg;base64,([^"\s]+)', markup)[1]))
    )
    header = tree.all("header")[0]
    identity = next(n for n in header.all("td") if n.attrs.get("class") == "head-identity")

    def decorate(canvas, doc):
        canvas.saveState()
        _, lh = logo.getSize()
        lw, _ = logo.getSize()
        canvas.drawImage(logo, 70.45, A4[1] - 72, width=104, height=104 * lh / lw)
        style = ParagraphStyle(
            "MoUHeader", parent=base, fontSize=9, leading=11.25, alignment=TA_RIGHT
        )
        employer, address = [n for n in identity.children if isinstance(n, Node)]
        label = Paragraph(
            '<font size="15"><b>' + employer.inline() + "</b></font><br/><br/>" + address.inline(),
            style,
        )
        _, height = label.wrap(width * 0.7, 70)
        label.drawOn(canvas, 62.45 + width * 0.3, A4[1] - 72)
        canvas.setStrokeColor(colors.HexColor("#a11e28"))
        canvas.setLineWidth(0.65)
        canvas.line(62.45, A4[1] - 83, A4[0] - 62.45, A4[1] - 83)
        canvas.setFont("Terms", 9)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(62.45, 27, "Subject to Indore jurisdiction")
        canvas.restoreState()

    doc = BaseDocTemplate(
        output,
        pagesize=A4,
        leftMargin=62.45,
        rightMargin=62.45,
        topMargin=100,
        bottomMargin=51,
        title="Memorandum of Understanding (MoU)",
        author="e-Friend Technologies",
    )
    frame = Frame(
        62.45, 51, width, A4[1] - 151, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0
    )
    doc.addPageTemplates(PageTemplate(id="MoU", frames=[frame], onPage=decorate))
    doc.build(flow(tree.all("main")[0]), canvasmaker=NumberedCanvas)
    return output.getvalue()


class NumberedCanvas(Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.states = []

    def showPage(self):
        self.states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self.states)
        for state in self.states:
            self.__dict__.update(state)
            self.setFont("Terms", 9)
            self.setFillColor(colors.HexColor("#555555"))
            self.drawRightString(A4[0] - 62.45, 27, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


def values_text(values):
    return "".join(str(value) for value in values.values())
