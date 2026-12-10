"""Phase 4B.3 title decisions; authoritative labels take precedence."""

import csv
import re
from dataclasses import replace

from .errors import PipelineError
from .role_discovery import GROUPS
from .role_rule_proposals import propose_title

STATUSES = ('KEEP', 'OUTSIDE', 'NEED_DESCRIPTION')
DECISION_SOURCES = ('HUMAN_REVIEW', 'RULE_V2', 'DISCOVERY_OUTSIDE', 'MISSING_TITLE')
HUMAN_MAPPING = {'TARGET': 'KEEP', 'NON_TARGET': 'OUTSIDE', 'NEED_DESCRIPTION': 'NEED_DESCRIPTION'}


def load_human_labels(path, expected_count):
    labels = {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        required = {'title_normalized', 'human_decision', 'human_role_group'}
        if not required <= set(reader.fieldnames or []):
            raise PipelineError('Human review CSV is missing required columns')
        for row in reader:
            title, decision, group = (row[name] for name in ('title_normalized', 'human_decision', 'human_role_group'))
            if not title or not title.strip() or title in labels or decision not in {*HUMAN_MAPPING, 'MULTI_ROLE', 'BAD_OR_AGGREGATED_TITLE'}:
                raise PipelineError(f'Invalid, unlabelled or duplicate human review title: {title!r}')
            if (decision == 'TARGET' and group not in GROUPS) or (decision != 'TARGET' and group != ''):
                raise PipelineError(f'Invalid human role group for {title!r}; labels are never repaired')
            labels[title] = (decision, group or None)
    if len(labels) != expected_count:
        raise PipelineError(f'Expected {expected_count} human labels, found {len(labels)}')
    return labels


def classification_rules(rules):
    # Explicit Phase 4B.3 request: recognize "Business Analyst cum Tester".
    # Extend only this command's connector, preserving frozen v2 and v1 behavior.
    adapted = []
    for rule in rules:
        if rule.rule_id == 'v2_role_connector':
            rule = replace(rule, pattern=re.compile(rule.pattern.pattern + r'|\bcum\b'))
        elif rule.rule_id == 'v2_company_headline':
            # The user also supplied headlines with "tuyển" without "dụng".
            rule = replace(rule, pattern=re.compile(rule.pattern.pattern.replace('tuyển dụng', 'tuyển(?: dụng)?')))
        adapted.append(rule)
    return tuple(adapted)


def decide_title(title, labels, candidates, rules):
    def result(status, groups, source, reason, ids=()):
        return {'classification_status': status, 'role_groups': groups, 'decision_source': source,
                'matched_rule_ids': sorted(ids), 'reason': reason}
    human, human_group = labels.get(title, (None, None))
    if human in HUMAN_MAPPING:
        return result(HUMAN_MAPPING[human], [human_group] if human == 'TARGET' else [],
                      'HUMAN_REVIEW', 'AUTHORITATIVE_HUMAN_LABEL')
    if title is None or not title.strip():
        return result('NEED_DESCRIPTION', [], 'MISSING_TITLE', 'MISSING_TITLE')
    proposed = propose_title(title, rules)
    ids = proposed['proposed_rule_ids']
    signals = proposed['proposed_signals']
    # Clear evidence only; generic QA and BI technology context are insufficient.
    clear = [s for s in signals if not s.get('blocked_by') and
             (s['rule_type'] == 'POSITIVE' or s['rule_id'] == 'v2_ba_role_context')]
    # In an explicit coordinated target-role title, Tester is an additional
    # target role. Standalone QA/QC/Tester remains unresolved.
    if clear and proposed['proposed_title_shape'] == 'MULTI_ROLE':
        clear += [s for s in signals if s['rule_id'] == 'v2_generic_qa'
                  and s['matched_text'] == 'tester' and not s.get('blocked_by')]
    groups = list(dict.fromkeys(s['role_group'] for s in sorted(clear, key=lambda s: s['start']) if s['role_group']))
    if 'FULLSTACK' in groups and set(groups) <= {'FRONTEND', 'BACKEND', 'FULLSTACK'}:
        groups = ['FULLSTACK']
    shape = proposed['proposed_title_shape']
    def rule(status, reason, selected=None):
        return result(status, selected or [], 'HUMAN_REVIEW' if human else 'RULE_V2', reason, ids)
    if human == 'BAD_OR_AGGREGATED_TITLE':
        return rule('OUTSIDE' if shape == 'RECRUITMENT_HEADLINE' else 'NEED_DESCRIPTION',
                    'AGGREGATED_RECRUITMENT_TITLE' if shape == 'RECRUITMENT_HEADLINE' else 'UNCERTAIN_AGGREGATED_TITLE')
    if human == 'MULTI_ROLE':
        if groups and not any(s.get('blocked_by') or
                              (s['rule_type'] == 'NEGATIVE' and s['effect'] != 'OTHER_ROLE') for s in signals):
            return rule('KEEP', 'HUMAN_MULTI_ROLE_TARGET_EVIDENCE', groups)
        return rule('NEED_DESCRIPTION', 'HUMAN_MULTI_ROLE_UNRESOLVED')
    if shape == 'RECRUITMENT_HEADLINE':
        return rule('OUTSIDE', 'AGGREGATED_RECRUITMENT_TITLE')
    effects = {signal['effect'] for signal in signals}
    if proposed['qa_context'] == 'CONFLICTING_CONTEXT':
        return rule('NEED_DESCRIPTION', 'CONFLICTING_QA_CONTEXT')
    if 'TITLE_CONTEXT' in effects:
        return rule('OUTSIDE', 'TEACHING_TRAINING_CONTEXT')
    if proposed['qa_context'] == 'INDUSTRIAL_NON_SOFTWARE':
        return rule('OUTSIDE', 'INDUSTRIAL_QA_CONTEXT')
    if 'OTHER_ROLE' in effects and not groups:
        return rule('OUTSIDE', 'OTHER_ROLE_CONTEXT')
    if re.search(r'(?<!\w)sales engineer(?!\w)', title):
        return result('NEED_DESCRIPTION' if groups else 'OUTSIDE', [], 'RULE_V2', 'SALES_ENGINEERING_ROLE', [*ids, 'phase4b3_sales_engineer'])
    blocked = any(signal.get('blocked_by') for signal in signals)
    negatives = any(signal['rule_type'] == 'NEGATIVE' and signal['effect'] != 'OTHER_ROLE' for signal in signals)
    if 'OVERLAPPING_MENTION' in effects:
        return rule('NEED_DESCRIPTION' if groups else 'OUTSIDE', 'EXPLICIT_NEGATION')
    if groups and not blocked and not negatives:
        return rule('KEEP', 'EXPLICIT_TARGET_ROLES', groups)
    if any(signal['rule_type'] in {'POSITIVE', 'ROLE_CONTEXT', 'AMBIGUOUS'} for signal in signals):
        return rule('NEED_DESCRIPTION', 'UNRESOLVED_TITLE_SIGNALS')
    # An old candidate is not silently discarded simply because v2 has no evidence.
    if title in candidates:
        return rule('NEED_DESCRIPTION', 'UNRESOLVED_DISCOVERY_CANDIDATE')
    return result('OUTSIDE', [], 'DISCOVERY_OUTSIDE', 'DISCOVERY_NONE_NO_TARGET_SIGNAL', ids)
