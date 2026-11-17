"""반복업무 자동 초안 생성 (FR-05, 설계서 6.3) 과 승인 워크플로 (FR-07, 설계서 8.1)."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from core.models import Station
from core.utils import get_profile

from .models import Confidence, Draft, DraftKind, DraftRevision, Status

TRANSITIONS = {
    "submit": ({Status.DRAFT, Status.REJECTED}, Status.IN_REVIEW, False),
    "approve": ({Status.DRAFT, Status.IN_REVIEW}, Status.APPROVED, True),
    "reject": ({Status.DRAFT, Status.IN_REVIEW}, Status.REJECTED, True),
    "publish": ({Status.APPROVED}, Status.PUBLISHED, True),
}


def transition(draft, action, user, comment=""):
    if action not in TRANSITIONS:
        raise ValidationError("알 수 없는 동작")
    allowed_from, to, needs_forecaster = TRANSITIONS[action]
    if needs_forecaster and not get_profile(user).can_approve:
        raise PermissionDenied("예보관만 승인·반려·배포할 수 있습니다.")
    if draft.status not in allowed_from:
        raise ValidationError(f"'{draft.get_status_display()}' 상태에서는 할 수 없습니다.")
    if action == "reject" and not comment.strip():
        raise ValidationError("반려 사유를 입력하세요.")
    draft.status = to
    now = timezone.now()
    if action in ("approve", "reject"):
        draft.reviewer = user
        draft.review_comment = comment
    if action == "approve":
        draft.approved_at = now
    if action == "publish":
        draft.published_at = now
    draft.save()
    DraftRevision.objects.create(draft=draft, version=draft.version, body=draft.body, edited_by=user,
                                 action=action, comment=comment)
    return draft


def edit(draft, user, body, comment=""):
    if draft.status in (Status.APPROVED, Status.PUBLISHED):
        raise ValidationError("승인된 산출물은 수정할 수 없습니다. 새 초안을 만드세요.")
    if body != draft.body:
        draft.version += 1
        draft.body = body
        draft.save()
        DraftRevision.objects.create(draft=draft, version=draft.version, body=body, edited_by=user,
                                     action="edit", comment=comment)
    return draft


def _v(value, unit="", fmt="g"):
    return "결측" if value is None else f"{value:{fmt}}{unit}"


def fmt_obs(ob):
    wind = "무풍" if not ob.wind_speed_kt else f"{_v(ob.wind_dir, '°', '03d')}/{_v(ob.wind_speed_kt, 'kt')}"
    return (f"{wind}, 시정 {_v(ob.visibility_m, 'm')}, 운고 {_v(ob.ceiling_ft, 'ft')}, "
            f"{_v(ob.temperature_c, '℃')} {ob.weather}").strip()


def build_briefing(user=None, mission=None, hours=6):
    """정시 기상 브리핑 초안: 특보 → 기지별 실황 → 향후 작전영향 → 영상 분석 요약."""
    from forecasts.models import WeatherWarning
    from imagery.models import ImageKind
    from imagery.services import latest_frames
    from observations.models import latest_observations
    from operations import impact
    from operations.models import MissionProfile

    now = timezone.now()
    kst = timezone.localtime(now)
    mission = mission or MissionProfile.objects.filter(name="훈련비행").first() or MissionProfile.objects.first()
    bases = list(Station.objects.filter(is_airbase=True, branch="AF"))
    evidence, missing = [], []
    lines = [f"{kst:%Y-%m-%d %H:%M} KST 정시 기상 브리핑 (AI 초안)", ""]

    lines.append("1. 기상특보")
    warns = list(WeatherWarning.objects.filter(active=True))
    lines += [f"  - {w.area} {w.kind}{w.get_level_display()} (발표 {timezone.localtime(w.issued_at):%d일 %H:%M})"
              for w in warns] or ["  - 발효 중인 특보 없음"]
    evidence += [{"kind": "특보", "title": str(w), "time": w.issued_at.isoformat()} for w in warns]

    lines += ["", "2. 주요 기지 실황"]
    latest = latest_observations(bases)
    for s in bases:
        ob = latest.get(s.id)
        if not ob:
            missing.append(s.name)
            lines.append(f"  - {s.name}: 관측자료 없음")
            continue
        lines.append(f"  - {s.name}: {fmt_obs(ob)} ({timezone.localtime(ob.obs_time):%H:%M})")
        evidence.append({"kind": "관측", "title": f"{s.name} {ob.source}", "time": ob.obs_time.isoformat()})

    lines += ["", f"3. 향후 {hours}시간 작전영향 ({mission} 기준)"]
    for s in bases:
        rows = impact.assess_period(s, mission, now, now + timedelta(hours=hours))
        worst = impact.summarize(rows)
        reasons = impact.sorted_reasons(rows)
        lines.append(f"  - {s.name}: {impact.LABEL[worst]}" + (f" ({'; '.join(reasons[:3])})" if reasons else ""))

    lines += ["", "4. 레이더·위성 분석"]
    for kind in (ImageKind.RADAR, ImageKind.SATELLITE):
        frames = latest_frames(kind, count=1)
        if frames:
            f = frames[-1]
            lines.append(f"  - {f.get_kind_display()}({timezone.localtime(f.valid_time):%H:%M}): {f.caption or '분석 없음'}")
            evidence.append({"kind": f.get_kind_display(), "title": f.product, "time": f.valid_time.isoformat()})

    lines += ["", "※ AI 생성 초안입니다. 예보관 검토·승인 전 배포 금지."]
    draft = Draft.objects.create(
        kind=DraftKind.BRIEFING, title=f"{kst:%m/%d %H}시 정시 기상 브리핑", body="\n".join(lines),
        evidence=evidence, confidence=Confidence.MEDIUM if missing else Confidence.HIGH, created_by=user,
    )
    DraftRevision.objects.create(draft=draft, version=1, body=draft.body, edited_by=user, action="create")
    return draft
