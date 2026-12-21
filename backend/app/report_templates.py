"""Shared configurable report identity, header and footer rendering."""
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.laboratory_report_settings import LaboratoryReportSettings


_DEFAULTS = {
    "laboratory_name": "", "laboratory_address": "", "contact_phone": "", "contact_email": "",
    "report_code_prefix": "LIMS", "report_code_pattern": "{prefix}-{YYYY}-{sequence:04d}",
    "header_text": "", "footer_text": "", "signer_name": "", "signer_title": "",
    "signer_contact": "", "accreditation_mark_placeholder_enabled": False,
}


async def load_report_template(db: AsyncSession) -> dict[str, Any]:
    item = await db.get(LaboratoryReportSettings, 1)
    if item is None:
        return dict(_DEFAULTS)
    return {key: getattr(item, key) for key in _DEFAULTS}


def report_identity_flowables(settings: dict[str, Any], body_style):
    from reportlab.platypus import Paragraph, Spacer
    from reportlab.lib.units import mm
    from xml.sax.saxutils import escape

    rows = []
    name = (settings.get("laboratory_name") or "").strip()
    if name:
        rows.append(Paragraph(escape(name), body_style))
    address = (settings.get("laboratory_address") or "").strip()
    contacts = " · ".join(x for x in (
        address, settings.get("contact_phone") or "", settings.get("contact_email") or ""
    ) if x)
    if contacts:
        rows.append(Paragraph(escape(contacts), body_style))
    signer = " · ".join(x for x in (
        settings.get("signer_name") or "", settings.get("signer_title") or "",
        settings.get("signer_contact") or "",
    ) if x)
    if signer:
        rows.append(Paragraph("签发人信息（配置展示，不替代授权审批或签名）： " + escape(signer), body_style))
    if settings.get("accreditation_mark_placeholder_enabled"):
        rows.append(Paragraph(
            "认可标识预留位置（仅为空白占位，不含认可标志；未取得相应认可及书面使用授权前严禁使用）",
            body_style,
        ))
    if rows:
        rows.append(Spacer(1, 3 * mm))
    return rows


def report_page_callback(settings: dict[str, Any]):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.lib.units import mm

    try:
        pdfmetrics.getFont("STSong-Light")
    except KeyError:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))

    header = (settings.get("header_text") or "").strip()
    footer = (settings.get("footer_text") or "").strip()

    def draw_page(canvas, document):
        canvas.saveState()
        canvas.setFont("STSong-Light", 7)
        page_width, page_height = document.pagesize
        if header:
            canvas.drawString(document.leftMargin, page_height - 7 * mm, header[:180])
        if footer:
            canvas.drawString(document.leftMargin, 5 * mm, footer[:220])
        canvas.drawRightString(page_width - document.rightMargin, 5 * mm, f"第 {document.page} 页")
        canvas.restoreState()

    return draw_page
