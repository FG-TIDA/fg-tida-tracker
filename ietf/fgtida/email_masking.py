"""Hide personal e-mail addresses on every page of the platform.

Contribution metadata, liaison statements, document previews and extracted
text contain the e-mail addresses of their authors and contacts. No visitor,
signed in or not, sees them: each address is replaced by ``(e-mail hidden)``
and ``mailto:`` links to it are removed. Only these addresses are shown:

- the FG-TIDA Secretariat address and any listed in ``FGTIDA_PUBLIC_EMAILS``;
- mailing lists: each FG-TIDA group's list address, the platform's other
  mailing lists, and any address at a mailing-list domain
  (``FGTIDA_PUBLIC_EMAIL_DOMAINS``, by default ``lists.itu.int``).

Form fields are left as they are, so people can still sign in, reset a
password and keep their own account details: an ``<input>`` value or a
``<textarea>`` holds what the person typed or will submit, and hiding it would
save the placeholder instead. The Django administration (``/admin/``), used by
staff to manage accounts, is not changed either. Original files offered for
download are not changed.
"""
import re
from urllib.parse import unquote

from django.conf import settings

HIDDEN = '(e-mail hidden)'
EMAIL = re.compile(r'(?<![\w.%+-])([A-Za-z0-9][A-Za-z0-9._%+-]{0,63})@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24})(?![\w-])')
MAILTO = re.compile(r'href=(["\'])mailto:([^"\']*)\1', re.IGNORECASE)
# Form fields the person edits or submits: kept as they are.
FORM_FIELDS = re.compile(r'<input\b[^>]*>|<textarea\b[^>]*>.*?</textarea\s*>', re.IGNORECASE | re.DOTALL)
MASKED_TYPES = {'text/html', 'text/plain', 'application/xhtml+xml', 'application/json', 'text/csv', 'text/calendar'}
EXEMPT_PREFIXES = ('/admin/',)


LIST_CACHE_KEY = 'fgtida:public-list-addresses'


def mailing_list_addresses():
    """Group list addresses and other mailing lists: public by nature."""
    from django.core.cache import cache
    found = cache.get(LIST_CACHE_KEY)
    if found is None:
        found = set()
        try:
            from . import core
            found.update(core.groups().exclude(list_email='').values_list('list_email', flat=True))
            from ietf.mailinglists.models import NonWgMailingList
            found.update(f'{name}@{domain}' for name, domain in NonWgMailingList.objects.values_list('name', 'domain'))
        except Exception:  # No database (for example during start-up checks).
            return set()
        found = {address.strip().casefold() for address in found if address and '@' in address}
        cache.set(LIST_CACHE_KEY, found, 300)
    return found


def clear_list_cache(**kwargs):
    from django.core.cache import cache
    cache.delete(LIST_CACHE_KEY)


def public_domains():
    domains = getattr(settings, 'FGTIDA_PUBLIC_EMAIL_DOMAINS', None)
    if domains is None:
        domains = ['lists.itu.int']
    return {domain.strip().casefold().lstrip('@') for domain in domains if domain.strip()}


class PublicAddresses(set):
    """Addresses shown on the site; mailing-list domains match any address."""
    def __init__(self, addresses, domains):
        super().__init__(addresses)
        self.domains = domains

    def __contains__(self, address):
        address = address.casefold()
        return set.__contains__(self, address) or address.rsplit('@', 1)[-1] in self.domains


def public_addresses():
    addresses = {getattr(settings, 'SECRETARIAT_SUPPORT_EMAIL', ''), 'tsbfgtida@itu.int'}
    addresses.update(getattr(settings, 'FGTIDA_PUBLIC_EMAILS', []) or [])
    addresses = {address.casefold() for address in addresses if address}
    return PublicAddresses(addresses | mailing_list_addresses(), public_domains())


def without_addresses(text):
    """Text with personal addresses removed entirely (for names shown in metadata)."""
    allowed = public_addresses()
    text = EMAIL.sub(lambda match: match.group(0) if match.group(0) in allowed else '', text or '')
    text = re.sub(r'(?i)\b(e-?mail|courriel|tel\.?)\s*:\s*(?=[,;)]|$)', '', text)
    text = re.sub(r'\(\s*\)|<\s*>|\[\s*\]', '', text)
    return re.sub(r'(?<!\s)\s*[,;:]\s*$', '', re.sub(r'\s{2,}', ' ', text)).strip(' ,;:')


def _mask_text(text, allowed):
    def unlink(match):
        target = unquote(match.group(2).split('?', 1)[0]).strip()
        return match.group(0) if target.casefold() in allowed else 'href="#" aria-disabled="true"'

    def hide(match):
        return match.group(0) if match.group(0).casefold() in allowed else HIDDEN

    return EMAIL.sub(hide, MAILTO.sub(unlink, text))


def mask(text, allowed=None):
    allowed = public_addresses() if allowed is None else allowed
    pieces, start = [], 0
    for field in FORM_FIELDS.finditer(text):
        pieces.append(_mask_text(text[start:field.start()], allowed))
        pieces.append(field.group(0))
        start = field.end()
    pieces.append(_mask_text(text[start:], allowed))
    return ''.join(pieces)


class EmailMaskingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(EXEMPT_PREFIXES):
            return response
        if getattr(response, 'streaming', False) or response.has_header('Content-Disposition'):
            return response
        content_type = response.get('Content-Type', '').split(';', 1)[0].strip().lower()
        if content_type not in MASKED_TYPES or b'@' not in response.content:
            return response
        charset = response.charset or 'utf-8'
        text = response.content.decode(charset, 'replace')
        masked = mask(text)
        if masked != text:
            response.content = masked.encode(charset)
            if response.has_header('Content-Length'):
                response['Content-Length'] = str(len(response.content))
            if response.has_header('ETag'):
                del response['ETag']
        return response
