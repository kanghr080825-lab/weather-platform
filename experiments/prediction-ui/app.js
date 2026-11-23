// BEGIN: jeraldinekr-max prediction frontend
'use strict';
// Illustrative fixtures only. Replace through a validated backend response before deployment.
const fixtures = {
  seoul: { name: '서울 · 108', rain: 78, lightning: 64, trend: [[52,28],[68,46],[78,64],[65,48],[43,23]], brief: '우산과 함께,<br>낙뢰도 살펴보세요.' },
  suwon: { name: '수원 · 119', rain: 62, lightning: 38, trend: [[35,14],[48,25],[62,38],[72,44],[58,31]], brief: '비가 올 가능성,<br>미리 살펴보세요.' },
  daejeon: { name: '대전 · 133', rain: 34, lightning: 16, trend: [[20,7],[25,10],[34,16],[42,22],[30,14]], brief: '변하는 하늘을,<br>꾸준히 확인하세요.' },
  busan: { name: '부산 · 159', rain: 86, lightning: 72, trend: [[65,40],[76,58],[86,72],[80,61],[67,42]], brief: '비와 낙뢰 가능성,<br>함께 확인하세요.' }
};
let currentLayer = 'rain';
function render() {
  const data = fixtures[document.querySelector('#station').value];
  for (const key of ['rain', 'lightning']) {
    document.querySelector(`#${key}-value`).textContent = data[key];
    document.querySelector(`#${key}-meter`).style.width = `${data[key]}%`;
    document.querySelector(`#${key}-level`).textContent = data[key] >= 60 ? '높음' : data[key] >= 30 ? '보통' : '낮음';
  }
  document.querySelector('#brief-title').innerHTML = data.brief;
  document.querySelector('#brief').textContent = `${data.name.split(' · ')[0]} 지점의 화면 설계용 예시입니다. 실제 행동 판단에는 기상청 특보와 최신 관측을 확인하세요.`;
  document.querySelector('#map-station').textContent = data.name;
  document.querySelector('#map-title').textContent = `${data.name} ${currentLayer === 'rain' ? '강수' : '낙뢰'} 시연 개략도. 실제 좌표 지도 아님.`;
  document.querySelector('#weather-blobs').style.opacity = String(data[currentLayer] / 100);
  document.querySelector('#hourly-chart').innerHTML = data.trend.map((pair, index) => `<div class="chart-column"><div class="bar-pair" role="img" aria-label="${13 + index}시 시연 강수 ${pair[0]}%, 낙뢰 ${pair[1]}%"><i style="height:${pair[0]}%"><b>${pair[0]}</b></i><i style="height:${pair[1]}%"><b>${pair[1]}</b></i></div><small>${13 + index}:00</small></div>`).join('');
}
document.querySelector('#station').addEventListener('change', render);
document.querySelectorAll('[data-layer]').forEach(button => button.addEventListener('click', () => {
  currentLayer = button.dataset.layer;
  document.querySelectorAll('[data-layer]').forEach(item => {
    item.classList.toggle('selected', item === button);
    item.setAttribute('aria-pressed', String(item === button));
  });
  document.querySelector('#map-lightning').setAttribute('visibility', currentLayer === 'lightning' ? 'visible' : 'hidden');
  document.querySelector('#legend-title').textContent = currentLayer === 'rain' ? '강수 가능성' : '낙뢰 가능성';
  render();
}));
let toastTimer;
document.querySelector('#refresh').addEventListener('click', () => {
  render();
  const toast = document.querySelector('#toast');
  toast.textContent = '시연 자료를 다시 표시했습니다. 실제 자료를 조회하지 않았습니다.';
  toast.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('show'), 3500);
});
render();
// END: jeraldinekr-max prediction frontend
