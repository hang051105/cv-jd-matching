"""Field-preserving formatting cleanup; separate normalization for exact dedup."""

import hashlib
import html
import json
import re
import unicodedata
from html.parser import HTMLParser

FIELDS = ('title', 'description', 'requirements')


class TextHTML(HTMLParser):
    BLOCK = {'p', 'div', 'section', 'article', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'tr', 'blockquote', 'pre'}
    INLINE = {'span', 'b', 'strong', 'i', 'em', 'u', 'a', 'font', 'small', 's', 'strike', 'code', 'sup', 'sub'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.suppressed = None

    def handle_starttag(self, tag, attrs):
        if self.suppressed:
            return
        if tag in {'script', 'style'}:
            self.suppressed = tag
        elif tag in self.BLOCK or tag in {'br', 'hr'}:
            self.parts.append('\n\n' if tag in {'p', 'section', 'article'} else '\n')
        elif tag in {'td', 'th'}:
            self.parts.append('\t')
        elif tag not in self.INLINE and tag != 'img':
            self.parts.append(self.get_starttag_text())
        elif tag == 'img':
            self.parts.append(dict(attrs).get('alt') or '')

    def handle_endtag(self, tag):
        if self.suppressed:
            if tag == self.suppressed:
                self.suppressed = None
            return
        if tag in self.BLOCK:
            self.parts.append('\n\n' if tag in {'p', 'section', 'article'} else '\n')
        elif tag in {'td', 'th'}:
            self.parts.append('\t')
        elif tag not in self.INLINE and tag not in {'br', 'hr', 'img'}:
            self.parts.append(f'</{tag}>')

    def handle_data(self, data):
        if not self.suppressed:
            self.parts.append(data)


def clean_text(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError('Raw text must be string or null')
    text = html.unescape(value.replace('\r\n', '\n').replace('\r', '\n'))
    parser = TextHTML()
    parser.feed(text)
    parser.close()
    text = unicodedata.normalize('NFC', ''.join(parser.parts))
    text = ''.join(c for c in text if c in '\n\t' or unicodedata.category(c) != 'Cc')
    text = '\n'.join(re.sub(r'[^\S\n]+', ' ', line).strip() for line in text.split('\n'))
    return re.sub(r'\n{4,}', '\n\n\n', text).strip()


def clean_record(record):
    result = {key: record[key] for key in ('source_id', 'source_row_index', 'source_record_id', 'role_groups', 'selection_source', 'selection_reason')}
    for field in FIELDS:
        result[field + '_raw'] = record[field]
        result[field + '_clean'] = clean_text(record[field])
    values = [result[field + '_clean'] or '' for field in FIELDS]
    result['content_clean'] = '\n\n'.join(f'[{field.upper()}]\n{value}' for field, value in zip(FIELDS, values))
    # JSON array preserves field boundaries, unlike concatenation with delimiters.
    normalized = [' '.join(unicodedata.normalize('NFKC', value).casefold().split()) for value in values]
    result['dedup_text'] = json.dumps(normalized, ensure_ascii=False, separators=(',', ':'))
    result['content_hash'] = hashlib.sha256(result['dedup_text'].encode('utf-8')).hexdigest()
    return result
