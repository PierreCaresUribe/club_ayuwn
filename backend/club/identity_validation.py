"""Local input validation; no identity-registry or telephone lookup."""
import re
import unicodedata


def name_key(value):
    plain = ''.join(char for char in unicodedata.normalize('NFKD', value.casefold()) if not unicodedata.combining(char))
    words = ''.join(char if char.isalnum() else ' ' for char in plain).split()
    return ' '.join(sorted(words))


def normalize_run(value):
    if value is None or not value.strip():
        return None
    text = value.strip().upper()
    if re.fullmatch(r'[0-9]{1,8}[0-9K]', text):
        body, dv = text[:-1], text[-1]
    elif re.fullmatch(r'(?:[0-9]{1,8}|[0-9]{1,3}(?:\.[0-9]{3}){1,2})-[0-9K]', text):
        body, dv = text.replace('.', '').split('-')
    else:
        raise ValueError('Revisa el formato del RUN, incluido su dígito verificador.')
    if len(body) > 8 or int(body) == 0:
        raise ValueError('El RUN no es válido.')
    body = str(int(body))
    total = sum(int(digit) * (2 + index % 6) for index, digit in enumerate(reversed(body)))
    result = 11 - total % 11
    expected = '0' if result == 11 else 'K' if result == 10 else str(result)
    if dv != expected:
        raise ValueError('El dígito verificador del RUN no es válido.')
    return f'{body}-{dv}'


def normalize_phone(value):
    if not isinstance(value, str) or not re.fullmatch(r'[+0-9 ()-]+', value.strip()):
        raise ValueError('Escribe un teléfono de contacto válido.')
    phone = re.sub(r'[ ()-]', '', value.strip())
    if not re.fullmatch(r'\+?[0-9]{7,15}', phone):
        raise ValueError('El teléfono debe contener entre 7 y 15 dígitos.')
    return phone
