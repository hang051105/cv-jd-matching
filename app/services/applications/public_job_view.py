"""Read-only public presentation of the published source and reviewed clauses."""
from app.domain.document import ParsedDocument
from app.services.jd_extractor.structure import segment

KINDS = {
    'description': 'overview', 'responsibilities': 'description',
    'benefits': 'benefits', 'information': 'information',
    'requirements': 'requirements', 'technical_skills': 'requirements',
    'soft_skills': 'requirements', 'certification_requirements': 'requirements',
    'industry_requirements': 'requirements', 'preferred': 'requirements',
}

def public_sections(document, version):
    parsed = ParsedDocument(raw_text=document.raw_text, canonical_text=document.canonical_text,
        blocks=document.blocks, sections=document.sections, parsing_method=document.parsing_method)
    groups = {}
    for span in segment(parsed):
        kind = KINDS.get(span.section, 'overview')
        text = parsed.canonical_text[span.start:span.end]
        level = None
        if kind == 'requirements':
            levels = {clause.requiredness.value for clause in version.requirement_clauses
                if any(e.document_id == str(document.id) and e.start < span.end and span.start < e.end
                    for e in clause.evidence)} & {'REQUIRED', 'PREFERRED'}
            if len(levels) == 1:
                level = next(iter(levels))
            elif not levels:
                level = 'PREFERRED' if span.section == 'preferred' else 'REQUIRED'
        item = {'text': text, 'requiredness': level}
        items = groups.setdefault(kind, [])
        if item not in items:
            items.append(item)
    return [{'kind': kind, 'items': items} for kind, items in groups.items()]

def public_metadata(version):
    values = []
    for atom in version.requirement_atoms:
        constraint = atom.experience_constraint
        if constraint is None:
            continue
        duration = constraint.duration
        unit = {'years': 'năm', 'months': 'tháng', 'days': 'ngày'}.get(duration.unit)
        if unit is None:
            continue
        value = format(duration.value, 'g')
        comparator = duration.comparator.value
        if comparator == 'BETWEEN':
            value += ' - ' + format(duration.upper_value, 'g')
        else:
            value = {'GTE': 'Từ ', 'GT': 'Trên ', 'LTE': 'Tối đa ', 'LT': 'Dưới ', 'EQ': ''}[comparator] + value
        text = value + ' ' + unit
        names = {mention.id: mention.canonical_name or mention.surface for mention in version.mentions}
        context = [names[mid] for mid in (constraint.role_mention_id, constraint.industry_mention_id) if mid in names]
        if context:
            text += ' · ' + ' · '.join(context)
        if text not in values:
            values.append(text)
    return [{'label': 'Kinh nghiệm', 'value': '; '.join(values)}] if values else []
