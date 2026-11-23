"""관측자료 품질검사(QC): 결측·범위 이탈·시간 역전 (설계서 4.2 ②)."""
from core.models import QCFlag

# 변수별 물리적 허용 범위
RANGES = {
    "wind_dir": (0, 360),
    "wind_speed_kt": (0, 150),
    "gust_kt": (0, 200),
    "visibility_m": (0, 99999),
    "ceiling_ft": (0, 60000),
    "temperature_c": (-45, 45),
    "dewpoint_c": (-60, 40),
    "humidity": (0, 100),
    "qnh_inhg": (27.0, 32.0),
    "precip_mm": (0, 300),
}
REQUIRED = ("wind_speed_kt", "visibility_m", "temperature_c")


def run_qc(obs, previous=None):
    """Observation 객체의 qc_flag/qc_notes 를 채우고 (flag, notes) 를 반환한다."""
    notes, flag = [], QCFlag.PASS
    for field in REQUIRED:
        if getattr(obs, field) is None:
            notes.append(f"{field} 결측")
            flag = QCFlag.SUSPECT
    for field, (lo, hi) in RANGES.items():
        v = getattr(obs, field)
        if v is not None and not (lo <= v <= hi):
            notes.append(f"{field}={v} 범위 이탈({lo}~{hi})")
            flag = QCFlag.FAIL
    if obs.temperature_c is not None and obs.dewpoint_c is not None and obs.dewpoint_c > obs.temperature_c + 0.5:
        notes.append("이슬점 > 기온")
        flag = QCFlag.FAIL if flag == QCFlag.FAIL else QCFlag.SUSPECT
    if obs.gust_kt is not None and obs.wind_speed_kt is not None and obs.gust_kt < obs.wind_speed_kt:
        notes.append("돌풍 < 평균풍속")
        flag = QCFlag.FAIL if flag == QCFlag.FAIL else QCFlag.SUSPECT
    if previous is not None and obs.obs_time <= previous.obs_time:
        notes.append("시간 역전/중복")
        flag = QCFlag.SUSPECT if flag == QCFlag.PASS else flag
    obs.qc_flag = flag
    obs.qc_notes = "; ".join(notes)[:200]
    return flag, obs.qc_notes
