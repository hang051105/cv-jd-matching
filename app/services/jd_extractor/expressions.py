"""Keep unclear grouping explicit; never infer AND precedence for mixed lists."""
import re

from .relations import ONE_OF

from app.domain.requirement import ExpressionType, RequirementAtom, RequirementExpression, MentionQualifier

def parenthetical_groups(text):
    """Balanced scopes, outer first; offsets remain in the original text."""
    stack=[];spans=[]
    for i,char in enumerate(text):
        if char=='(':stack.append(i)
        elif char==')' and stack:spans.append((stack.pop(),i+1))
    pattern=re.compile(r'[\s\S]*')
    return [pattern.match(text,a,b) for a,b in sorted(spans)]


def build_expression(text: str, atoms: list[RequirementAtom], ranges: list[tuple[int, int]],
                     *, ambiguous: bool = False) -> RequirementExpression:
    children = [RequirementExpression(type=ExpressionType.ATOM, atom_id=a.id) for a in atoms]
    if ambiguous:
        return RequirementExpression(type=ExpressionType.AMBIGUOUS, children=children, source_text=text)
    if not atoms:
        return RequirementExpression(type=ExpressionType.AMBIGUOUS, source_text=text)
    from .relations import counted_source_members
    counted=counted_source_members(text,ranges)
    if counted:
        amount,members=counted
        scopes=[[i for i,(a,b) in enumerate(ranges) if left<=a and b<=right]
                for left,right in members]
        assigned=[i for scope in scopes for i in scope]
        if amount>len(members) or any(not s for s in scopes) or sorted(assigned)!=list(range(len(atoms))):
            return RequirementExpression(type=ExpressionType.AMBIGUOUS,children=children,source_text=text)
        groups=[]
        for (left,right),indices in zip(members,scopes):
            local_text=text[left:right]
            # User policy: named examples may prove their owning field through
            # actual local usage. The grouped matcher enforces that evidence
            # gate; this is not an ordinary flat count of examples.
            if '(' in local_text:
                constrained=any(atoms[i].numeric_constraint or atoms[i].skill_duration
                    or atoms[i].experience_constraint for i in indices)
                denied=bool(re.search(r'(?i)\b(?:not|without|must|required|không|bắt buộc)\b',local_text))
                kind=ExpressionType.AMBIGUOUS if constrained or denied else ExpressionType.ANY_OF
                group=RequirementExpression(type=kind,
                    children=[children[i] for i in indices],source_text=local_text)
            else:
                group=build_expression(local_text,[atoms[i] for i in indices],
                    [(ranges[i][0]-left,ranges[i][1]-left) for i in indices])
            groups.append(group)
        return RequirementExpression(type=ExpressionType.AT_LEAST_N,min_count=amount,
                                     children=groups,source_text=text)
    from .constraints import DURATION
    duration_spans=[m.span() for m in DURATION.finditer(text)]
    def source_gap(a,b):
        chars=list(text[a:b])
        for left,right in duration_spans:
            x,y=max(a,left),min(b,right)
            if x<y:chars[x-a:y-a]=[' ']*(y-x)
        return ''.join(chars)
    bare_count = re.search(r'\b(?:at least|minimum(?: of)?|ít nhất|tối thiểu)\s+(?P<n>[2-9]|two|three|four|five|hai|ba|bốn|năm)\s+(?:of|trong)\s+', text, re.I)
    if bare_count and bare_count.end() <= ranges[0][0] and '(' not in text[bare_count.start():]:
        word = bare_count['n'].casefold()
        count = int(word) if word.isdigit() else {'two':2,'three':3,'four':4,'five':5,'hai':2,'ba':3,'bốn':4,'năm':5}[word]
        return RequirementExpression(type=ExpressionType.AT_LEAST_N, min_count=count, children=children, source_text=text) if count <= len(children) else RequirementExpression(type=ExpressionType.AMBIGUOUS, children=children, source_text=text)
    # Parse actual parenthesized list scope before inspecting outer conjunctions.
    # Abbreviations with fewer than two distinct atoms are not choice groups.
    for group in parenthetical_groups(text):
        indices = [i for i, (a, b) in enumerate(ranges) if group.start() < a and b < group.end()]
        if len(indices) < 2 or indices != list(range(indices[0], indices[-1]+1)):
            continue
        prefix_count=re.search(r'\b(?:at least|minimum(?: of)?|ít nhất|tối thiểu)\s+(?:[2-9]|two|three|four|five|hai|ba|bốn|năm)\b[^()]*$', text[:group.start()], re.I)
        if prefix_count and not any(a<=prefix_count.start()<b for a,b in duration_spans):
            continue
        left, right = indices[0], indices[-1]
        inside = text[group.start()+1:group.end()-1]
        inner_ranges = [(a-group.start()-1, b-group.start()-1) for a,b in ranges[left:right+1]]
        inner = build_expression(inside, atoms[left:right+1], inner_ranges)
        prefix = text[:group.start()]
        one = re.search(r'\b(?:(?:at least|ít nhất|tối thiểu)\s+(?:one|1|một)|(?:and|và)\s+(?:one|1|một))\b[^();]*$', prefix, re.I)
        if one:
            inner = RequirementExpression(type=ExpressionType.ANY_OF,
                children=[RequirementExpression(type=ExpressionType.ATOM, atom_id=a.id) for a in atoms[left:right+1]], source_text=group.group())
        if (left > 0 and re.match(r'(?i)^\s*(?:or|hoặc)\b', inside)
                and not text[ranges[left-1][1]:group.start()].strip()):
            # A (or B and C) means A OR (B AND C), not A AND (B AND C).
            inner = RequirementExpression(type=ExpressionType.ANY_OF,
                children=[children[left-1], inner], source_text=text[ranges[left-1][0]:group.end()])
            left -= 1
            group_start = ranges[left][0]
        else:
            group_start = group.start()
        collapsed = [*atoms[:left], atoms[left], *atoms[right+1:]]
        spans = [*ranges[:left], (group_start, group.end()), *ranges[right+1:]]
        outer = build_expression(text, collapsed, spans)
        def substitute(node):
            if node.type == ExpressionType.ATOM and node.atom_id == atoms[left].id:
                return inner
            return node.model_copy(update={'children': [substitute(c) for c in node.children]})
        return substitute(outer)
    opened = {i for i,a in enumerate(atoms) if a.qualifier == MentionQualifier.EQUIVALENT_ALLOWED or (a.category.value=='education' and a.qualifier==MentionQualifier.RELATED_ALLOWED)}
    # Scope equivalence by source syntax before building the outer relation.
    # Descriptive list bridges do not shrink an open list to its final member.
    from .relations import open_choice_runs
    open_runs = open_choice_runs(text, ranges, opened)
    if open_runs == [(0, len(atoms) - 1)]:
        return RequirementExpression(type=ExpressionType.OPEN_ANY_OF, children=children, source_text=text)
    if any(right > left for left, right in open_runs):
        # Collapse each scoped list to one expression, retaining its original
        # source interval. Reuse the same outer relation rules for other peers.
        collapsed_atoms, collapsed_ranges, replacements = [], [], {}
        by_start = {left: right for left, right in open_runs}
        i = 0
        while i < len(atoms):
            right = by_start.get(i, i)
            collapsed_atoms.append(atoms[i].model_copy(update={'qualifier': MentionQualifier.NORMAL}))
            collapsed_ranges.append((ranges[i][0], ranges[right][1]))
            if i in by_start:
                replacements[atoms[i].id] = RequirementExpression(type=ExpressionType.OPEN_ANY_OF,
                    children=children[i:right+1], source_text=text[ranges[i][0]:ranges[right][1]])
            i = right + 1
        outer = build_expression(text, collapsed_atoms, collapsed_ranges)
        def replace(node):
            if node.type == ExpressionType.ATOM:
                return replacements.get(node.atom_id, node)
            return node.model_copy(update={'children': [replace(c) for c in node.children]})
        return replace(outer)
    children = [RequirementExpression(type=ExpressionType.OPEN_ANY_OF, children=[child],
                    source_text=text[ranges[i][0]:ranges[i][1]]) if i in opened else child
                for i, child in enumerate(children)]
    if len(atoms) == 1:
        return children[0].model_copy(update={'source_text': text})
    # A pair of adjacent modifiers shares the preceding head: "... A or B".
    # Preserve that local alternative outside independent duration requirements.
    adjacent_gaps=[source_gap(b,c) for (_,b),(c,_) in zip(ranges,ranges[1:])]
    for i,gap in enumerate(adjacent_gaps):
        if i>0 and not adjacent_gaps[i-1].strip() and re.fullmatch(r'\s*(?:hoặc|or)\s*',gap,re.I):
            core=RequirementExpression(type=ExpressionType.ANY_OF,children=children[i:i+2])
            return RequirementExpression(type=ExpressionType.ALL_OF,children=[*children[:i],core,*children[i+2:]],source_text=text)
    count = next((m for m in re.finditer(r'\b(?:at least|minimum(?: of)?|ít nhất|tối thiểu)\s+(?P<count>[2-9]|two|three|four|five|hai|ba|bốn|năm)\b(?!\s*(?:năm|years?|tháng|months?)\b)[^()]{0,80}\(', text, re.I)
        if not any(a<m.end('count') and m.start('count')<b for a,b in duration_spans)),None)
    if count:
        amount = {'two': 2, 'three': 3, 'four': 4, 'five': 5, 'hai': 2, 'ba': 3, 'bốn': 4, 'năm': 5}.get(count['count'].casefold(), None)
        amount = amount or int(count['count'])
        options = next((m for m in re.finditer(r'\([^()]+\)', text) if m.start() >= count.end() - 1), None)
        indices = [i for i, (a, b) in enumerate(ranges) if options and options.start() < a and b < options.end()]
        if amount <= len(indices) and all(atoms[i].category.value == 'technical' for i in indices):
            core = RequirementExpression(type=ExpressionType.AT_LEAST_N,
                children=[children[i] for i in indices], min_count=amount, source_text=text)
            rest = [child for i, child in enumerate(children) if i not in indices]
            return core if not rest else RequirementExpression(
                type=ExpressionType.ALL_OF, children=[*rest, core], source_text=text)
        # Unsupported or unrecognised count scope must stay reviewable.
        return RequirementExpression(type=ExpressionType.AMBIGUOUS, children=children, source_text=text)
    # Explicit "at least one ... (...) and one ... (...)" lists have their
    # own scope. Never flatten the alternatives into mandatory technologies.
    groups = []
    covered = set()
    previous_end = 0
    for match in re.finditer(r'\([^()]+\)', text):
        prefix = text[previous_end:match.start()]
        if re.search(r'\b(?:tối thiểu|ít nhất|at least)\s*(?:1|một|one)\b|\b(?:và|and)\s*(?:1|một|one)\b', prefix, re.I):
            indices = [i for i, (a, b) in enumerate(ranges) if match.start() < a and b < match.end()]
            if indices:
                groups.append(RequirementExpression(type=ExpressionType.ANY_OF,
                    children=[children[i] for i in indices], source_text=match.group()))
                covered.update(indices)
        previous_end = match.end()
    if groups:
        if len(covered) == len(atoms):
            return groups[0] if len(groups) == 1 else RequirementExpression(
                type=ExpressionType.ALL_OF, children=groups, source_text=text)
        return RequirementExpression(type=ExpressionType.AMBIGUOUS, children=children, source_text=text)
    choice = ONE_OF.search(text)
    if choice:
        # A prefix scopes the full list, including its final enumerating "và".
        # A mid-clause cue needs review rather than an invented AND precedence.
        kind = ExpressionType.ANY_OF if choice.end() <= ranges[0][0] else ExpressionType.AMBIGUOUS
        return RequirementExpression(type=kind, children=children, source_text=text)
    gaps = [source_gap(b,c) for (_, b), (c, _) in zip(ranges, ranges[1:])]
    gaps = [re.sub(r'(?:(?:hoặc|or)\s+)?(?:(?:công nghệ|công cụ|technology|tool)\s+)?(?:tương đương|equivalent)\b','',g,flags=re.I)
            if i in opened else g for i,g in enumerate(gaps)]
    # Slash alternatives are local: SQL/NoSQL, Git means (SQL OR NoSQL) AND Git.
    if any(re.fullmatch(r'\s*/\s*', gap) for gap in gaps) and not any(re.search(r'\b(?:or|hoặc|hay)\b', gap, re.I) for gap in gaps):
        groups, run = [], [children[0]]
        for gap, child in zip(gaps, children[1:]):
            if re.fullmatch(r'\s*/\s*', gap):
                run.append(child)
            else:
                groups.append(run[0] if len(run) == 1 else RequirementExpression(type=ExpressionType.ANY_OF, children=run))
                run = [child]
        groups.append(run[0] if len(run) == 1 else RequirementExpression(type=ExpressionType.ANY_OF, children=run))
        return groups[0] if len(groups) == 1 else RequirementExpression(type=ExpressionType.ALL_OF, children=groups, source_text=text)
    # 23/11/2026: a slash inside intervening prose ('Python cơ bản: đọc/ghi file,
    # gọi API') joins two words of that prose, not the named neighbours.
    def alternative(g):
        return bool(re.search(r'\b(?:or|hoặc|hay)\b', g, re.I) or re.fullmatch(r'\s*/\s*', g))
    has_or = any(alternative(g) for g in gaps)
    has_and = any(re.search(r'\b(?:and|và)\b|&', g, re.I) for g in gaps)
    if has_or and has_and:
        kind = ExpressionType.AMBIGUOUS
    elif has_or and all(alternative(g) or re.search(r',', g) for g in gaps):
        kind = ExpressionType.ANY_OF
    elif not has_or:
        kind = ExpressionType.ALL_OF
    elif all(a.category.value == 'education' for a in atoms) and re.search(r'\b(?:ngành|major|degree|tốt nghiệp)\b', text, re.I):
        kind = ExpressionType.ALL_OF
    else:
        kind = ExpressionType.AMBIGUOUS
    return RequirementExpression(type=kind, children=children, source_text=text)



def group_experience_conditions(node, atoms, mentions):
    """Keep role/year conditions outside a separately editable domain group."""
    atom_map = {a.id: a for a in atoms}
    mention_map = {m.id: m for m in mentions}
    def ids(n):
        return [n.atom_id] if n.type == 'ATOM' else [aid for child in n.children for aid in ids(child)]
    industries = {a.id for a in atoms if a.category == 'experience' and not a.experience_constraint
        and a.mention_ids and all(mention_map[mid].entity_type == 'INDUSTRY' for mid in a.mention_ids)}
    def group(n):
        if n.type == 'ATOM': return n
        children = [group(child) for child in n.children]
        if n.type in ('ANY_OF', 'OPEN_ANY_OF'):
            from app.services.experience_scope import mixed_experience_choice
            if mixed_experience_choice(n, atom_map, mention_map):
                fields = [child for child in children if all(aid in industries for aid in ids(child))]
                other = [child for child in children if child not in fields]
                if fields and other:
                    return RequirementExpression(type=ExpressionType.ALL_OF, source_text=n.source_text,
                        children=[*other, n.model_copy(update={'children': fields})])
            return n.model_copy(update={'children': children})
        if not all(atom_map[aid].category == 'experience' for aid in ids(n)):
            return n.model_copy(update={'children': children})
        fields = [child for child in children if child.type == 'ATOM' and child.atom_id in industries]
        other = [child for child in children if child not in fields]
        if not fields or not other:
            return n.model_copy(update={'children': children})
        return RequirementExpression(type=ExpressionType.ALL_OF, source_text=n.source_text,
            children=[*other, n.model_copy(update={'children': fields})])
    return group(node)


def group_education_conditions(node, atoms, mentions):
    """Keep specialization editable separately from degree without changing qualifiers."""
    mention_map = {m.id: m for m in mentions}
    majors = {a.id for a in atoms if a.category == 'education' and a.mention_ids
        and all(mention_map[mid].entity_type == 'MAJOR' for mid in a.mention_ids)}
    atom_map = {a.id: a for a in atoms}
    # An explicit specialization cue separates two requirements even when an
    # earlier OR belongs to the degree list. Do not apply this to degree OR
    # experience or to mixed choices without an explicit source boundary.
    source = node.source_text or ''
    cue = re.search(r'\b(?:chuyên ngành|các ngành|majoring in|major(?:s)?(?: in)?|speciali[sz]ation(?: in)?)\b', source, re.I)
    if not cue:
        from .source_frames import degree_field_cue
        cue=degree_field_cue(source)
    from .eligibility_policy import degree_student_alternative
    student_major=re.search(r'(?i)\(\s*or\s+(?:a\s+)?final[- ]year student\s*\)\s+(?P<major>in)\b',source)
    if not cue and degree_student_alternative(source) and student_major:
        # Match offsets must remain in the original source coordinate system.
        cue=next((m for m in re.finditer(r'\bin\b',source,re.I) if m.start()==student_major.start('major')),None)
    degree_atoms = [a for a in atoms if a.category == 'education' and a.mention_ids
        and all(mention_map[mid].entity_type == 'DEGREE' for mid in a.mention_ids)]
    major_atoms = [a for a in atoms if a.id in majors]
    # An explicitly open field list belongs to the graduation predicate. The
    # OR between student/graduate statuses is not an AND between field lines.
    if (major_atoms and len(major_atoms)==len(atoms) and len(major_atoms)>1
            and re.match(r'(?i)^\s*(?:final[- ]year student\s+or\s+recent\s+)?graduates?\s+in\s*:',source)
            and re.search(r'(?i)\bor\s+related\s+fields?\s*[.]?\s*$',source)
            and not re.search(r'(?i)\band\b',source)):
        return RequirementExpression(type=ExpressionType.OPEN_ANY_OF,
            children=[RequirementExpression(type=ExpressionType.ATOM,atom_id=a.id) for a in major_atoms],source_text=source)
    # Vietnamese specialization may precede its minimum degree: graduation
    # in X (or related fields), from diploma level. The local OR belongs to
    # the specialization; it cannot make the degree an alternative to X.
    origins = [e.start for a in atoms for e in a.evidence if e.text == source]
    if (origins and degree_atoms and major_atoms and len(degree_atoms) + len(major_atoms) == len(atoms)
            and re.match(r'(?i)^\s*tốt nghiệp\s+(?:(?:chuyên|các)\s+)?ngành\b', source)):
        origin = min(origins)
        first_degree = min(mention_map[mid].evidence.start for a in degree_atoms for mid in a.mention_ids) - origin
        boundary = re.search(r'(?i)\btừ\s*$', source[:first_degree])
        if boundary and all(mention_map[mid].evidence.end <= origin + boundary.start()
                            for a in major_atoms for mid in a.mention_ids):
            def local(items, start, end):
                ranges = [(min(mention_map[mid].evidence.start for mid in a.mention_ids)-origin-start,
                           max(mention_map[mid].evidence.end for mid in a.mention_ids)-origin-start) for a in items]
                return build_expression(source[start:end], items, ranges)
            return RequirementExpression(type=ExpressionType.ALL_OF, source_text=source,
                children=[local(major_atoms, 0, boundary.start()),
                          local(degree_atoms, boundary.start(), len(source))])
    # In "degree ... with X major", the major cue follows X. The explicit
    # "with" introduces specialization; it does not make X a degree alternative.
    suffix = re.search(r'(?i)\bwith\s+[^.;\n]{1,100}\s+major\b', source)
    if suffix and cue and cue.start() >= suffix.start():
        cue = suffix
    if cue and degree_atoms and major_atoms and len(degree_atoms) + len(major_atoms) == len(atoms):
        # Mention evidence is absolute; the common clause origin recovers the
        # cue's source coordinates without trusting list order alone.
        origins = [e.start for a in atoms for e in a.evidence if e.text == source]
        if origins:
            boundary = min(origins) + cue.start()
            if (all(mention_map[mid].evidence.end <= boundary for a in degree_atoms for mid in a.mention_ids)
                    and all(mention_map[mid].evidence.start >= boundary for a in major_atoms for mid in a.mention_ids)):
                def choices(items, text, equivalent=False, specialization=False):
                    children = [RequirementExpression(type=ExpressionType.ATOM, atom_id=a.id) for a in items]
                    if specialization and re.search(r'(?i)\b(?:and|và)\b',text):
                        # A local AND remains mandatory, even if degree level
                        # used 'or above'. Let the existing local parser retain
                        # mixed AND/OR ambiguity instead of flattening the list.
                        origin=min(origins)+cue.start()
                        ranges=[(min(mention_map[mid].evidence.start for mid in a.mention_ids)-origin,
                                 max(mention_map[mid].evidence.end for mid in a.mention_ids)-origin) for a in items]
                        return build_expression(text,items,ranges)
                    kind = ExpressionType.OPEN_ANY_OF if equivalent else ExpressionType.ANY_OF
                    if len(children) == 1 and not equivalent and not specialization:
                        return children[0]
                    if len(children) == 1 and specialization and not equivalent:
                        kind = ExpressionType.ALL_OF
                    return RequirementExpression(type=kind, children=children, source_text=text)
                degree_text, major_text = source[:cue.start()], source[cue.start():]
                return RequirementExpression(type=ExpressionType.ALL_OF, source_text=source, children=[
                    choices(degree_atoms, degree_text, bool(re.search(r'\b(?:tương đương|equivalent)\b', degree_text, re.I))),
                    choices(major_atoms, major_text, any(a.qualifier in (MentionQualifier.EQUIVALENT_ALLOWED,
                        MentionQualifier.RELATED_ALLOWED) for a in major_atoms), specialization=True)])
    def only_major(n):
        if n.type == 'ATOM':
            return n.atom_id if n.atom_id in majors else None
        if n.type == 'OPEN_ANY_OF' and len(n.children) == 1:
            return only_major(n.children[0])
        return None
    def group(n):
        if n.type == 'ATOM':
            return n
        children = [group(child) for child in n.children]
        fields = [child for child in children if only_major(child)]
        other = [child for child in children if child not in fields]
        if n.type != 'ALL_OF' or not fields or not other:
            return n.model_copy(update={'children': children})
        if len(fields) > 1 and re.search(r'\b(?:hoặc|or)\b', n.source_text or '', re.I):
            alternatives = [RequirementExpression(type=ExpressionType.ATOM, atom_id=only_major(child)) for child in fields]
            open_choice = any(atom_map[only_major(child)].qualifier == MentionQualifier.EQUIVALENT_ALLOWED for child in fields)
            kind = ExpressionType.OPEN_ANY_OF if open_choice else ExpressionType.ANY_OF
            return n.model_copy(update={'children': [*other, RequirementExpression(
                type=kind, children=alternatives, source_text=n.source_text)]})
        if len(fields) == 1 and fields[0].type == ExpressionType.OPEN_ANY_OF:
            return n.model_copy(update={'children': [*other, fields[0]]})
        return n.model_copy(update={'children': [*other, RequirementExpression(
            type=ExpressionType.ALL_OF, children=fields, source_text=n.source_text)]})
    return group(node)
