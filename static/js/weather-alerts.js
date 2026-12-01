(() => {
  'use strict';
  const url=document.currentScript?.dataset.url;
  const list=document.getElementById('prediction-warning-values');
  const info=document.getElementById('prediction-warning-time');
  if(!url||!list||!info)return;
  let latest=null,busy=false;
  const stamp=v=>new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(v));
  function message(text){const li=document.createElement('li');li.className='muted';li.textContent=text;list.replaceChildren(li);}
  function render(){
    info.textContent='공식 특보와 별개인 내부 시험예측입니다.';
    if(!latest||!['ok','partial'].includes(latest.status)||Date.now()>=new Date(latest.valid_until).getTime()){
      message(latest?.status==='stale'?'예측 유효시간 만료 · 새 자료 대기':'예측 자료 확인 중 또는 조회 불가');return;
    }
    list.replaceChildren();
    if(!latest.alerts.length)message('확인 가능한 예측 중 내부 알림 기준 초과 없음');
    for(const a of latest.alerts){
      const li=document.createElement('li'),badge=document.createElement('b'),text=document.createElement('span'),detail=document.createElement('small');
      badge.textContent='예';
      text.textContent=`[예측] ${a.airport} · ${a.kind==='rain'?'강수':'낙뢰'} ${a.level==='warning'?'경고':'주의'}`;
      detail.textContent=a.kind==='rain'?`향후 1시간 누적강수량 ${a.value.toFixed(1)}mm`:`향후 1시간 주변 50km 발생확률 ${(a.value*100).toFixed(1)}%`;
      text.append(detail);li.append(badge,text);list.append(li);
    }
    info.textContent=`예측 기준 ${stamp(latest.prediction_time)}–${stamp(latest.valid_until)} KST · 공식 특보와 별개인 내부 시험예측`;
    if(latest.missing)info.textContent+=` · 자료 부족 ${latest.missing}개 항목`;
    if(latest.refresh_failed)info.textContent+=' · 최근 갱신 실패: 이전 유효 예측';
    const t=latest.thresholds;
    list.title=`내부 주의/경고 기준: 1시간 강수 ${t.rain_caution_mm}/${t.rain_warning_mm}mm, 주변 50km 낙뢰 ${Math.round(t.lightning_caution*100)}/${Math.round(t.lightning_warning*100)}%. 기준 미만도 안전을 뜻하지 않습니다.`;
  }
  async function refresh(){
    if(busy)return;busy=true;
    try{const r=await fetch(url,{cache:'no-store',signal:AbortSignal.timeout(20000)});if(!r.ok)throw new Error();latest=await r.json();}
    catch(_){latest={status:'unavailable'};}
    finally{busy=false;render();}
  }
  refresh();setInterval(refresh,60000);
  setInterval(()=>{if(latest?.valid_until&&Date.now()>=new Date(latest.valid_until).getTime()){latest={status:'stale'};render();}},1000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
})();
