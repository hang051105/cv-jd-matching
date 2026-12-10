"""Small deterministic scope rules, not a JD extractor. Raw text is never rewritten."""

import re

from .role_discovery import GROUPS


def pattern(value):
    return re.compile(r'(?<!\w)(?:' + value + r')(?!\w)', re.I)


RULES = {
    'BACKEND': pattern(r'back[- ]?end|server[- ]side|rest api|web api|spring boot|django|flask|fastapi|laravel|nestjs|asp\.net|microservices'),
    'FRONTEND': pattern(r'front[- ]?end|client[- ]side|react(?:js)?|vue(?:js)?|angular|html\s*/\s*css|ui implementation|web interface'),
    'FULLSTACK': pattern(r'full[- ]?stack'),
    'BUSINESS_ANALYST': pattern(r'business analyst|business analysis|phân tích nghiệp vụ|yêu cầu nghiệp vụ|business requirements?|requirements gathering|brd|srs|use cases?|business process'),
    'DATA_ANALYST': pattern(r'data analyst|data analysis|phân tích dữ liệu|power bi|tableau|data visualization|sql analysis|business intelligence'),
    'QA_QC_TEST': pattern(r'software tester|manual testing|automation testing|test cases?|test plans?|selenium|cypress|playwright|api testing|postman|software qa|kiểm thử phần mềm'),
}
OTHER = pattern(r'data engineer|data scientist|machine learning engineer|(?:ai|ml|ai/ml|cloud|security|network) engineer|devops(?: engineer)?|systems? admin(?:istrator)?|(?:mobile|android|ios|flutter|game|embedded) (?:developer|engineer)|(?:financial|risk|marketing|investment) analyst')
INDUSTRIAL = pattern(r'manufacturing|factory|food|garment|mechanical|pharma|laboratory|production quality|kiểm tra nguyên vật liệu|kiểm soát chất lượng sản xuất|cơ khí|thực phẩm|may mặc')
QA_TITLE = pattern(r'qa|qc|qa/qc|test engineer|tester|quality control|quality assurance')
CONFIRMED_ROLE = re.compile(r'(?:^|\n)\s*(?:(?:position|role|job title|vị trí)\s*[:\-]\s*|(?:we are (?:seeking|hiring)|tuyển dụng)\s+)([^\n.]{1,140})', re.I)


def resolve_description(title, description, requirements):
    texts = (description, requirements)
    if (any(value is not None and (not isinstance(value, str) or '\x00' in value or '\ufffd' in value) for value in texts)
            or not any(isinstance(value, str) and value.strip() for value in texts)):
        return [], 'INSUFFICIENT_TEXT'
    title = title if isinstance(title, str) else ''
    body = '\n'.join(value for value in texts if value)
    if OTHER.search(title) or OTHER.match(body.lstrip()) or any(OTHER.search(match.group(1)) for match in CONFIRMED_ROLE.finditer(body)):
        return [], 'OTHER_ROLE_CONFIRMED'
    if QA_TITLE.search(title) and INDUSTRIAL.search(body):
        return [], 'INDUSTRIAL_QA_CONTEXT'
    text = title + '\n' + body
    groups = [group for group in GROUPS if RULES[group].search(text)]
    if 'QA_QC_TEST' not in groups and pattern(r'bugs?|defects?').search(text) and pattern(r'software|testing|kiểm thử').search(text):
        groups.append('QA_QC_TEST')
    # Weak data terms require co-occurring analysis/BI context, not reporting alone.
    if 'DATA_ANALYST' not in groups and pattern(r'dashboard|reporting').search(text) and pattern(r'sql|analytics|phân tích|visualization').search(text):
        groups.append('DATA_ANALYST')
    if 'FULLSTACK' in groups:
        groups = [g for g in groups if g not in {'BACKEND', 'FRONTEND'}]
    groups = [g for g in GROUPS if g in groups]
    return groups, 'TARGET_CONTEXT:' + ','.join(groups) if groups else 'NO_TARGET_CONTEXT'


# An occupational label requires both a title signal and two independent body signals.
IT_SCOPE_RULES = {
    'AI_ML': (r'data scientist|machine learning (?:engineer|scientist)|(?:ai|ml|ai/ml|nlp|computer vision) engineer|kỹ sư (?:ai|trí tuệ nhân tạo|học máy)|chuyên (?:gia|viên) (?:ai|trí tuệ nhân tạo|khoa học dữ liệu)', r'machine learning|deep learning|học máy|trí tuệ nhân tạo|nlp|llm|computer vision|rag|mô hình', r'pytorch|tensorflow|scikit|python|training|huấn luyện|fine.tun|neural|model deployment'),
    'DATA_ENGINEERING': (r'data engineer|big[- ]?data engineer|etl developer|kỹ sư dữ liệu|kỹ sư (?:big data|dữ liệu lớn)', r'etl|elt|data pipeline|data warehouse|data lake|lakehouse|kho dữ liệu|luồng dữ liệu', r'sql|spark|airflow|kafka|databricks|fabric|hadoop|oracle|python'),
    'DEVOPS_CLOUD_SRE': (r'devops|site reliability engineer|sre|cloud (?:engineer|architect)|kỹ sư (?:cloud|đám mây)', r'ci/cd|kubernetes|terraform|aws|azure|gcp|google cloud|microsoft 365|m365|cloud|đám mây', r'deploy|triển khai|infrastructure|hạ tầng|monitor|giám sát|linux|docker|intune|entra|slo'),
    'MOBILE': (r'(?:android|ios|flutter|mobile|react native) (?:developer|engineer)|(?:developer|engineer) (?:android|ios|flutter|mobile)|lập trình (?:viên )?(?:android|ios|flutter|mobile|di động)', r'android|ios|flutter|react native|mobile app|ứng dụng di động', r'swift|objective.c|kotlin|dart|java|xcode|android studio|sdk|lập trình|phát triển ứng dụng'),
    'CYBERSECURITY': (r'(?:cyber[- ]?security|information security|security|soc) (?:engineer|analyst|specialist)|pentester|penetration tester|(?:kỹ sư|chuyên viên|chuyên gia) (?:an toàn thông tin|an ninh mạng|bảo mật)', r'siem|firewall|pentest|penetration|vulnerability|lỗ hổng|an toàn thông tin|an ninh mạng|cybersecurity|threat', r'incident|sự cố|soc|cvss|owasp|iso 27001|iso27001|ids|ips|vpn|malware|threat model|kiểm thử xâm nhập|quét lỗ hổng'),
    'INFRA_NETWORK_SUPPORT': (r'network (?:engineer|administrator)|systems? admin(?:istrator)?|it support|it helpdesk|help[- ]?desk (?:engineer|technician|specialist)|(?:quản trị|kỹ sư) (?:hệ thống|mạng)|chuyên viên (?:hệ thống|quản trị mạng)', r'server|máy chủ|network|mạng máy tính|helpdesk|phần cứng|hardware|hạ tầng|windows|linux', r'linux|windows server|active directory|router|switch|tcp/ip|lan|wan|vpn|troubleshoot|khắc phục|cài đặt|bảo trì|hỗ trợ kỹ thuật'),
    'GAME': (r'(?:game|unity|unreal|cocos) (?:developer|programmer|engineer)|lập trình (?:viên )?(?:game|trò chơi)', r'unity|unreal|cocos|gameplay|game engine|phát triển game|lập trình game', r'c#|c\+\+|javascript|typescript|sdk|shader|programming|lập trình|gameplay'),
    'UI_UX': (r'(?:ui/?ux|ux/?ui|ui|ux|user experience|user interface|product) designer|(?:ui/?ux|ux/?ui) design|thiết kế (?:ui|ux|giao diện)', r'figma|sketch|adobe xd|wireframe|prototype|design system|user research', r'ui|ux|user experience|user interface|giao diện|trải nghiệm người dùng|usability'),
}


def it_title_candidates(title):
    import re
    text = (title or '').casefold()
    return [group for group, (signal, _, _) in IT_SCOPE_RULES.items()
            if re.search(r'(?<!\w)(?:' + signal + r')(?!\w)', text)]


def resolve_it_scope(title, description, requirements):
    import re
    from .corpus_text import clean_text
    candidates = it_title_candidates(title)
    if not candidates:
        return [], 'NO_NEW_ROLE_SIGNAL'
    if any(value is not None and not isinstance(value, str) for value in (description, requirements)):
        return [], 'INVALID_BODY_TYPE'
    body = '\n'.join(clean_text(value) or '' for value in (description, requirements)).casefold()
    if not body.strip():
        return [], 'INSUFFICIENT_BODY'
    headline = (title or '').casefold()
    if re.search(r'giảng viên|giáo viên|trainer|instructor|lecturer', headline):
        return [], 'TEACHING_ROLE'
    if len(candidates) >= 3 or (len(candidates) >= 2 and re.search(r'tuyển dụng|hiring|vacancies', headline)):
        return [], 'MULTI_VACANCY_HEADLINE'
    if candidates == ['MOBILE'] and re.search(r'istqb|test case|testcase|regression', body) and not re.search(r'flutter|dart|swift|kotlin|react native|android studio|xcode', body):
        return [], 'TITLE_BODY_CONFLICT'
    accepted = []
    for group in candidates:
        _, anchor, support = IT_SCOPE_RULES[group]
        if re.search(r'(?<!\w)(?:' + anchor + r')(?!\w)', body) and re.search(r'(?<!\w)(?:' + support + r')(?!\w)', body):
            accepted.append(group)
    return accepted, 'BODY_CONFIRMED' if len(accepted) == len(candidates) else 'PARTIAL_OR_INSUFFICIENT_BODY_EVIDENCE'
