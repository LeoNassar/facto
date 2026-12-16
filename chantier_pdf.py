from __future__ import annotations

import base64
import io
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, KeepTogether, Image

from pdf_export import FONT, FONT_BOLD, FONT_ITALIC, cash, safe, when, custom_document_footer


def render_chantier(document):
    data, company = document['data'], document['company']
    custom_vat, custom_payment = custom_document_footer(document)
    client, totals = data['client'], data['totals']
    title = {'invoice': 'FACTURE', 'quote': 'DEVIS', 'credit': 'AVOIR'}[document['type']]
    sign = -1 if document['type'] == 'credit' else 1
    marker = 'SPÉCIMEN' if document.get('demo') else ('BROUILLON' if document['state'] == 'draft' else '')
    number = document.get('number') or ('MODÈLE DE PRÉSENTATION' if data.get('reference_sample') else 'Numéro attribué à la validation')
    width, page_height = A4
    margin, content = 40, width - 80
    black, grey, rule = colors.HexColor('#1b1b1b'), colors.HexColor('#666666'), colors.HexColor('#6b6b6b')
    base = ParagraphStyle('ChantierBody', fontName=FONT, fontSize=9.3, leading=13, textColor=black)
    styles = {
        'body': base,
        'small': ParagraphStyle('ChantierSmall', parent=base, fontSize=7.3, leading=10, textColor=grey),
        'tiny': ParagraphStyle('ChantierTiny', parent=base, fontSize=6.8, leading=8.7, textColor=grey),
        'bold': ParagraphStyle('ChantierBold', parent=base, fontName=FONT_BOLD),
        'name': ParagraphStyle('ChantierName', parent=base, fontName=FONT_BOLD, fontSize=13.5, leading=17),
        'right': ParagraphStyle('ChantierRight', parent=base, alignment=TA_RIGHT),
        'rightbold': ParagraphStyle('ChantierRightBold', parent=base, alignment=TA_RIGHT, fontName=FONT_BOLD),
        'center': ParagraphStyle('ChantierCenter', parent=base, alignment=TA_CENTER, fontSize=8, leading=11),
        'heading': ParagraphStyle('ChantierHeading', parent=base, alignment=TA_CENTER, fontSize=17, leading=22),
        'custom_vat': ParagraphStyle('ChantierCustomVat', parent=base, alignment=TA_CENTER, fontName=FONT_BOLD, fontSize=8, leading=10),
        'custom_payment': ParagraphStyle('ChantierCustomPayment', parent=base, fontName=FONT_ITALIC, fontSize=7.3, leading=9.5),
    }
    p = lambda value, style='body': Paragraph(safe(value), styles[style])

    footer = ' · '.join(filter(None, [company.get('name'), company.get('legal_form'),
        ('Capital : ' + company['capital']) if company.get('capital') else '',
        ('SIREN : ' + company['siren']) if company.get('siren') else '',
        ('SIRET : ' + company['siret']) if company.get('siret') else '', company.get('registration')]))

    class NumberedCanvas(canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.states = []

        def showPage(self):
            self.states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            count = len(self.states)
            for state in self.states:
                self.__dict__.update(state)
                self.saveState()
                if marker:
                    self.setFillColor(colors.HexColor('#ededed'))
                    self.setFillAlpha(.55)
                    self.translate(width / 2, page_height / 2)
                    self.rotate(32)
                    self.setFont(FONT_BOLD, 61)
                    self.drawCentredString(0, 0, marker)
                    self.restoreState()
                    self.saveState()
                self.setStrokeColor(colors.HexColor('#dddddd'))
                self.setLineWidth(.4)
                self.line(margin, 48, width - margin, 48)
                line = p(footer, 'tiny')
                _, height = line.wrap(content, 27)
                line.drawOn(self, margin, max(23, 43 - height))
                self.setFont(FONT, 6.7)
                self.setFillColor(grey)
                self.drawString(margin, 13, title + ' - ' + number)
                self.drawRightString(width - margin, 13, f'Page {self._pageNumber} / {count}')
                self.restoreState()
                super().showPage()
            super().save()

    story = []
    sender = []
    if company.get('logo'):
        image = Image(io.BytesIO(base64.b64decode(company['logo'].split(',', 1)[1])))
        scale = min(120 / image.imageWidth, 35 / image.imageHeight)
        image.drawWidth, image.drawHeight = image.imageWidth * scale, image.imageHeight * scale
        image.hAlign = 'LEFT'
        sender.extend([image, Spacer(1, 5)])
    sender.extend([p(company.get('name') or 'Votre entreprise', 'name')])
    if company.get('trade_label'):
        sender.append(p(company['trade_label']))
    sender.append(p('\n'.join(filter(None, [company.get('address'), ' '.join(filter(None, [company.get('postcode'), company.get('city')]))]))))
    sender.append(Spacer(1, 10))
    for label, key in [('Tél. : ', 'phone'), ('', 'email'), ('SIRET : ', 'siret')]:
        if company.get(key):
            sender.append(p(label + company[key]))
    if not company.get('siret') and company.get('siren'):
        sender.append(p('SIREN : ' + company['siren']))
    recipient = [p(title.capitalize() + ' n°  ' + number), Spacer(1, 8), p('Date : ' + when(data['date'])), Spacer(1, 15),
                 p(client.get('name') or 'Nom du client', 'bold')]
    for line in [client.get('contact'), client.get('address'), ' '.join(filter(None, [client.get('postcode'), client.get('city')]))]:
        if line:
            recipient.append(p(line))
    for label, key in [('SIREN : ', 'siren'), ('TVA : ', 'vat_number')]:
        if client.get(key):
            recipient.append(p(label + client[key], 'small'))
    header = Table([[sender, recipient]], colWidths=[content * .51, content * .49])
    header.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    story.extend([header, Spacer(1, 17), p(title, 'heading'), Spacer(1, 13)])
    dates = []
    if document['type'] == 'quote':
        dates.append('Devis valable jusqu’au ' + when(data['valid_until']))
    if data.get('reference'):
        dates.append('Document d’origine : ' + data['reference'])
    if data.get('order_number'):
        dates.append('Bon de commande : ' + data['order_number'])
    dates.append({'services': 'Prestations de services', 'goods': 'Livraisons de biens', 'mixed': 'Biens et services'}[data['operation']])
    story.extend([p(' · '.join(dates), 'small'), Spacer(1, 10)])
    left_width, right_width = content * .79, content * .21
    rows = [[p('Travaux', 'bold'), p('Montant HT', 'rightbold')]]
    global_price = data.get('pricing_mode') == 'global'
    prefixes = []
    if data.get('work_reference'):
        prefixes.append('Référence chantier : ' + data['work_reference'])
    if data.get('title'):
        prefixes.append(data['title'])
    if prefixes:
        rows.append([p('\n\n'.join(prefixes)), ''])
    entries = [entry for entry in data.get('work_entries', []) if entry.strip()]
    if not entries:
        entries = [item['description'] or 'Description des travaux' for item in data['items']]
    display_items = ([{'description': entry, 'net_cents': totals['net_cents']} for entry in entries]
                     if global_price else data['items'])
    first_work_row = len(rows)
    for index, item in enumerate(display_items):
        text = item['description'] or 'Description des travaux'
        description = p(text)
        box = [description]
        if not global_price:
            rate = format(Decimal(item['vat']).normalize(), 'f').replace('.', ',')
            box.extend([Spacer(1, 5), p('TVA ' + rate + ' %', 'small')])
        amount = p(cash(item['net_cents'], sign), 'right') if not global_price or index==len(display_items)-1 else ''
        rows.append([box, amount])
    last_work_row = len(rows)-1
    table_styles = [('BOX', (0, 0), (-1, -1), .5, rule), ('GRID', (0, 0), (-1, 0), .5, rule),
                    ('LINEBEFORE', (1, 0), (1, -1), .5, rule), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f0f0f0')),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 10), ('RIGHTPADDING', (0, 0), (-1, -1), 10),
                    ('TOPPADDING', (0, 0), (-1, -1), 10), ('BOTTOMPADDING', (0, 0), (-1, -1), 10)]
    if global_price:
        table_styles.append(('VALIGN', (1, last_work_row), (1, last_work_row), 'BOTTOM'))
    else:
        for row_index in range(first_work_row+1, len(rows)):
            table_styles.append(('LINEABOVE', (0, row_index), (-1, row_index), .5, rule))
    def works_table():
        value=Table(rows, colWidths=[left_width, right_width], repeatRows=1, hAlign='LEFT', splitInRow=1)
        value.setStyle(TableStyle(table_styles))
        return value
    table = works_table()
    if global_price or len(display_items)==1:
        _, height = table.wrap(content, 100000)
        extra = max(0, 270-height)
        if extra:
            rows.append([Spacer(1,extra),''])
            table_styles.extend([('TOPPADDING',(0,-1),(-1,-1),0),('BOTTOMPADDING',(0,-1),(-1,-1),0)])
            table = works_table()
    story.append(table)

    summary = [[p('TOTAL H.T.', 'bold'), p(cash(totals['net_cents'], sign), 'rightbold')]]
    for line in totals['breakdown']:
        vat = format(Decimal(line['rate']).normalize(), 'f').replace('.', ',')
        summary.append([p('T.V.A. ' + vat + ' %'), p(cash(line['vat_cents'], sign), 'right')])
    summary.append([p('TOTAL T.T.C.', 'bold'), p(cash(totals['total_cents'], sign), 'rightbold')])
    if document['type'] == 'invoice':
        summary.extend([[p('ACOMPTE REÇU'), p(cash(data.get('advance_cents', 0)), 'right')],
                        [p('SOLDE À PAYER', 'bold'), p(cash(totals['total_cents'] - data.get('advance_cents', 0)), 'rightbold')]])
    elif document['type'] == 'credit':
        summary.append([p('TOTAL DE L’AVOIR', 'bold'), p(cash(totals['total_cents'], -1), 'rightbold')])
    total_width = content * .46
    summary_table = Table(summary, colWidths=[total_width - right_width, right_width])
    summary_table.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), .5, rule), ('LEFTPADDING', (0, 0), (-1, -1), 8),
                                      ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('TOPPADDING', (0, 0), (-1, -1), 9),
                                      ('BOTTOMPADDING', (0, 0), (-1, -1), 9), ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#f4f4f4'))]))
    payment = [p('CONDITIONS DE RÈGLEMENT', 'bold'), Spacer(1, 10)]
    for line in [company.get('payment_terms'), company.get('bank_name'),
                 ('IBAN : ' + company['iban']) if company.get('iban') else '', ('BIC : ' + company['bic']) if company.get('bic') else '',
                 ('Acompte : ' + data['advance_reference']) if data.get('advance_cents') and data.get('advance_reference') else '']:
        if line:
            payment.append(p(line, 'small'))
    bottom = Table([[payment, summary_table]], colWidths=[content - total_width, total_width])
    bottom.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), .5, rule), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                               ('LEFTPADDING', (0, 0), (0, 0), 11), ('RIGHTPADDING', (0, 0), (0, 0), 11),
                               ('TOPPADDING', (1, 0), (1, 0), 0), ('BOTTOMPADDING', (1, 0), (1, 0), 0),
                               ('LEFTPADDING', (1, 0), (1, 0), 0), ('RIGHTPADDING', (1, 0), (1, 0), 0)]))
    after = [bottom, Spacer(1, 13)]
    vat_note = "Option pour le paiement de la taxe d'après les débits." if company.get('vat_debits') else company.get('vat_note', '')
    vat_line = custom_vat or ' · '.join(filter(None, [('N° TVA intracommunautaire : ' + company['vat_number']) if company.get('vat_number') else '', vat_note]))
    if vat_line:
        after.extend([p(vat_line, 'custom_vat' if custom_vat else 'center'), Spacer(1, 6 if custom_vat else 9)])
    penalties = []
    if not custom_payment and client['type'] == 'business' and document['type'] != 'credit':
        if company.get('late_rate'):
            penalties.append('En cas de retard de paiement : ' + company['late_rate'] + '. Pénalités exigibles dès le lendemain de l’échéance, sans rappel.')
        penalties.append('Indemnité forfaitaire pour frais de recouvrement : 40 € (art. L441-10 et D441-5 du Code de commerce).')
    if not custom_payment and company.get('discount_terms'):
        penalties.append(company['discount_terms'])
    if custom_payment:
        after.append(p(custom_payment, 'custom_payment'))
    elif penalties:
        after.append(p(' '.join(penalties), 'small'))
    story.append(KeepTogether(after))
    for label, value in [('Informations complémentaires', data.get('notes')), ('Exonération / taux nul', data.get('zero_vat_reason')),
                         ('Garantie légale', data.get('consumer_warranty')), ('Livraison', client.get('delivery_address')),
                         ('Mentions propres à l’activité', company.get('legal_notes'))]:
        if value:
            story.extend([Spacer(1, 9), p(label, 'bold'), p(value, 'small')])
    if document['type'] == 'quote':
        signature = Table([[[p('Bon pour accord - Date, nom et signature du client'), Spacer(1, 26)]]], colWidths=[content])
        signature.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), .5, rule), ('TOPPADDING', (0, 0), (-1, -1), 10), ('LEFTPADDING', (0, 0), (-1, -1), 10)]))
        story.extend([Spacer(1, 14), KeepTogether([signature])])
    result = io.BytesIO()
    # Platypus adds six points of frame padding on both sides.
    pdf = SimpleDocTemplate(result, pagesize=A4, topMargin=32, bottomMargin=64, leftMargin=margin - 6, rightMargin=margin - 6,
                            title=title + ' ' + number, author=company.get('name', ''), creator='Facto - modèle chantier')
    pdf.build(story, canvasmaker=NumberedCanvas)
    return result.getvalue()
