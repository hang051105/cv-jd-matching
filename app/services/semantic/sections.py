"""Prototype classification with abstention; callers apply only clear source-backed decisions."""
import re
from dataclasses import dataclass
from .sentence_transformer_provider import valid_similarity

JD_PROTOTYPES = {
 'requirements': ['Candidate qualifications and required skills', 'What you bring to this role', 'Chân dung ứng viên', 'Yêu cầu về năng lực chuyên môn', 'Ứng viên cần có kinh nghiệm và kiến thức'],
 'preferred': ['Nice to have skills and preferred experience', 'Điều khiến bạn nổi bật', 'Lợi thế khi ứng tuyển', 'Optional qualifications'],
 'responsibilities': ['Your day to day responsibilities', 'What you will be doing', 'Công việc bạn đảm nhận', 'Nhiệm vụ trong vai trò này'],
 'benefits': ['Benefits and compensation', 'What we offer you', 'Bạn nhận được gì', 'Quyền lợi và chế độ đãi ngộ'],
 'description': ['About our company and our mission', 'Giới thiệu doanh nghiệp', 'Company overview'],
}
CV_PROTOTYPES = {
 'WORK_EXPERIENCE': ['Professional background and employment history', 'My career journey', 'Quá trình công tác', 'Các công việc đã đảm nhận'],
 'PROJECTS': ['Selected personal and professional projects', 'Sản phẩm và dự án đã thực hiện', 'Portfolio projects'],
 'SKILLS': ['Technical competencies and skills', 'Năng lực và công nghệ sử dụng', 'Areas of expertise'],
 'EDUCATION': ['Academic qualifications and education', 'Quá trình đào tạo và học vấn'],
 'CERTIFICATIONS': ['Professional certifications and credentials', 'Các chứng nhận chuyên môn'],
 'LANGUAGES': ['Languages and language proficiency', 'Trình độ ngoại ngữ'],
 'SUMMARY': ['Professional summary and introduction', 'Đôi nét về bản thân'],
 'CAREER_OBJECTIVE': ['Career goals and aspirations', 'Mục tiêu và định hướng nghề nghiệp'],
 'CONTACT': ['Personal details and contact information', 'Thông tin liên hệ cá nhân'],
}


@dataclass(frozen=True)
class SectionDecision:
    label: str
    similarity: float
    margin: float
    model: str
    context: str
    model_revision: str | None = None

    def details(self):
        return dict(suggested_section=self.label, similarity=self.similarity, margin=self.margin,
            model=self.model, model_revision=self.model_revision, context=self.context, policy='PROTOTYPE_CONTEXT_V1')


def heading_shaped(text):
    value = text.strip().strip('#*: ')
    return (1 <= len(value.split()) <= 8 and len(value) <= 100 and
        not re.search(r'[.;!]|https?://|@|\d{4}', value) and
        not re.match(r'^[-•●]', value))


class SectionClassifier:
    def __init__(self, provider):
        self.provider = provider

    def classify(self,text,context='',*,kind='JD',minimum=.60,margin=.08):
        return self.classify_many([(text,context)],kind=kind,minimum=minimum,margin=margin)[0]

    def classify_many(self,items,*,kind='JD',minimum=.60,margin=.08):
        provider=self.provider
        if provider is None or not hasattr(provider,'rank_texts'):
            return [None]*len(items)
        prototypes=JD_PROTOTYPES if kind=='JD' else CV_PROTOTYPES
        labels=[(label,example) for label,examples in prototypes.items() for example in examples]
        queries=[q for text,ctx in items for q in (text,text+'\n'+ctx[:400] if ctx else text)]
        try:
            if hasattr(provider,'rank_many'):
                matrix=provider.rank_many(queries,[p for _,p in labels],cache_key=('sections-v1',kind))
            else:
                matrix=[provider.rank_texts(q,[p for _,p in labels],cache_key=('sections-v1',kind)) for q in queries]
        except Exception:
            return [None]*len(items)
        if matrix is None or len(matrix)!=len(queries):return [None]*len(items)
        decisions=[]
        for i,(text,context) in enumerate(items):
            scores,contextual=matrix[2*i:2*i+2];by_label={}
            if scores is None or contextual is None or len(scores)!=len(labels) or len(contextual)!=len(labels):
                decisions.append(None);continue
            for (label,_),raw,ctx in zip(labels,scores,contextual):
                a,b=valid_similarity(raw),valid_similarity(ctx)
                if a is not None and b is not None:
                    by_label[label]=max(by_label.get(label,-1),.8*a+.2*b)
            ranked=sorted(by_label.items(),key=lambda row:(-row[1],row[0]))
            decision=None
            if len(ranked)>=2 and ranked[0][1]>=minimum and ranked[0][1]-ranked[1][1]>=margin:
                decision=SectionDecision(ranked[0][0],ranked[0][1],ranked[0][1]-ranked[1][1],provider.model_name,context[:400],getattr(provider,'model_revision',None))
            decisions.append(decision)
        return decisions
