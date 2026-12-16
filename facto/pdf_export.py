from __future__ import annotations

import base64
import io
from datetime import date
from decimal import Decimal
from html import escape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, Image

REGULAR = Path('C:/Windows/Fonts/arial.ttf')
BOLD = Path('C:/Windows/Fonts/arialbd.ttf')
ITALIC = Path('C:/Windows/Fonts/ariali.ttf')
if REGULAR.is_file() and BOLD.is_file():
    if 'Facto' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('Facto', str(REGULAR)))
        pdfmetrics.registerFont(TTFont('Facto-Bold', str(BOLD)))
        pdfmetrics.registerFontFamily('Facto', normal='Facto', bold='Facto-Bold', italic='Facto', boldItalic='Facto-Bold')
    FONT, FONT_BOLD = 'Facto', 'Facto-Bold'
    if ITALIC.is_file() and 'Facto-Italic' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('Facto-Italic', str(ITALIC)))
    FONT_ITALIC = 'Facto-Italic' if ITALIC.is_file() else 'Helvetica-Oblique'
else:
    FONT, FONT_BOLD = 'Helvetica', 'Helvetica-Bold'
    FONT_ITALIC = 'Helvetica-Oblique'

INK = colors.HexColor('#18253e')
MUTED = colors.HexColor('#6f7c91')
BLUE = colors.HexColor('#385bdf')
LINE = colors.HexColor('#e4e9f2')
PALE = colors.HexColor('#f4f6fb')
PAGE_W, PAGE_H = A4
LEFT = 43
WIDTH = PAGE_W - LEFT * 2


def cash(cents, sign=1):
    number = f'{Decimal(cents) * sign / 100:,.2f}'.replace(',', ' ').replace('.', ',')
    return number + ' €'


def when(value):
    return date.fromisoformat(value).strftime('%d/%m/%Y') if value else '-'


def safe(value):
    return escape(str(value or '').replace('\u2011', '-').replace('\u2013', '-').replace('\u2014', '-')).replace('\n', '<br/>')


def custom_document_footer(document):
    if document['type'] == 'credit':
        return '', ''
    company = document['company']
    return company.get('document_vat_footer', ''), company.get('document_payment_footer', '')


def styles():
    body = ParagraphStyle('BodyFacto', fontName=FONT, fontSize=9, leading=13, textColor=INK, spaceAfter=0)
    return {
        'body': body,
        'small': ParagraphStyle('SmallFacto', parent=body, fontSize=7.5, leading=10.5, textColor=MUTED),
        'tiny': ParagraphStyle('TinyFacto', parent=body, fontSize=6.8, leading=9, textColor=MUTED),
        'label': ParagraphStyle('LabelFacto', parent=body, fontSize=7, leading=11, fontName=FONT_BOLD, textColor=MUTED, spaceAfter=5, keepWithNext=True),
        'company': ParagraphStyle('CompanyFacto', parent=body, fontSize=17, leading=21, fontName=FONT_BOLD, spaceAfter=8),
        'title': ParagraphStyle('TitleFacto', parent=body, fontSize=29, leading=33, fontName=FONT_BOLD, alignment=TA_RIGHT),
        'right': ParagraphStyle('RightFacto', parent=body, alignment=TA_RIGHT),
        'rsmall': ParagraphStyle('RSmallFacto', parent=body, fontSize=8, leading=11, alignment=TA_RIGHT),
        'white': ParagraphStyle('WhiteFacto', parent=body, fontName=FONT_BOLD, textColor=colors.white, alignment=TA_RIGHT),
        'tablehead': ParagraphStyle('TableHeadFacto', parent=body, fontName=FONT_BOLD, fontSize=7.3, leading=10, textColor=MUTED),
    }


def render_modern_pdf(document):
    data, company = document['data'], document['company']
    custom_vat, custom_payment = custom_document_footer(document)
    st = styles()
    p = lambda value, style='body': Paragraph(safe(value), st[style])
    title = {'invoice': 'FACTURE', 'quote': 'DEVIS', 'credit': 'AVOIR'}[document['type']]
    compact = document['type'] == 'quote' or data.get('pricing_mode') == 'detailed'
    sign = -1 if document['type'] == 'credit' else 1
    marker = 'SPÉCIMEN' if document.get('demo') else ('BROUILLON' if document['state'] == 'draft' else '')
    number = document.get('number') or ('EXEMPLE FICTIF' if document.get('demo') else 'Numéro attribué à la validation')
    company_name = company.get('name') or 'Votre entreprise'
    footer_parts = [company_name, company.get('legal_form'), ('Capital : ' + company['capital']) if company.get('capital') else '',
                    ('SIREN : ' + company['siren']) if company.get('siren') else '',
                    ('SIRET : ' + company['siret']) if company.get('siret') else '', company.get('registration'),
                    ('TVA : ' + company['vat_number']) if company.get('vat_number') else '']
    footer_text = ' · '.join(str(part) for part in footer_parts if part)

    class NumberedCanvas(canvas.Canvas):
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
                self.draw_decoration(total)
                super().showPage()
            super().save()

        def draw_decoration(self, total):
            self.saveState()
            if marker:
                self.setFillColor(colors.HexColor('#e7ebf2'))
                if hasattr(self, 'setFillAlpha'):
                    self.setFillAlpha(.52)
                self.translate(PAGE_W / 2, PAGE_H / 2)
                self.rotate(34)
                self.setFont(FONT_BOLD, 64)
                self.drawCentredString(0, 0, marker)
                self.restoreState()
                self.saveState()
            self.setStrokeColor(LINE)
            self.line(LEFT, 64, PAGE_W - LEFT, 64)
            footer = Paragraph(safe(footer_text), st['tiny'])
            _, height = footer.wrap(WIDTH, 40)
            footer.drawOn(self, LEFT, max(27, 56 - height))
            self.setFont(FONT, 7)
            self.setFillColor(MUTED)
            self.drawString(LEFT, 17, f'{title} - {number}')
            self.drawRightString(PAGE_W - LEFT, 17, f'Page {self._pageNumber} / {total}')
            self.restoreState()

    output = io.BytesIO()
    pdf = SimpleDocTemplate(output, pagesize=A4, rightMargin=LEFT, leftMargin=LEFT, topMargin=39, bottomMargin=83,
                            title=f'{title} {number}', author=company_name, creator='Facto - génération locale',
                            allowSplitting=True, pageCompression=1)
    story = []
    company_block = []
    if company.get('logo'):
        logo = Image(io.BytesIO(base64.b64decode(company['logo'].split(',', 1)[1])))
        ratio = min(130 / logo.imageWidth, 44 / logo.imageHeight)
        logo.drawWidth, logo.drawHeight = logo.imageWidth * ratio, logo.imageHeight * ratio
        logo.hAlign = 'LEFT'
        company_block.extend([logo, Spacer(1, 9)])
    company_block.append(p(company_name, 'company'))
    company_block.append(p('\n'.join(filter(None, [company.get('address'), ' '.join(filter(None, [company.get('postcode'), company.get('city')])),
                                                          company.get('email'), company.get('phone')])), 'small'))
    heading = [p(title, 'title'), Spacer(1, 9), p(number, 'rsmall')]
    if marker:
        heading.extend([Spacer(1, 6), p(marker + ' - non émis', 'rsmall')])
    top = Table([[company_block, heading]], colWidths=[WIDTH * .56, WIDTH * .44])
    top.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    story.extend([top, Spacer(1, 22 if compact else 29)])
    client = data['client']
    client_lines = [client.get('name') or 'Nom du client', client.get('contact'), client.get('address'), ' '.join(filter(None, [client.get('postcode'), client.get('city')]))]
    if client.get('siren'):
        client_lines.append('SIREN : ' + client['siren'])
    if client.get('vat_number'):
        client_lines.append('TVA : ' + client['vat_number'])
    dates = [('Émis le', when(data['date']))]
    if document['type'] == 'quote':
        dates.append(('Valable jusqu’au', when(data['valid_until'])))
    if data.get('reference'):
        dates.append(('Référence', data['reference']))
    if data.get('order_number'):
        dates.append(('Bon de commande', data['order_number']))
    date_rows = [[p(label, 'small'), p(value, 'body')] for label, value in dates]
    date_table = Table(date_rows, colWidths=[112, WIDTH * .5 - 112])
    date_table.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                                    ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 4), ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    recipient = [p('CLIENT', 'label'), p('\n'.join(line for line in client_lines if line))]
    details = Table([[date_table, recipient]], colWidths=[WIDTH * .55, WIDTH * .45])
    details.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    story.extend([details, Spacer(1, 18 if compact else 24)])
    if data.get('title'):
        story.extend([p(data['title']), Spacer(1, 10 if compact else 13)])
    if data.get('work_reference'):
        story.extend([p('Référence chantier : ' + data['work_reference']), Spacer(1, 10)])
    operation = {'goods': 'Livraisons de biens', 'services': 'Prestations de services', 'mixed': 'Livraisons de biens et prestations de services'}[data['operation']]
    story.extend([p('Nature des opérations : ' + operation, 'small'), Spacer(1, 9)])
    if client.get('delivery_address'):
        story.extend([p('Adresse de livraison : ' + client['delivery_address'], 'small'), Spacer(1, 9)])
    widths = [WIDTH - 105, 105]
    global_price = data.get('pricing_mode') == 'global'
    rows = [[p('TRAVAUX RÉALISÉS', 'tablehead'), p('MONTANT GLOBAL HT' if global_price else 'MONTANT HT', 'tablehead')]]
    if global_price:
        rows.append([p('\n\n'.join(item['description'] for item in data['items'] if item['description']) or 'Description des travaux'),
                     p(cash(data['totals']['net_cents'], sign), 'rsmall')])
    else:
        for item in data['items']:
            rate = format(Decimal(item['vat']).normalize(), 'f').replace('.', ',')
            rows.append([p(item['description'] or 'Description des travaux'),
                         [p(cash(item['net_cents'], sign), 'rsmall'), p('TVA ' + rate + ' %', 'rsmall')]])
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign='LEFT', splitInRow=1)
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BACKGROUND', (0, 0), (-1, 0), PALE),
                              ('LINEBELOW', (0, 0), (-1, 0), .6, LINE), ('LINEBELOW', (0, 1), (-1, -1), .4, LINE),
                              ('TOPPADDING', (0, 0), (-1, 0), 10), ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
                              ('TOPPADDING', (0, 1), (-1, -1), 8 if compact else 11), ('BOTTOMPADDING', (0, 1), (-1, -1), 8 if compact else 11),
                              ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 8)]))
    story.extend([table, Spacer(1, 19)])
    totals = data['totals']
    summary = [[p('Total HT', 'small'), p(cash(totals['net_cents'], sign), 'rsmall')]]
    if totals['discount_cents']:
        summary.append([p('Remises incluses', 'small'), p(cash(totals['discount_cents'], -sign), 'rsmall')])
    for line in totals['breakdown']:
        rate_display = format(Decimal(line['rate']).normalize(), 'f').replace('.', ',')
        summary.append([p(f"TVA {rate_display} % · base {cash(line['base_cents'], sign)}", 'small'), p(cash(line['vat_cents'], sign), 'rsmall')])
    summary.append([Paragraph('TOTAL TTC' if sign == 1 else 'TOTAL AVOIR TTC', ParagraphStyle('WLeft', parent=st['white'], alignment=TA_LEFT)), p(cash(totals['total_cents'], sign), 'white')])
    ttc_index = len(summary) - 1
    if data.get('advance_cents') and document['type'] == 'invoice':
        summary.extend([[p('Acompte déjà reçu', 'small'), p(cash(data['advance_cents'], -1), 'rsmall')],
                        [p('Solde à payer', 'body'), p(cash(totals['total_cents'] - data['advance_cents']), 'right')]])
    summary_table = Table(summary, colWidths=[177, 88], hAlign='RIGHT')
    summary_table.setStyle(TableStyle([('TOPPADDING', (0, 0), (-1, -1), 5 if compact else 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 5 if compact else 7),
                                      ('BACKGROUND', (0, ttc_index), (-1, ttc_index), BLUE), ('TOPPADDING', (0, ttc_index), (-1, ttc_index), 11),
                                      ('BOTTOMPADDING', (0, ttc_index), (-1, ttc_index), 11), ('LEFTPADDING', (0, 0), (-1, -1), 10),
                                      ('RIGHTPADDING', (0, 0), (-1, -1), 10)]))
    story.extend([KeepTogether([summary_table]), Spacer(1, 17 if compact else 23)])
    if data.get('zero_vat_reason'):
        story.extend([p(data['zero_vat_reason'], 'small'), Spacer(1, 10)])
    terms = []
    if company.get('payment_terms'):
        terms.append(company['payment_terms'])
    if company.get('bank_name'):
        terms.append(company['bank_name'])
    if company.get('iban'):
        terms.append('IBAN : ' + company['iban'] + (' - BIC : ' + company['bic'] if company.get('bic') else ''))
    if not custom_payment and company.get('discount_terms'):
        terms.append(company['discount_terms'])
    if not custom_payment and client['type'] == 'business' and document['type'] != 'credit':
        if company.get('late_rate'):
            terms.append('Pénalités de retard : ' + company['late_rate'] + ', exigibles dès le lendemain de l’échéance, sans rappel.')
        terms.append('Indemnité forfaitaire pour frais de recouvrement en cas de retard de paiement : 40 € (clients professionnels).')
    if not custom_vat and company.get('vat_debits'):
        terms.append("Option pour le paiement de la taxe d'après les débits.")
    elif not custom_vat and company.get('vat_note'):
        terms.append(company['vat_note'])
    if data.get('advance_cents') and data.get('advance_reference'):
        terms.append('Acompte déjà reçu : ' + data['advance_reference'])
    if terms:
        story.extend([p('CONDITIONS DE RÈGLEMENT', 'label'), p('\n'.join(terms), 'small'), Spacer(1, 12 if compact else 17)])
    if custom_vat:
        vat_style = ParagraphStyle('CustomVatFooter', parent=st['body'], fontName=FONT_BOLD, fontSize=8, leading=10,
                                   alignment=1, textColor=colors.black)
        story.extend([Paragraph(safe(custom_vat), vat_style), Spacer(1, 6)])
    if custom_payment:
        payment_style = ParagraphStyle('CustomPaymentFooter', parent=st['small'], fontName=FONT_ITALIC,
                                       fontSize=7.3, leading=9.5, textColor=colors.black)
        story.extend([Paragraph(safe(custom_payment), payment_style), Spacer(1, 9)])
    for label, content in [('INFORMATIONS COMPLÉMENTAIRES', data.get('notes')),
                           ('GARANTIE LÉGALE', data.get('consumer_warranty')),
                           ('MENTIONS PROPRES À L’ACTIVITÉ', company.get('legal_notes'))]:
        if content:
            story.extend([p(label, 'label'), p(content, 'small'), Spacer(1, 5 if compact else 14)])
    if document['type'] == 'quote':
        signature = Table([[[p('BON POUR ACCORD', 'label'), p('Date, nom et signature du client', 'small'), Spacer(1, 25)]]], colWidths=[WIDTH])
        signature.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), .6, LINE), ('LEFTPADDING', (0, 0), (-1, -1), 13),
                                       ('TOPPADDING', (0, 0), (-1, -1), 9), ('BOTTOMPADDING', (0, 0), (-1, -1), 9)]))
        story.append(KeepTogether([signature]))
    while story and isinstance(story[-1], Spacer):
        story.pop()
    pdf.build(story, canvasmaker=NumberedCanvas)
    return output.getvalue()


def render_pdf(document):
    if document['data'].get('layout', document['company'].get('pdf_template')) == 'chantier':
        from chantier_pdf import render_chantier
        return render_chantier(document)
    return render_modern_pdf(document)
