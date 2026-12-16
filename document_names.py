"""Names for new invoice exports, independent of accounting numbering."""
import re


def site_city(reference):
    reference = ' '.join(str(reference or '').split())
    first, _, rest = reference.partition(' ')
    return rest if re.fullmatch(r'(?=.*\d)[A-Za-z0-9][A-Za-z0-9._/-]*', first) else reference


def invoice_export_details(raw):
    if not isinstance(raw, dict):
        raise ValueError('Renseignez le numéro et la ville pour le nom du fichier.')
    number = str(raw.get('number') or '').strip()
    if not re.fullmatch(r'[0-9]{1,80}', number):
        raise ValueError('Renseignez le numéro du fichier (80 chiffres maximum).')
    city = ' '.join(str(raw.get('city') or '').split())
    city = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', city).strip(' .')
    if not city or len(city) > 120:
        raise ValueError('Renseignez la ville du chantier (120 caractères maximum).')
    return {'number': number, 'city': city}


def invoice_export_filename(data):
    details = data.get('invoice_export')
    if not details:
        return ''  # Existing invoices keep their original export conventions.
    details = invoice_export_details(details)
    return 'Facture Client-Exemple '+details['number']+' '+details['city']+'.pdf'
