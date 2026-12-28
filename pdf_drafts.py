"""One private, readable PDF of all personalized email drafts."""
from pathlib import Path
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak


def _fonts():
    directory = Path(reportlab.__file__).parent / "fonts"
    for name, file in (("DraftRegular", "Vera.ttf"), ("DraftBold", "VeraBd.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(directory / file)))
    pdfmetrics.registerFontFamily("DraftRegular", normal="DraftRegular", bold="DraftBold")


def export(path, leads, sector, checked_at, omitted=0):
    _fonts()
    path.parent.mkdir(parents=True, exist_ok=True)
    navy = colors.HexColor("#183B4E")
    muted = colors.HexColor("#566675")
    title = ParagraphStyle("DraftTitle", fontName="DraftBold", fontSize=20, leading=24, textColor=navy, spaceAfter=12)
    header = ParagraphStyle("DraftHeader", fontName="DraftBold", fontSize=15, leading=20, textColor=navy, spaceAfter=8)
    body = ParagraphStyle("DraftBody", fontName="DraftRegular", fontSize=10.5, leading=15, alignment=TA_LEFT, spaceAfter=9)
    note = ParagraphStyle("DraftNote", fontName="DraftRegular", fontSize=9, leading=13, textColor=muted, spaceAfter=8)
    def p(value, style=body):
        return Paragraph(escape(str(value or "")).replace("\n","<br/>"), style)
    def label(key,value):
        return Paragraph(f"<b>{escape(key)}:</b> {escape(str(value or 'Not available'))}", body)
    drafts = [lead for lead in leads if lead.get("status") == "needs_review" and isinstance(lead.get("letter"), dict)]
    story = [p(f"{sector.title()} application email drafts",title),
             p(f"{len(drafts)} drafts • generated {checked_at[:10]}", note),
             p("Review every email and recipient before sending manually. Nothing has been sent or placed in Gmail."),
             p("Copy the subject and message body into your email app and attach your original CV. Unconfirmed contacts and portal-only applications need manual review."),
             p(f"{omitted} other discovered records did not produce new email drafts; see the Excel tracker for their status.", note)]
    if not drafts:
        story.append(p("No email drafts were generated in this search. Check coverage and processing notes in the tracker."))
    for index, lead in enumerate(drafts, 1):
        lead["draft_number"] = index
        story += [PageBreak(), p(f"{index:02d}  {lead['name']}", header),
                  p(f"{lead.get('category','')} | {lead.get('address') or 'Address unconfirmed'}"
                    + (" | Worksite / commute unconfirmed" if lead.get("commute",{}).get("status") in {"unknown","agency_worksite_unknown"} else ""), note),
                  label("To", lead.get("email") or "REVIEW REQUIRED — no confirmed email / portal application"),
                  label("Subject", lead["letter"]["subject"]),
                  Spacer(1, 3*mm)]
        for paragraph in lead["letter"]["body"].split("\n\n"):
            story.append(p(paragraph))
        story += [Spacer(1,2*mm), p(f"Manual attachment: {lead.get('attachment_filename') or 'original CV'}", note)]
        if lead.get("email_source"):
            story.append(p(f"Recipient / application source: {lead['email_source']}", note))
        if (lead.get("research",{}).get("vacancy") or {}).get("url"):
            story.append(p(f"Vacancy source: {lead['research']['vacancy']['url']}", note))
        cited_urls=list(dict.fromkeys(ref.get("metadata",{}).get("url")
                   for ref in lead.get("rag",{}).get("citations",[])
                   if ref.get("type")=="employer_hits" and ref.get("metadata",{}).get("url")))
        if cited_urls:
            story.append(p("Employer evidence used (review notes, not email text): " + "; ".join(cited_urls),note))
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("DraftRegular",8)
        canvas.setFillColor(muted)
        canvas.drawString(18*mm,12*mm,"PRIVATE • REVIEW DRAFTS • NOT SENT")
        canvas.drawRightString(192*mm,12*mm,str(doc.page))
        canvas.restoreState()
    tmp = path.with_suffix(".tmp.pdf")
    document = SimpleDocTemplate(str(tmp), pagesize=A4, rightMargin=18*mm, leftMargin=18*mm,
                                 topMargin=18*mm, bottomMargin=20*mm,
                                 title=f"{sector.title()} application email drafts")
    document.build(story,onFirstPage=footer,onLaterPages=footer)
    tmp.replace(path)
    return len(drafts)
