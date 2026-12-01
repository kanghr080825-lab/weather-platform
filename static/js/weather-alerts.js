(() => {
  'use strict';
  const url = document.currentScript?.dataset.url;
  const template = document.getElementById('viz-severe');
  if (!url || !template) return;
  const original = template.content.cloneNode(true);
  let latest = null, busy = false;
  const stamp = v => new Intl.DateTimeFormat('ko-KR', {timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(v));
  function render() {
    for (const host of document.querySelectorAll('.viz-slot[data-current="severe"] .viz-body')) {
      host.replaceChildren(original.cloneNode(true));
      let note = host.querySelector('.sev-note');
      if (!note) { note = document.createElement('p'); note.className = 'sev-note muted small'; host.append(note); }
      if (!latest || !['ok','partial'].includes(latest.status) || Date.now() >= new Date(latest.valid_until).getTime()) {
        note.textContent += ' · 강수·낙뢰 시험예측: ' + (latest?.status === 'stale' ? '유효시간 만료' : '자료 확인 중 또는 조회 불가');
        continue;
      }
      const alerts = latest.alerts;
      if (alerts.length) {
        host.querySelector('.planned-box')?.remove();
        let table = host.querySelector('table.severe');
        if (!table) {
          const wrap = document.createElement('div'); wrap.className = 'severe-wrap';
          table = document.createElement('table'); table.className = 'severe';
          const head = table.createTHead().insertRow();
          for (const text of ['기지','등급','현상','시정','바람']) { const th=document.createElement('th');th.textContent=text;head.append(th); }
          table.createTBody();wrap.append(table);host.prepend(wrap);
        }
        for (const a of [...alerts].reverse()) {
          const row=table.tBodies[0].insertRow(0);
          const link=document.createElement('a');link.href='/forecast/lightning/';link.textContent=a.airport;row.insertCell().append(link);
          const badge=document.createElement('span');badge.className='sev sev-'+(a.level==='warning'?'warn':'caution');badge.textContent=a.level==='warning'?'경고':'주의';row.insertCell().append(badge);
          const why=row.insertCell();why.className='sev-why';why.textContent=a.kind==='rain'?`시험예측 · 1시간 강수 ${a.value.toFixed(1)}mm`:`시험예측 · 1시간 주변 50km 낙뢰 ${(a.value*100).toFixed(1)}%`;
          row.insertCell().textContent='-';row.insertCell().textContent='-';
        }
      }
      const t=latest.thresholds;
      note.textContent += ` · 시험예측 ${stamp(latest.prediction_time)}–${stamp(latest.valid_until)} KST: 강수·낙뢰 ${alerts.length}건(공식 특보 아님).`;
      note.title = `내부 주의/경고 기준: 1시간 강수 ${t.rain_caution_mm}/${t.rain_warning_mm}mm, 주변 50km 낙뢰 ${Math.round(t.lightning_caution*100)}/${Math.round(t.lightning_warning*100)}%. 기준 미만도 안전을 뜻하지 않습니다.`;
      if (latest.missing) note.textContent += ` 자료 부족 ${latest.missing}개 항목.`;
      if (latest.refresh_failed) note.textContent += ' 최근 갱신 실패: 이전 유효 예측.';
    }
  }
  async function refresh() {
    if (busy) return;busy=true;
    try { const r=await fetch(url,{cache:'no-store',signal:AbortSignal.timeout(20000)});if(!r.ok)throw new Error();latest=await r.json(); }
    catch (_) { latest={status:'unavailable'}; }
    finally {busy=false;render();}
  }
  window.addEventListener('weather-viz-change',render);
  refresh();setInterval(refresh,60000);
  setInterval(()=>{if(latest?.valid_until&&Date.now()>=new Date(latest.valid_until).getTime()){latest={status:'stale'};render();}},1000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
})();
