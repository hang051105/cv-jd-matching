"""Generic management-duration source claims; no PEOPLE/PROJECT schema split."""
import re
from dataclasses import dataclass
from app.services.jd_extractor.constraints import duration_matches


@dataclass(frozen=True)
class ManagementClaim:
    start:int
    end:int
    duration_start:int
    duration_end:int


def management_claims(text):
    claims=[]
    for duration in duration_matches(text):
        # User policy: an explicitly named, unspecialized Lead role denotes
        # generic management. A verb or a specialized title is not this claim.
        lead=re.match(r'(?i)\s*(?:(?:of\s+)?experience\s*|kinh nghiệm\s*)?'
                      r'(?:(?:as\s+(?:an?\s+)?)|(?:(?:in|ở|tại|trong)\s+(?:the\s+)?'
                      r'(?:roles?|positions?|vai trò|vị trí)\s*:?\s*))'
                      r'(?P<role>Lead)\b(?=\s*(?:$|[.,;/]|\b(?:and|or|và|hoặc)\b))',text[duration.end():])
        if lead:
            claims.append(ManagementClaim(duration.end()+lead.start('role'),duration.end()+lead.end('role'),
                                          duration.start(),duration.end()))
            continue
        following=re.match(r'(?i)\s*(?:of\s+)?(?:(?:professional\s+)?experience\s*(?:in\s+)?|kinh nghiệm\s*)?'
                           r'(?:as\s+(?:an?\s+)?)?(?:in\s+)?'
                           r'(?:(?:[A-Za-z-]+\s+){0,2}(?:project|team|people|staff)\s+)?'
                           r'(?P<role>management|managing|manager|quản lý)\b',text[duration.end():])
        if following:
            a=duration.end()+following.start('role');b=duration.end()+following.end('role')
            tail=re.sub(r'(?i)^\s*experience\b','',text[b:]).lstrip()
            # A technical object (configuration, devices, data, ...) is not a
            # dated management role merely because the verb means "manage".
            boundary=not tail or bool(re.match(r'(?i)^[.,;]|^(?:và|hoặc|and|or|trở lên|or more)\b',tail))
            managed_people_or_projects=bool(re.match(r'(?i)^(?:đội|nhóm|nhân sự|dự án|teams?|people|staff|projects?|contractors?|employees?|engineers?|developers?)\b',tail))
            if following['role'].casefold()=='managing' and not managed_people_or_projects:continue
            local_tail=re.split(r'(?i)[.;]|\b(?:and|or|và|hoặc)\b',tail)[0]
            if (boundary or managed_people_or_projects) and not re.search(r'[<>=]|\d',local_tail):
                claims.append(ManagementClaim(a,b,duration.start(),duration.end()))
            continue
        previous=re.search(r'(?i)\b(?P<role>management|manager|quản lý)\s*(?:experience\s*)?(?:(?:for|of)\s*)?$',text[:duration.start()])
        if previous:
            a,b=previous.span('role')
            # Do not turn configuration/data management into management roles.
            prefix=text[:a]
            if prefix.strip() and not re.search(r'(?i)(?:[.;:,!?]|\b(?:experience(?:\s+in)?|kinh nghiệm|have|has|có|and|or|và|hoặc|project|team|people|staff))\s*$',prefix):continue
            claims.append(ManagementClaim(a,b,duration.start(),duration.end()))
    return claims
