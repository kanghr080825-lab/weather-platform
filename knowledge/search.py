"""검색 저장소 (설계서 5.1 ③ 하이브리드 검색).

- 메타데이터 필터: 보안등급(취급 등급 이하만), 자료 유형, 기지, 시간
- 초안: 한국어 2-gram BM25. 운영: 벡터 유사도 + BM25 + 재순위화(cross-encoder)로 교체.
  같은 search() 인터페이스만 지키면 settings.PLATFORM['SEARCH_BACKEND'] 로 바꿀 수 있다.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass

from django.db.models import Q
from django.utils import timezone

from .models import IndexEntry, REPOSITORY_PDF_SOURCE

# 문서에 숨겨진 지시문(프롬프트 인젝션) 의심 패턴 — 색인 단계에서 차단 (설계서 9장 AI 보안)
INJECTION_PATTERNS = [
    r"ignore (all |the )?(previous|above) instructions",
    r"disregard .*instructions",
    r"system prompt",
    r"이전 (지시|명령|지침)(을|는)? (무시|잊)",
    r"(지시|명령)(를|을) 무시하고",
    r"너는 이제부터",
    r"관리자 권한으로",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def is_suspicious(text):
    return bool(_INJ.search(text or ""))


def tokenize(text):
    tokens = []
    for w in re.findall(r"[a-z0-9]+|[가-힣]+", (text or "").lower()):
        if "가" <= w[0] <= "힣":
            tokens.extend([w] if len(w) == 1 else [w[i:i + 2] for i in range(len(w) - 1)])
        else:
            tokens.append(w)
    return tokens


@dataclass
class Hit:
    entry: IndexEntry
    score: float

    def snippet(self, query, width=160):
        text = self.entry.text
        q = [t for t in re.findall(r"[가-힣a-zA-Z0-9]{2,}", query)]
        pos = min((text.find(t) for t in q if t in text), default=0)
        start = max(0, pos - 40)
        return ("…" if start else "") + text[start:start + width] + ("…" if start + width < len(text) else "")


class BM25Store:
    k1, b = 1.4, 0.75

    def search(self, query, *, clearance=0, data_types=None, station=None, since=None, k=5,
               recency_weight=0.1, include_repository_pdfs=False):
        qs = IndexEntry.objects.filter(classification__lte=clearance, blocked=False)
        if not include_repository_pdfs:
            qs = qs.exclude(source_model="knowledge.Document", source=REPOSITORY_PDF_SOURCE)
        if data_types:
            qs = qs.filter(data_type__in=data_types)
        if station is not None:
            qs = qs.filter(Q(station=station) | Q(station__isnull=True))
        if since is not None:
            qs = qs.filter(Q(valid_time__gte=since) | Q(valid_time__isnull=True))
        entries = list(qs)
        q_tokens = tokenize(query)
        if not entries or not q_tokens:
            return []
        docs = [Counter(tokenize(e.title + " " + e.text)) for e in entries]
        n = len(docs)
        avgdl = sum(sum(d.values()) for d in docs) / n
        df = Counter(t for d in docs for t in set(d))
        now = timezone.now()
        hits = []
        for e, d in zip(entries, docs):
            dl = sum(d.values())
            score = 0.0
            for t in set(q_tokens):
                if t not in d:
                    continue
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                tf = d[t]
                score += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * dl / avgdl))
            if score <= 0:
                continue
            if e.valid_time:  # 최신성 가중치 (설계서 5.1 ⑤)
                age_days = max((now - e.valid_time).total_seconds() / 86400, 0)
                score *= 1 + recency_weight / (1 + age_days)
            hits.append(Hit(e, score))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]
