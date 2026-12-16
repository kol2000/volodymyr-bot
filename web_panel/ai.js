'use strict';
(() => {
  const root = $('ai');
  let latest, days=30, group='модель', loading=false, testing=false, epoch=0;
  const items = selector => [...root.querySelectorAll(selector)];
  const titles = {primary:'Основная Qwen',secondary:'Вторая Qwen',vision:'Зрение · Gemma'};
  const fmt = n => n==null ? '—' : n.toLocaleString('ru-RU',{maximumFractionDigits:2});
  const secs = n => n==null ? '—' : fmt(n)+' с';
  const pct = (a,b) => b ? fmt(a*100/b)+'%' : '—';
  const stamp = at => new Date(at*1000).toLocaleString('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
  const node = (tag,text='',cls='') => {
    const n=document.createElement(tag); n.textContent=text; n.className=cls; return n;
  };
  function row(title,value,sub='',cls=''){
    const line=node('div','','data-row'),left=node('div');
    left.append(node('strong',title));
    if(sub)left.append(node('small',sub));
    line.append(left,node('span',value,cls));return line;
  }
  function rows(id,list,empty='Нет данных'){
    $(id).replaceChildren(...(list.length?list:[node('p',empty,'hint')]));
  }
  function stats(id,list){
    $(id).replaceChildren(...list.map(([name,value,hint])=>{
      const box=node('article');
      box.append(node('span',name),node('strong',value),node('small',hint));return box;
    }));
  }
  function render(d){
    const p=d.performance, r=d.routes, s=d.services, q=d.runtime, cpu=d.resources;
    const pending=q?.queues.reduce((a,v)=>a+v[0],0);
    const active=q?.queues.filter(v=>v[2]).length;
    const tone=id=>$('reply_tone').querySelector('option[value="'+id+'"]')?.textContent||'—';
    const mode=snapshot?.settings.reply_tone;
    stats('ai-stats',[
      ['Среднее время',secs(p?.avg),p?fmt(p.count)+' ответов за сутки':'Нет замеров'],
      ['Генерация',r?.speed!=null?fmt(r.speed)+' ток/с':'—','Все модели · 24 ч'],
      ['В очереди',fmt(pending),q?'В работе · '+active:'Нет свежих данных'],
      ['Режим общения',mode==='auto'?'Авто':tone(mode),q?.persona?'Последний ответ · '+tone(q.persona):'Настройки диалога']
    ]);
    function status(ok,loaded=true){
      return !ok?['Нет связи','bad']:loaded?['Доступен','good']:['Не загружена','neutral'];
    }
    const list=(s?.models||[]).map(m=>{
      const [text,cls]=status(m.ok,m.loaded);
      return row(titles[m.role],m.loaded?'В памяти':text,m.name,'status-pill '+cls);
    });
    if(s)list.push(row('SearXNG',status(s.search)[0],'Состояние сервиса поиска','status-pill '+status(s.search)[1]));
    rows('ai-services',list,'Проверка сервисов недоступна');
    const policy=snapshot?.settings.virtual_mood;
    const current=policy==='auto'?d.mood:policy;
    const label=$('virtual_mood').querySelector('option[value="'+current+'"]')?.textContent||'—';
    $('ai-stats').lastElementChild.append(node('small','Настроение · '+label));
    rows('ai-load',[row('Процессор',cpu.vm_cpu_percent!=null?fmt(cpu.vm_cpu_percent)+'%':'—'),
      row('Занятая память',cpu.vm_ram_mib!=null?fmt(cpu.vm_ram_mib/1024)+' ГиБ':'—')]);
    rows('ai-queues',q?q.queues.map(([size,max,on],i)=>row(['Диалог','Аналитика','Команды'][i],
      size+' / '+max+(on?' · в работе':' · свободно'))):[],'Состояние очередей устарело или ещё не получено');
    $('ai-policy').textContent=!q?'Ожидаю данные от Бубуса.':q.router?'Маршрутизация диалога включена.':'Маршрутизация выключена на сервере. Работает основная модель.';
    const total=Object.keys(titles).reduce((a,k)=>a+(r?.[k]||0),0);
    rows('ai-routes',total?Object.entries(titles).map(([k,title])=>{
      const n=r[k]||0, line=row(title,fmt(n)+' · '+pct(n,total));
      const bar=node('progress');bar.max=total;bar.value=n;bar.setAttribute('aria-label',title);
      const box=node('div');box.append(line,bar);return box;
    }):[],'Вызовов нет или телеметрия недоступна');
    rows('ai-times',[row('P50 · медиана',secs(p?.p50)),row('P95',secs(p?.p95),'95% ответов заняли не больше этого времени'),
      row('Ошибки вызовов',r?fmt(r.errors||0):'—','Включая обрывы генерации'),
      row('Обращения к резерву',fmt(p?.reserve),'Включая обход временно недоступной модели'),
      row('Смена маршрута',fmt(p?.changes),'Внутри одного запроса · учёт с этапа 2.7')]);
    $('ai-version').textContent='Версия инструкций Бубуса · '+d.version+'. Сравниваются только размеченные ответы.';
    ratings();
    const c=d.checks;
    rows('ai-checks',c?[row('Маршруты',c.routes.join(' / ')),row('Поведение',c.guards.join(' / ')),
      row('Версия проверки',c.version,stamp(c.at)+' МСК'+(c.version===d.version?'':' · другая версия'))]:[],'Проверки ещё не запускались');
  }
  function ratings(){
    const data=latest?.ratings, points=data?.days.slice(-days)||[];
    const [plus,minus,n,seen]=[1,2,3,4].map(i=>points.reduce((a,v)=>a+v[i],0));
    stats('ai-votes',[['Голоса',data?'+'+plus+' / −'+minus:'—','Плюсы и минусы'],
      ['Доля плюсов',pct(plus,plus+minus),'Среди голосов'],['Охват',pct(seen,n),data?seen+' из '+n+' ответов':'Нет данных']]);
    const peak=Math.max(1,...points.map(v=>v[1]+v[2]));
    const describe=v=>v[0]+' · +'+v[1]+' / −'+v[2]+' · оценено '+v[4]+' из '+v[3];
    $('ai-day').textContent=points.length?describe(points.at(-1)):'Статистика недоступна';
    $('ai-chart').replaceChildren(...points.map((v,i)=>{
      const b=node('button','','ai-column');b.type='button';b.setAttribute('aria-label',describe(v));
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 10 100');svg.setAttribute('preserveAspectRatio','none');
      let y=100;
      for(const index of [1,2]){
        const h=v[index]*96/peak; y-=h;
        const rect=document.createElementNS(svg.namespaceURI,'rect');
        for(const [k,val] of Object.entries({x:1,y,width:8,height:h,fill:index===1?'#b4f078':'#ff967c'}))rect.setAttribute(k,val);
        svg.append(rect);
      }
      b.append(svg,node('small',days===7||i%6===0?v[0].slice(0,2):''));
      for(const evt of ['focus','mouseenter','click'])b.addEventListener(evt,()=>$('ai-day').textContent=describe(v));
      return b;
    }));
    rows('ai-issues',Object.entries(data?.issues||{}).sort((a,b)=>b[1]-a[1]).map(([k,n])=>row(k,n)));
    rows('ai-comparison',Object.entries(data?.groups||{}).filter(([k])=>k.startsWith(group+' ')).map(([k,c])=>
      row(k.slice(group.length+1),pct(c.plus,c.plus+c.minus),'+'+c.plus+' / −'+c.minus+' · оценено '+c.rated+' из '+c.total)),
      'Размеченных ответов пока нет');
  }
  async function loadAI(){
    if(loading||root.hidden||$('dashboard').hidden||document.hidden)return;
    loading=true;const current=epoch;
    try{
      const d=await api('/api/ai');
      if(current!==epoch)return;
      latest=d;render(d);$('ai-updated').textContent='Обновлено '+stamp(d.at)+' МСК';
    }catch(e){$('ai-updated').textContent='Данные могли устареть. '+e.message;}
    finally{loading=false;}
  }
  for(const key of ['ai','days','group']){
    const buttons=items('button[data-'+key+']');
    buttons.forEach(b=>b.onclick=()=>{
      buttons.forEach(n=>n.setAttribute('aria-pressed',String(n===b)));
      if(key==='ai')items('[data-ai-page]').forEach(n=>n.hidden=n.dataset.aiPage!==b.dataset.ai);
      else {if(key==='days')days=Number(b.dataset.days);else group=b.dataset.group;ratings();}
    });
  }
  const copies=items('[data-copy]');
  for(const n of copies)if(n.tagName==='SELECT')n.replaceChildren(...Array.from($(n.dataset.copy).options,o=>o.cloneNode(true)));
  function sync(){
    for(const n of copies){
      const prop=n.type==='checkbox'?'checked':'value';n[prop]=$(n.dataset.copy)[prop];
    }
    $('ai-save').disabled=!dirty||busy;
    $('ai-dirty').textContent=dirty?'Есть несохранённые изменения':'Все изменения сохранены';
  }
  $('ai-controls').oninput=e=>{
    const n=e.target;
    if(n.dataset.copy){const prop=n.type==='checkbox'?'checked':'value';$(n.dataset.copy)[prop]=n[prop];}
    changed();sync();
  };
  $('settings-form').addEventListener('input',sync);
  $('ai-save').onclick=()=>{
    const keys=items('#ai-controls input,#ai-controls select').map(n=>n.dataset.copy||n.id);
    if(Object.entries(fields()).some(([k,v])=>!keys.includes(k)&&JSON.stringify(v)!==JSON.stringify(snapshot.settings[k]))&&
       !confirm('Сохранить также изменения из раздела «Настройки»?'))return;
    $('settings-form').requestSubmit();sync();
  };
  window.addEventListener('bubus-settings-loaded',()=>{sync();if(latest)render(latest);});
  window.addEventListener('bubus-save-finished',sync);
  async function test(action){
    if(testing)return;
    const preview=action==='preview', out=$(preview?'ai-result':'ai-check-status'),current=epoch;
    if(preview&&dirty){out.textContent='Сначала сохрани настройки или сбрось изменения.';return;}
    testing=true;items('#ai-preview button,#ai-check').forEach(n=>n.disabled=true);
    out.textContent=preview?'Бубус обдумывает ответ…':'Проверяю маршруты и поведение…';
    try{
      const result=await api('/api/ai/'+action,preview?{question:$('ai-question').value}:{});
      if(current!==epoch)return;
      if(preview)out.replaceChildren(node('p',result.answer),node('small','Время ответа · '+secs(result.seconds)));
      else{
        if(latest){latest.checks=result;render(latest);}
        out.textContent=[result.routes,result.guards].every(([a,b])=>a===b)?'Все проверки пройдены':'Есть ошибки. Проверь результаты выше.';
      }
    }catch(e){if(current===epoch)out.textContent=e.message;}
    finally{testing=false;items('#ai-preview button,#ai-check').forEach(n=>n.disabled=false);}
  }
  $('ai-check').onclick=()=>test('check');
  $('ai-preview').onsubmit=e=>{e.preventDefault();test('preview');};
  new MutationObserver(()=>{if(!root.hidden)loadAI();}).observe(root,{attributes:true,attributeFilter:['hidden']});
  new MutationObserver(()=>{
    if($('dashboard').hidden){epoch++;latest=null;$('ai-result').replaceChildren();$('ai-question').value='';}
    else loadAI();
  }).observe($('dashboard'),{attributes:true,attributeFilter:['hidden']});
  $('refresh').addEventListener('click',loadAI);
  setInterval(loadAI,15000);
})();
