(() => {
  'use strict';
  const url=document.currentScript?.dataset.url;
  const list=document.getElementById('prediction-warning-values');
  const info=document.getElementById('prediction-warning-time');
  const label=document.getElementById('prediction-warning-label');
  if(!url||!list||!info||!label)return;
  function visible(show){for(const el of [label,list,info]){el.hidden=!show;el.style.display=show?'':'none';}}
  visible(false);
  let latest=null,busy=false;
  const stamp=v=>new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(v));
  function render(){
    info.textContent='공식 특보와 별개인 내부 시험예측입니다.';
    if(!latest||!['ok','partial'].includes(latest.status)||Date.now()>=new Date(latest.valid_until).getTime()){
      list.replaceChildren();info.textContent='';visible(false);return;
    }
    list.replaceChildren();
    if(!Array.isArray(latest.alerts)||!latest.alerts.length){info.textContent='';visible(false);return;}
    visible(true);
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
