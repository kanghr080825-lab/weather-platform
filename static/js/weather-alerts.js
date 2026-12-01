(() => {
  'use strict';
  const root = document.getElementById('weather-alerts');
  if (!root) return;
  const status = document.getElementById('weather-alert-status');
  const items = document.getElementById('weather-alert-items');
  const basis = document.getElementById('weather-alert-basis');
  const stamp = value => new Intl.DateTimeFormat('ko-KR', {timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).format(new Date(value));
  let busy = false, expires = null;
  function unavailable(message) {
    items.replaceChildren(); expires = null; status.textContent = message;
  }
  async function refresh() {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch(root.dataset.url, {cache: 'no-store', signal: AbortSignal.timeout(20000)});
      if (!response.ok) throw new Error('unavailable');
      const data = await response.json();
      if (!['ok', 'partial'].includes(data.status)) {
        unavailable(data.status === 'stale' ? '예측 유효시간이 지났습니다. 새 결과를 기다리고 있습니다.' : '최신 예측 자료를 확인할 수 없습니다.');
        basis.textContent = data.prediction_time ? '마지막 예측 기준: ' + stamp(data.prediction_time) + ' KST' : '';
        return;
      }
      expires = new Date(data.valid_until).getTime();
      if (!Number.isFinite(expires) || Date.now() >= expires) { unavailable('예측 유효시간이 지났습니다.'); return; }
      items.replaceChildren();
      status.textContent = data.alerts.length ? `내부 알림 ${data.alerts.length}건 · 주의 지점과 시간을 확인하세요.` : '확인 가능한 예측에서 내부 알림 기준을 넘은 지점이 없습니다.';
      if (data.missing) status.textContent += ` 자료 부족 ${data.missing}개 항목은 판단하지 않았습니다.`;
      if (data.refresh_failed) status.textContent += ' 최근 갱신이 실패하여 이전 유효 예측을 표시합니다.';
      for (const alert of data.alerts) {
        const card = document.createElement('p');
        const warning = alert.level === 'warning';
        card.style.cssText = `padding:12px 16px;margin:8px 0;border-left:5px solid ${warning ? '#dc4c56' : '#d69b36'};border-radius:6px;background:${warning ? 'rgba(220,76,86,.12)' : 'rgba(214,155,54,.12)'}`;
        const title = document.createElement('strong');
        title.textContent = `${warning ? '경고' : '주의'} · ${alert.airport} · ${alert.kind === 'rain' ? '강한 비' : '낙뢰'}`;
        const detail = document.createElement('span');
        detail.textContent = alert.kind === 'rain' ? ` — 향후 1시간 예상 누적강수량 ${alert.value.toFixed(1)}mm` : ` — 향후 1시간 주변 50km 발생확률 ${(alert.value * 100).toFixed(1)}%`;
        card.append(title, detail); items.append(card);
      }
      const t = data.thresholds;
      basis.textContent = `예측 기준 ${stamp(data.prediction_time)} → 유효 종료 ${stamp(data.valid_until)} KST · 강수 주의 ${t.rain_caution_mm}mm / 경고 ${t.rain_warning_mm}mm · 낙뢰 주의 ${Math.round(t.lightning_caution*100)}% / 경고 ${Math.round(t.lightning_warning*100)}% · 60초마다 확인`;
    } catch (_) {
      unavailable('최신 예측 연결을 확인할 수 없습니다. 잠시 후 다시 확인합니다.');
    } finally { busy = false; }
  }
  refresh();
  setInterval(refresh, 60000);
  setInterval(() => { if (expires && Date.now() >= expires) unavailable('예측 유효시간이 지났습니다. 새 결과를 기다리고 있습니다.'); }, 1000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
