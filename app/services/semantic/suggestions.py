"""Multilingual retrieval and guarded automatic normalization; preserve source/assertion."""
from app.domain.entity import SemanticSuggestion


class ConceptSuggestions:
    def __init__(self, taxonomy, provider, *, minimum=.55):
        self.taxonomy, self.provider, self.minimum = taxonomy, provider, minimum
        self.unavailable = False

    def suggest(self, mention, *, cross_skill_types=False, context='', untyped=False):
        from .guards import meaningful
        if not meaningful(mention.surface):
            return []
        if self.provider is None or not hasattr(self.provider, 'rank_texts'):
            return []
        kinds = ({'TECHNICAL_SKILL', 'CAPABILITY'} if mention.entity_type in ('TECHNICAL_SKILL', 'CAPABILITY')
                 else {mention.entity_type.value})
        if cross_skill_types and mention.entity_type in ('TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY'):
            kinds = {'TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY'}
        if untyped:
            kinds = {'TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY','ROLE','INDUSTRY','DEGREE','MAJOR','CERTIFICATION','LANGUAGE'}
        rows, labels = [], []
        for concept in sorted(self.taxonomy.by_id.values(), key=lambda c: c['concept_id']):
            if concept['entity_type'] not in kinds:
                continue
            for label in dict.fromkeys([concept['canonical'], *concept.get('aliases', [])]):
                rows.append(concept)
                labels.append(label)
        try:
            scores = self.provider.rank_texts(mention.surface, labels,
                cache_key=(self.taxonomy.version, tuple(sorted(kinds))))
            context_scores = (self.provider.rank_texts(mention.surface+'\n'+context[:400], labels,
                cache_key=(self.taxonomy.version, tuple(sorted(kinds)))) if context else scores)
        except Exception:
            return []  # Optional suggestions must not fail document extraction.
        if scores is None or context_scores is None or len(scores) != len(rows) or len(context_scores) != len(rows):
            return []
        from .sentence_transformer_provider import valid_similarity
        best = {}
        for row, raw, ctx in zip(rows, scores, context_scores):
            surface_score, context_score = valid_similarity(raw), valid_similarity(ctx)
            if surface_score is None or context_score is None:
                continue
            score = .8*surface_score+.2*context_score
            if score < self.minimum:
                continue
            cid = row['concept_id']
            if cid not in best or score > best[cid][0]:
                best[cid] = score, row, context_score
        ranked = sorted(best.values(), key=lambda item: (-item[0], item[1]['concept_id']))
        # A clear translation should not be padded with distant top-three hits.
        floor = max(self.minimum, ranked[0][0] - .12) if ranked else self.minimum
        return [SemanticSuggestion(concept_id=row['concept_id'], canonical=row['canonical'],
            entity_type=row['entity_type'], similarity=score, model=self.provider.model_name,
            taxonomy_version=self.taxonomy.version, context_similarity=max(0,context_score),
            query_text=mention.surface+'\n'+context[:400] if context else mention.surface,
            model_revision=getattr(self.provider,'model_revision',None))
            for score, row, context_score in ranked[:3] if score >= floor]

    def enrich(self, mentions, *, cross_skill_types=True, contexts=None):
        for mention in mentions:
            if mention.normalization_method == 'UNRESOLVED':
                mention.semantic_suggestions = self.suggest(mention, cross_skill_types=cross_skill_types,
                    context=(contexts or {}).get(mention.id,''))

    def normalize_mentions(self,mentions,*,contexts=None,anchor_groups=None,include_typed=False,preserve_source=False):
        """Batch, high-precision automatic skill normalization; abstain silently.

        Preserve surface/evidence/assertion. Do not auto-map credentials, roles,
        industries or entire narrative sentences to a named technology.
        """
        from .guards import meaningful,equivalent_label
        from .sentence_transformer_provider import valid_similarity
        from app.domain.entity import EntityType,NormalizationMethod
        provider=self.provider
        if provider is None or not hasattr(provider,'rank_many'):
            return
        allowed={'TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY','MAJOR'}
        if include_typed:allowed.update({'ROLE','INDUSTRY','DEGREE','CERTIFICATION','LANGUAGE'})
        candidates=[m for m in mentions if m.normalization_method=='UNRESOLVED'
                             and not m.detection_metadata.get('source_owned_action')
            and m.entity_type in allowed
            and 'CV_NARRATIVE_EVIDENCE' not in m.detection_reasons and meaningful(m.surface)
            and m.evidence.section not in ('OTHER','CONTACT')
            and len(m.surface.split()) <= (24 if preserve_source else 10)]
        if not candidates:return
        buckets={}
        for m in candidates:
            family='skills' if m.entity_type in ('TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY') else m.entity_type.value
            buckets.setdefault(family,[]).append(m)
        if len(buckets)>1:
            for items in buckets.values():self.normalize_mentions(items,contexts=contexts,anchor_groups=anchor_groups,include_typed=include_typed,preserve_source=preserve_source)
            return
        family=next(iter(buckets))
        kinds=('TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY') if family=='skills' else (family,)
        scope='skill-normalization-v2' if family=='skills' else 'major-normalization-v1' if family=='MAJOR' else family.lower()+'-suggestions-v1'
        rows=[];labels=[]
        for concept in sorted(self.taxonomy.by_id.values(),key=lambda c:c['concept_id']):
            if concept['entity_type'] not in kinds:continue
            for label in dict.fromkeys([concept['canonical'],*concept.get('aliases',[])]):
                rows.append(concept);labels.append(label)
        queries=[]
        for mention in candidates:
            queries.extend([mention.surface,mention.surface+'\n'+(contexts or {}).get(mention.id,'')[:300]])
        try:
            scores=provider.rank_many(queries,labels,cache_key=(self.taxonomy.version,scope))
        except Exception:
            # Optional retrieval must not erase rule extraction or source text.
            self.unavailable = True
            return
        if scores is None or len(scores)!=len(queries):
            self.unavailable = True
            return
        for i,mention in enumerate(candidates):
            best={}
            proposed={}
            for concept,raw,ctx in zip(rows,scores[2*i],scores[2*i+1]):
                if (mention.entity_type=='MAJOR') != (concept['entity_type']=='MAJOR'):continue
                a,b=valid_similarity(raw),valid_similarity(ctx)
                if a is None or b is None:continue
                # A long source sentence naturally has lower cosine than a
                # correct short translation. Context may boost/disambiguate it,
                # but must not veto a strong surface equivalence by dilution.
                score=a+.1*max(0,b-a)
                cid=concept['concept_id']
                related=.8*a+.2*b
                if concept.get('group') and concept.get('group') in (anchor_groups or {}).get(mention.id,set()):related=min(1.,related+.08)
                if a>=.45 and related>=self.minimum and (cid not in proposed or related>proposed[cid][0]):
                    proposed[cid]=(related,b,concept)
                if cid not in best or score>best[cid][0]:best[cid]=(score,a,concept)
            ranked=sorted(best.values(),key=lambda r:(-r[0],r[2]['concept_id']))
            if not ranked:continue
            top=ranked[0];margin=top[0]-ranked[1][0] if len(ranked)>1 else top[0]
            mention.semantic_suggestions=[]
            # A source-owned action/mindset is a predicate, not a shorter
            # concept label. Suggest related concepts without rewriting its
            # type, category or compound meaning on cosine similarity alone.
            suggestion_only = ('JD_UNEXPLAINED_EVIDENCE' in mention.detection_reasons
                or len(mention.surface.split()) > 10
                or preserve_source and mention.entity_type == 'CAPABILITY' and 'CAPABILITY_OWNER' in mention.detection_reasons)
            if suggestion_only or mention.entity_type not in ('TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY','MAJOR') or top[0]<.86 or top[1]<.86 or margin<.08 or not equivalent_label(mention.surface,top[2],translations=True):
                scoped=[row for row in proposed.values() if row[2].get('group') in (anchor_groups or {}).get(mention.id,set())]
                # Adjacent named tools must not veto a capability's own
                # meaning (e.g. a mindset coordinated with an automation tool).
                options = (list(proposed.values()) if preserve_source and mention.entity_type == 'CAPABILITY'
                           else scoped or list(proposed.values()))
                mention.semantic_suggestions=[SemanticSuggestion(concept_id=c['concept_id'],canonical=c['canonical'],
                    entity_type=c['entity_type'],similarity=score,context_similarity=max(0,ctx),
                    model=provider.model_name,taxonomy_version=self.taxonomy.version,
                    model_revision=getattr(provider,'model_revision',None),
                    query_text=queries[2*i+1])
                    for score,ctx,c in sorted(options,key=lambda r:(-r[0],r[2]['concept_id']))[:4]]
                continue
            concept=top[2]
            mention.concept_id=concept['concept_id'];mention.canonical_name=concept['canonical']
            mention.entity_type=EntityType(concept['entity_type'])
            mention.normalization_method=NormalizationMethod.SEMANTIC
            mention.normalization_score=top[0]
            mention.detection_reasons=list(dict.fromkeys([*mention.detection_reasons,'SEMANTIC_NORMALIZATION']))
            mention.detection_metadata.update(policy='AUTO_CONCEPT_V5' if preserve_source else 'AUTO_CONCEPT_V4',model=provider.model_name,
                revision=getattr(provider,'model_revision',None) or 'unknown',similarity=top[0],margin=margin)
