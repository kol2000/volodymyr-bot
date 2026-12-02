'use strict';
(() => {
const el=id=>document.getElementById(id);
const names={active:'Работает',inactive:'Остановлена',failed:'Ошибка',unknown:'Нет данных','not-found':'Не установлена',ok:'В порядке',warn:'Внимание',error:'Ошибка',pending:'Ожидает',preparing:'Подготовка',ready:'Готов к отправке',published:'Опубликован',uncertain:'Нужна сверка',skipped:'Пропущен',sent:'Отправлен',editing:'Прикрепление',album_editing:'Сборка обзора',album_uncertain:'Нужна сверка обзора',album_attached:'Обзор прикреплён',attached:'Прикреплён',expired:'Поиск завершён',cancelled:'Отменён',baseline:'Архив исключён'};
const kinds={european_league:'Европейские чемпионаты',rpl:'РПЛ',champions_league:'Лига чемпионов',europa_league:'Лига Европы',russian_cup:'Кубок России',national:'Сборные'};
let fetching=false;
function node(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function time(value){return typeof value==='number'&&value>0?new Date(value*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'Нет данных';}
function badge(state){return node('span',names[state]||state,'status-pill '+(['active','ok','published','sent','attached'].includes(state)?'good':['error','failed','uncertain','album_uncertain'].includes(state)?'bad':'neutral'));}
function row(title,value,sub){const r=node('div',undefined,'data-row');const left=node('div');left.append(node('strong',title));if(sub)left.append(node('small',sub));r.append(left,typeof value==='object'?value:node('span',String(value)));return r;}
function empty(id,text='Данные пока недоступны'){el(id).replaceChildren(node('p',text,'empty'));}
function rows(id,values){el(id).replaceChildren(...values);if(!values.length)empty(id,'Пока нет записей');}
function table(id,headers,values){if(!values.length){empty(id,'Пока нет записей');return;}const t=node('table');const h=node('tr');headers.forEach(x=>h.append(node('th',x)));const head=node('thead');head.append(h);const body=node('tbody');values.forEach(values=>{const r=node('tr');values.forEach(value=>{const c=node('td');c.append(typeof value==='object'?value:document.createTextNode(String(value??'—')));r.append(c);});body.append(r);});t.append(head,body);el(id).replaceChildren(t);}
function stats(id,values){el(id).replaceChildren(...values.map(([label,value,hint])=>{const n=node('article');n.append(node('span',label),node('strong',String(value)),node('small',hint));return n;}));}
function view(name){document.querySelectorAll('[data-page]').forEach(n=>n.hidden=n.dataset.page!==name);document.querySelectorAll('[data-view]').forEach(n=>{const yes=n.dataset.view===name;n.classList.toggle('active',yes);n.setAttribute('aria-pressed',String(yes));});}
document.querySelectorAll('[data-view]').forEach(n=>n.addEventListener('click',()=>view(n.dataset.view)));
document.querySelectorAll('[data-open]').forEach(n=>n.addEventListener('click',()=>view(n.dataset.open)));
function render(data){
  const read=name=>data[name]?.available?data[name].data:null;
 const units=read('units'),health=read('health'),yt=read('youtube'),chat=read('chat'),fc=read('forecasts');
 const staleHealth=!health||Date.now()/1000-health.checked>900;
 const alerts=[];
 for(const name of data.errors||[])alerts.push(row(({units:'Службы',health:'Диагностика',youtube:'YouTube',chat:'Чат и память',forecasts:'Прогнозы'})[name]||name,badge('unknown'),'Не удалось прочитать данные. Обновите сводку.'));
 if(units)for(const u of units)if(u.state!=='active')alerts.push(row(u.name,badge(u.state)));
 if(health){if(staleHealth)alerts.push(row('Диагностика устарела',badge('warn'),'Последний снимок: '+time(health.checked)));for(const c of health.components)if(['warn','error'].includes(c.status))alerts.push(row(c.name,badge(c.status),c.detail));}
 if(yt&&(yt.source_error||yt.worker_error||Date.now()/1000-(yt.last_poll||0)>600))alerts.push(row('YouTube: проверьте опрос',badge('warn')));
 if(yt&&((yt.counts.failed||0)+(yt.counts.uncertain||0)>0))alerts.push(row('YouTube: есть проблемные отправки',badge('warn'),'Подробности в разделе «Видео и YouTube».'));
 rows('attention-list',alerts.length?alerts:[row('Активных предупреждений нет',badge('ok'),'По доступным свежим данным')]);
 if(chat&&((chat.video_jobs.uncertain||0)+(chat.video_jobs.album_uncertain||0)>0))alerts.push(row('Видео голов: нужна сверка',badge('warn'),'В журнале остались неподтверждённые прикрепления.'));
 rows('attention-list',alerts.length?alerts:[row('Активных предупреждений нет',badge('ok'),'По доступным свежим данным')]);
 const bot=units?.find(u=>u.id==='volodymyr-bot.service');
 stats('live-stats',[['Основной бот',names[bot?.state]||'Нет данных','Фактическое состояние службы'],['Прогнозов в журнале',fc?fc.total:'—','Один основной прогноз на матч'],['YouTube · опубликовано',yt?yt.counts.published||0:'—','Подтверждённая доставка Telegram'],['Требует внимания',alerts.length,'Ошибки, пропуски данных и статусы']]);
 if(units){rows('service-list',units.filter(u=>!u.id.endsWith('.timer')).map(u=>row(u.name,badge(u.state))));table('schedule-list',['Задача','Состояние','Следующий запуск · МСК','Последний запуск · МСК'],units.filter(u=>u.id.endsWith('.timer')).map(u=>[u.name,badge(u.state),time(u.next),time(u.last)]));}else{empty('service-list');empty('schedule-list');}
 if(health){el('health-time').textContent=(staleHealth?'Устаревший снимок · ':'Проверено · ')+time(health.checked)+' МСК';rows('health-list',health.components.map(c=>row(c.name,badge(Date.now()/1000-(c.checked||0)>7200?'unknown':c.status),c.detail+' · '+time(c.checked))));}else{empty('health-list');el('health-time').textContent='Нет снимка';}
 if(fc){const settled=Object.values(fc.groups).reduce((s,g)=>s+g.settled,0);stats('forecast-stats',[['Записано',fc.total,'Основные прогнозы'],['Ожидают начала',fc.upcoming,'Будущие встречи'],['Результаты проверены',settled,'Завершённые встречи']]);table('forecast-matches',['Матч','Начало · МСК','Прогноз счёта','Модель'],fc.matches.map(r=>[r.home+' — '+r.away,r.time_verified===false?time(r.kickoff).split(',')[0]+' · время не подтверждено':time(r.kickoff),r.score.join(':'),r.model]));rows('forecast-models',fc.models.map(r=>row(r.competition,r.model)));rows('forecast-results',Object.entries(fc.groups).map(([k,g])=>row(kinds[k]||k,g.settled?Math.round(g.accuracy*100)+'% исходов':'Пока нет результатов',`Прогнозов: ${g.forecasts} · проверено: ${g.settled} · точный счёт: ${g.exact}`)));}else{stats('forecast-stats',[['Прогнозы','Нет данных','Журнал недоступен или не прошёл проверку']]);['forecast-matches','forecast-models','forecast-results'].forEach(id=>empty(id));}
 if(yt){rows('youtube-summary',[row('Проверка канала',time(yt.last_poll)+' МСК'),...Object.entries(yt.counts).map(([s,n])=>row(names[s]||s,n))]);table('youtube-recent',['Видео','Состояние','Опубликовано · МСК'],yt.recent.map(r=>{const a=node('a',r.title);a.href='https://www.youtube.com/watch?v='+encodeURIComponent(r.id);a.target='_blank';a.rel='noopener noreferrer';return [a,badge(r.status),time(r.completed)];}));}else{empty('youtube-summary');empty('youtube-recent');}
 if(chat){rows('goal-summary',Object.entries(chat.video_jobs).map(([s,n])=>row(names[s]||s,n)));rows('model-summary',[row('Основная модель',chat.models.model||'Нет данных'),row('Зрение',chat.models.vision_model||'Нет данных'),...['Ollama','Gemma'].map(name=>{const c=health?.components.find(c=>c.name===name);return row(name+' · проверка',badge(c&&!staleHealth&&Date.now()/1000-(c.checked||0)<7200?c.status:'unknown'),c?.detail);})]);if(chat.memory)rows('memory-summary',[row('Участников с актуальными записями',chat.memory.people),...Object.entries(chat.memory.counts).map(([s,n])=>row(({confirmed:'Подтверждено',observed:'Наблюдения',pending:'Требует уточнения'})[s]||s,n))]);else empty('memory-summary');if(chat.archive)rows('archive-summary',[row('Сообщений в архиве',chat.archive.messages),row('Первое сообщение',time(chat.archive.first)),row('Последнее сообщение',time(chat.archive.last))]);else empty('archive-summary');}else ['goal-summary','model-summary','memory-summary','archive-summary'].forEach(id=>empty(id));
 el('overview-time').textContent='Сводка: '+time(data.checked)+' МСК · обновление каждые 15 с';
}
async function loadOverview(){if(fetching||el('dashboard').hidden||document.hidden)return;fetching=true;try{const response=await fetch('/api/overview',{credentials:'same-origin'});if(!response.ok)throw Error();render(await response.json());}catch(e){el('overview-time').textContent='Не удалось обновить сводку. Показанные данные могут устареть.';}finally{fetching=false;}}
window.addEventListener('bubus-settings-loaded',loadOverview);
window.addEventListener('bubus-settings-loaded',()=>el('settings-dot').textContent=dirty?'•':'');
el('settings-form').addEventListener('input',()=>el('settings-dot').textContent=dirty?'•':'');
el('refresh').addEventListener('click',loadOverview);
setInterval(loadOverview,15000);
loadOverview();
})();
