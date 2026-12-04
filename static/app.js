"use strict";
let processData = null, result = null, busy = false;
const $ = id => document.getElementById(id);
const technologies = ["none","manual","rules_api","rpa","classic_ml","ocr_llm_human_review","llm_assistant","template_automation"];
const fmt = value => value == null ? "не определено" : new Intl.NumberFormat("ru-RU", {maximumFractionDigits:2}).format(value);
function node(tag, text, cls) { const el=document.createElement(tag); if(text!==undefined) el.textContent=text; if(cls)el.className=cls; return el; }
function error(message) { $("error").hidden=!message; $("error").textContent=message||""; }
async function api(url, payload) { const response=await fetch(url,payload===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)}); const data=await response.json(); if(!response.ok)throw Error(data.error||"Ошибка запроса"); return data; }
async function guarded(action) { if(busy)return; busy=true; error(""); document.querySelectorAll("button,input,select,textarea").forEach(e=>e.disabled=true); try{await action();}catch(e){error(e.message);}finally{busy=false;document.querySelectorAll("button,input,select,textarea").forEach(e=>e.disabled=e.dataset.locked==="true");} }
async function loadProcess(p) { const next=await api("/api/evaluate",{process:p}); processData=structuredClone(p); result=next; $("workspace").hidden=false; $("processName").textContent=p.name+" · "+p.steps.length+" этапов"; render(); }
async function loadScenario(scenario) { if(!processData)throw Error("Сначала загрузите процесс"); result=await api("/api/evaluate",{process:processData,scenario}); render(); }
function render() {
  $("dirty").hidden=true; $("summary").textContent=result.analysis.summary;
  $("volume").value=result.comparison.comparison_context.monthly_volume; $("rate").value=result.comparison.comparison_context.hourly_cost_rub;
  $("contextNote").textContent=(result.scenario.comparison_context?"Сценарные условия":"Исходные условия")+" применяются к обоим состояниям. Исходный JSON сохранён без изменений.";
  $("recommendations").replaceChildren();
  for(const rec of result.analysis.recommendations){
    const step=processData.steps.find(s=>s.step_id===rec.step_id), card=node("article");
    card.append(node("strong",step.name),node("span",rec.technology,"badge"));
    for(const text of [...rec.signals,rec.rationale,"Ограничение: "+rec.limitation,rec.effect_hypothesis])card.append(node("p",text));
    if(rec.human_control)card.append(node("p","Контроль: "+rec.human_control));
    $("recommendations").append(card);
  }
  renderEditors(); renderMetrics();
  renderGraph("beforeGraph",processData,false); renderGraph("afterGraph",result.comparison.to_be_process,true);
}
function field(parent,title,el){const label=node("label",title);label.append(el);parent.append(label);return el;}
function input(value,type="text"){const el=node("input");el.type=type;el.value=value;return el;}
function text(value){const el=node("textarea");el.value=value||"";return el;}
function select(options,value){const el=node("select");for(const [v,label] of options){const opt=node("option",label);opt.value=v;el.append(opt);}el.value=value;return el;}
function renderEditors(){
  $("editors").replaceChildren();
  processData.steps.forEach((step,i)=>{
    const override=result.scenario.step_overrides.find(o=>o.step_id===step.step_id)||{technology:"none",rationale:"Изменения не назначены."};
    const box=node("details");box.dataset.index=i;box.append(node("summary",step.name+" · "+step.automation_policy));const fields=node("div",undefined,"fields");
    let tech=field(fields,"Технология",select((step.automation_policy==="manual_only"?["manual","none"]:technologies).map(t=>[t,t]),override.technology));tech.dataset.field="technology";
    for(const kind of ["processing","waiting"]){
      const key=kind+"_min",factor=kind+"_factor";
      const mode=field(fields,kind==="processing"?"Активное время":"Ожидание",select([["unchanged","Без изменения"],["value","Минуты"],["factor","Множитель от As-Is"]], key in override?"value":factor in override?"factor":"unchanged"));mode.dataset.field=kind+"_mode";
      const value=field(fields,"Значение (As-Is: "+step[key]+" мин)",input(override[key]??override[factor]??step[key],"number"));value.min=0;value.step="any";value.dataset.field=kind+"_value";
      const assumption=field(fields,"Основание изменения "+(kind==="processing"?"работы":"ожидания"),text(override[kind+"_assumption"]));assumption.dataset.field=kind+"_assumption";
      if(kind==="processing"&&step.automation_policy==="manual_only"){mode.disabled=true;value.disabled=true;mode.dataset.locked="true";value.dataset.locked="true";}
    }
    field(fields,"Обоснование технологии",text(override.rationale)).dataset.field="rationale";
    field(fields,"Кто и как проверяет результат",text(override.human_control)).dataset.field="human_control";
    box.append(fields);$("editors").append(box);
  });
}
function readScenario(){
  function number(value){if(value.trim()===""||!Number.isFinite(Number(value)))throw Error("Заполните числовые поля конечными числами");return Number(value);}
  const scenario={scenario_id:result.scenario.scenario_id,process_id:processData.process_id,name:result.scenario.name,comparison_context:{monthly_volume:number($("volume").value),hourly_cost_rub:number($("rate").value)},step_overrides:[]};
  for(const box of $("editors").children){const get=key=>box.querySelector(`[data-field="${key}"]`).value;const o={step_id:processData.steps[box.dataset.index].step_id,technology:get("technology"),rationale:get("rationale")};
    for(const kind of ["processing","waiting"]){const mode=get(kind+"_mode");if(mode!=="unchanged"){o[kind+(mode==="value"?"_min":"_factor")]=number(get(kind+"_value"));o[kind+"_assumption"]=get(kind+"_assumption");}}
    if(get("human_control").trim())o.human_control=get("human_control");scenario.step_overrides.push(o);
  }return scenario;
}
function renderMetrics(){
  const {as_is:before,to_be:after,delta}=result.comparison;const table=node("table");const head=node("tr");for(const t of ["Показатель","As-Is","To-Be"])head.append(node("th",t));table.append(head);
  for(const [key,label] of [["active_minutes","Работа, мин / операция"],["waiting_minutes","Ожидание, мин / операция"],["cycle_minutes","Цикл, мин / операция"],["monthly_labor_hours","Трудозатраты, ч / месяц"],["monthly_labor_cost_rub","Условная стоимость, ₽ / месяц"]]){const row=node("tr");for(const v of [label,fmt(before[key]),fmt(after[key])])row.append(node("td",v));table.append(row);}
  $("kpis").replaceChildren(table,node("p",`Валовая экономия: ${fmt(delta.gross_labor_saving_rub_per_month)} ₽/мес · ${fmt(delta.monthly_labor_hours_saved)} ч/мес`),node("p",`Сокращение работы: ${fmt(delta.active_reduction_percent)} % · Сокращение цикла: ${fmt(delta.cycle_reduction_percent)} %`));
}
function renderGraph(id,p,isAfter){$(id).replaceChildren();p.steps.forEach((s,i)=>{const box=node("div",undefined,"node");box.append(node("strong",s.name),node("p",s.role+" · "+s.automation_policy),node("p",`Работа ${fmt(s.processing_min)} мин · Ожидание ${fmt(s.waiting_min)} мин`));if(isAfter){const o=result.scenario.step_overrides.find(o=>o.step_id===s.step_id);box.append(node("span",o?.technology||"none","badge"));if(o?.human_control)box.append(node("p",o.human_control));}$(id).append(box);if(i<p.steps.length-1)$(id).append(node("div","↓","arrow"));});}
document.querySelectorAll("[data-example]").forEach(button=>button.onclick=()=>guarded(async()=>loadProcess(await api("/api/examples/"+button.dataset.example))));
$("processFile").onchange=e=>{const file=e.target.files[0];if(file)guarded(async()=>loadProcess(JSON.parse(await file.text())));e.target.value="";};
$("scenarioFile").onchange=e=>{const file=e.target.files[0];if(file)guarded(async()=>loadScenario(JSON.parse(await file.text())));e.target.value="";};
$("demoScenario").onclick=()=>guarded(async()=>loadScenario(await api("/api/examples/scenario")));
$("calculate").onclick=()=>guarded(async()=>loadScenario(readScenario()));
$("reset").onclick=()=>guarded(async()=>loadProcess(processData));
$("resetContext").onclick=()=>guarded(async()=>{const scenario=readScenario();delete scenario.comparison_context;await loadScenario(scenario);});
$("export").onclick=()=>guarded(async()=>{const scenario=readScenario();await loadScenario(scenario);const url=URL.createObjectURL(new Blob([JSON.stringify(scenario,null,2)],{type:"application/json"}));const a=node("a");a.href=url;a.download="scenario.json";a.click();URL.revokeObjectURL(url);});
for(const id of ["editors","volume","rate"])$(id).addEventListener("input",()=>$("dirty").hidden=false);
