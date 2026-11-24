// BEGIN: jeraldinekr-max lightning prediction frontend
'use strict';
let horizon = 30;
let activeForecasts = forecastData;
let latestMetadata = null;
function clock(value){return new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(value));}
function dateTime(value){return new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(value))+' KST';}
const names = {'108':'서울','119':'수원','133':'대전','159':'부산'};
const ranges = [ ['0–30km','0_30km',['78.9% / 43.6%','71.9% / 39.5%']], ['30–50km','30_50km',['83.8% / 47.4%','77.5% / 43.8%']], ['50km 이내 전체','within50km',['82.1% / 36.3%','75.8% / 37.1%']] ];
function percent(value) { if(value === undefined || value === null || value === '' || !Number.isFinite(Number(value))) return '자료 없음'; const n=Number(value)*100; return n>0 && n<0.1 ? '0.1% 미만' : n.toFixed(1)+'%'; }
function render() {
 const station=document.querySelector('#station').value;
 const data=activeForecasts[station];
 // Only explicit backend decisions suppress probabilities. Never infer non-occurrence from missing data or rounded zero.
 const value=(minutes,key)=>{
  const probability=data?.['probability_'+minutes+'m_'+key];
  const display=percent(probability);
  if(display==='자료 없음') return display;
  const overall=data?.['occurrence_'+minutes+'m_within50km'];
  const local=data?.['occurrence_'+minutes+'m_'+key];
  return overall===false || local===false ? '-' : display;
 };
 document.querySelector('#location').textContent=names[station]+' 주변';
 document.querySelector('#diagram-station').textContent=names[station];
 const latitude=Number(data?.latitude),longitude=Number(data?.longitude);
 const hasCoordinates=Number.isFinite(latitude)&&Number.isFinite(longitude)&&Math.abs(latitude)<=90&&Math.abs(longitude)<=180;
 const marker=document.querySelector('#station-marker');
 marker.setAttribute('visibility',hasCoordinates?'visible':'hidden');
 document.querySelector('#map-unavailable').hidden=hasCoordinates;
 if(hasCoordinates){
  marker.setAttribute('transform','translate('+((longitude-123)*48)+','+((43.5-latitude)*60)+')');
  document.querySelector('#marker-label').textContent=names[station];
 }

 const reference=latestMetadata?.prediction_time || '2025-08-13T03:00:00+09:00';
 document.querySelector('#window').textContent=clock(reference)+'–'+clock(new Date(new Date(reference).getTime()+horizon*60000))+' 동안';
 document.querySelector('#prediction-time').textContent=dateTime(reference);
 document.querySelector('#radar-time').textContent=latestMetadata?'사용 레이더 '+clock(latestMetadata.radar_time)+' 관측 · '+clock(latestMetadata.calculated_at)+' 계산':'과거 시험 자료';
 const occurrence=data?.['occurrence_'+horizon+'m_within50km'];
 const totalProbability=percent(data?.['probability_'+horizon+'m_within50km']);
 const verdict=totalProbability==='자료 없음'?'예측 정보 없음':occurrence===true?'낙뢰발생':occurrence===false?'낙뢰미발생':'판정 대기';
 document.querySelector('#total-verdict').textContent=verdict;
 document.querySelector('#total').textContent=totalProbability==='자료 없음'?'':'('+totalProbability+')';
 document.querySelector('#rain-location').textContent=names[station]+' 지점';
 const rainScore=percent(data?.rain_probability_60m);
 const rainReady=horizon===60 && rainScore!=='자료 없음';
 document.querySelector('#rain-window').textContent=horizon===60?clock(new Date(new Date(reference).getTime()+3600000))+' 시점 강수 여부':'선택 시간: 향후 30분';
 document.querySelector('#rain-verdict').textContent=horizon!==60?'30분 예측 미학습':!rainReady?'예측 정보 없음':data.rain_occurrence_60m===true?'강수예상':data.rain_occurrence_60m===false?'강수 미발생 예상':'판정 대기';
 document.querySelector('#rain-probability').textContent=rainReady?'('+rainScore+')':'';
 document.querySelector('#rain-description').textContent=horizon===30?'현재 강수 모델은 1시간 뒤만 학습했습니다. 1시간 내를 선택하면 기존 모델의 예측을 볼 수 있습니다.':'강수는 1시간 뒤 지점의 강수 여부, 낙뢰는 향후 1시간 동안의 누적 발생을 예측합니다.';
 document.querySelector('#inner').textContent=value(horizon,'0_30km');
 document.querySelector('#outer').textContent=value(horizon,'30_50km');
 const show=document.querySelector('#show-performance').checked;
 document.querySelector('#probability-rows').innerHTML=ranges.map(([label,key,metrics])=>'<tr><th scope="row">'+label+'</th><td class="probability">'+value(30,key)+'</td><td class="performance" '+(show?'':'hidden')+'>'+metrics[0]+'</td><td class="probability">'+value(60,key)+'</td><td class="performance" '+(show?'':'hidden')+'>'+metrics[1]+'</td></tr>').join('');
 document.querySelectorAll('thead .performance').forEach(el=>el.hidden=!show);
 document.querySelector('#performance-note').hidden=!show;
 document.querySelectorAll('[data-horizon]').forEach(button=>button.setAttribute('aria-pressed',String(Number(button.dataset.horizon)===horizon)));
}
document.querySelector('#station').addEventListener('change',render);
document.querySelector('#show-performance').addEventListener('change',render);
document.querySelectorAll('[data-horizon]').forEach(button=>button.addEventListener('click',()=>{horizon=Number(button.dataset.horizon);render();}));
document.querySelector('#explain').addEventListener('click',()=>document.querySelector('#help').showModal());
document.querySelector('#close-help').addEventListener('click',()=>document.querySelector('#help').close());
const currentButton=document.querySelector('#current-button');
currentButton.addEventListener('click',async()=>{
 const status=document.querySelector('#current-status');
 if(location.protocol==='file:'){
  status.textContent='현시점 예측은 로컬 연결 화면(http://127.0.0.1:8765)에서 실행해 주세요. 파일 화면에서는 API 키 없이 과거 자료만 볼 수 있습니다.';
  return;
 }
 currentButton.disabled=true;
 status.textContent='최신 자료를 요청합니다. GitHub 작업 준비를 포함해 수 분 걸릴 수 있습니다.';
 try{
  const apiBase=document.querySelector('meta[name="current-api"]')?.content||'/api/current';
  const csrf=document.querySelector('meta[name="current-csrf"]')?.content;
  const headers={'Content-Type':'application/json'};
  if(csrf)headers['X-CSRFToken']=csrf;
  const response=await fetch(apiBase,{method:'POST',headers,body:'{}'});
  const request=await response.json();
  if(!response.ok)throw new Error(request.message||'최신 예측 요청에 실패했습니다.');
  const deadline=Date.now()+13*60*1000;
  let complete=false;
  while(Date.now()<deadline){
   await new Promise(resolve=>setTimeout(resolve,4000));
   const polled=await fetch(apiBase+'/'+encodeURIComponent(request.id),{cache:'no-store'});
   if(!polled.ok)throw new Error('작업 상태를 확인할 수 없습니다.');
   const job=await polled.json();
   status.textContent=job.message||'계산 중입니다.';
   if(job.status==='error')throw new Error(job.message);
   if(job.status==='success'){
    const result=job.result;
    if(!result?.forecasts||!Number.isFinite(Date.parse(result.prediction_time))||!Number.isFinite(Date.parse(result.radar_time))||!Number.isFinite(Date.parse(result.calculated_at)))throw new Error('예측 응답 형식이 올바르지 않습니다.');
    activeForecasts=result.forecasts;latestMetadata=result;render();
    status.textContent='최신 시험 예측 완료 · 요청 '+clock(result.requested_at)+' / 예측 기준 '+clock(result.prediction_time)+' / 레이더 관측 '+clock(result.radar_time)+'. 발생 여부는 과거 검증 기준값을 사용한 시험 판정입니다.';
    complete=true;break;
   }
  }
  if(!complete)throw new Error('작업 대기 시간이 초과되었습니다. 잠시 후 다시 확인해 주세요.');
 }catch(error){status.textContent=(error.message||'최신 예측에 실패했습니다.')+' 기존 표시 자료를 유지합니다.';}
 finally{currentButton.disabled=false;}
});
render();
// END: jeraldinekr-max lightning prediction frontend
