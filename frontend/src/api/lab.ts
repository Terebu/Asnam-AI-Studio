import { apiBase } from './client'
export type LabCheck = 'exact'|'contains'|'excludes'|'json'
export type LabCase = { input:string; check:LabCheck; expected:string }
export type LabSuite = { id:string; name:string; baseline_prompt:string; cases:LabCase[]; created_at:string }
export type LabScore = { output:string; passed:boolean; elapsed_ms:number }
export type LabState = 'queued'|'running'|'completed'|'failed'|'cancelled'|'interrupted'
export type LabResult = LabCase & { case_index:number; baseline:LabScore|null; candidate:LabScore|null }
export type LabAttempt = {number:number;status:string;candidate_prompt:string|null;candidate_score:number|null;improved:boolean;regressed:boolean;eligible:boolean;holdout_passed:boolean|null;results:{case_index:number;candidate:LabScore|null}[];reason:string|null;started_at:string;finished_at:string|null}
export type LabResearch = {status:string;source_strategy?:string;search_status?:string;sources?:{title?:string;url:string;text?:string;retrieved_at?:string}[];note?:string;error?:string}
export type LabRun = { max_attempts?:number; attempts?:LabAttempt[]; selected_attempt?:number|null; research?:LabResearch|null; experiment?:boolean; phase?:string; note?:string|null; holdout_case_index?:number|null; id:string; suite_id:string; backend:string; model_id:string; baseline_prompt:string; candidate_prompt:string; status:LabState; progress:number; total_cases:number; completed_steps:number; total_steps:number; baseline_score:number|null; candidate_score:number|null; improved:boolean; regressed:boolean; eligible:boolean; results:LabResult[]; error:string|null; created_at:string; finished_at:string|null; suggestion:{status:LabState|'idle';prompt:string|null;error:string|null} }
export type LabProfile = {backend:string;model_id:string;prompt:string;run_id:string;suite_id:string;applied_at:string;previous_count:number}
export type LabScheduleUnit = 'minutes'|'hours'|'days'|'months'
export type LabSchedule = {enabled:boolean;suite_id:string|null;backend:string;model_id:string|null;max_attempts:number;interval:number;unit:LabScheduleUnit;next_due:string|null;last_status:string|null;last_run_id:string|null;last_checked_at:string|null;note:string|null}
export type CapabilityProposal = {id:string;backend:string;model_id:string;gap:string;hypothesis:string;research_topic:string;created_at:string;status:string;note:string;research:{status:string;sources?:{title:string;url:string;text?:string}[]}}
export type LabData = {suites:LabSuite[];runs:LabRun[];profiles:LabProfile[];capability_proposals?:CapabilityProposal[]}
async function request<T>(path:string, data?:unknown):Promise<T>{
  const response=await fetch(apiBase()+'/api/lab'+path,data===undefined?undefined:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
  if(!response.ok){const e=await response.json().catch(()=>({detail:response.statusText}));throw new Error(typeof e.detail==='string'?e.detail:JSON.stringify(e.detail||response.statusText))}
  return response.json()
}
export const labApi={
  list:()=>request<LabData>(''),
  schedule:()=>request<LabSchedule>('/schedule'),
  setSchedule:(data:{suite_id:string;model_id:string;backend:string;max_attempts:number;interval:number;unit:LabScheduleUnit;approved:true})=>request<LabSchedule>('/schedule',data),
  pauseSchedule:()=>request<LabSchedule>('/schedule/pause',{approved:true}),
  create:(data:{name:string;baseline_prompt:string;cases:LabCase[];approved:true})=>request<LabSuite>('/suites',data),
  run:(data:{suite_id:string;model_id:string;backend:string;candidate_prompt:string;approved:true})=>request<LabRun>('/runs',data),
  experiment:(data:{suite_id:string;model_id:string;backend:string;approved:true;max_attempts?:number;research_topic?:string;research_approved?:boolean})=>request<LabRun>('/experiments',data),
  get:(id:string)=>request<LabRun>('/runs/'+encodeURIComponent(id)),
  cancel:(id:string)=>request<LabRun>('/runs/'+encodeURIComponent(id)+'/cancel',{}),
  suggest:(id:string)=>request<LabRun>('/runs/'+encodeURIComponent(id)+'/suggest',{approved:true}),
  apply:(id:string)=>request<{profile:LabProfile|null}>('/runs/'+encodeURIComponent(id)+'/apply',{approved:true}),
  rollback:(backend:string,model_id:string)=>request<{profile:LabProfile|null}>('/profiles/rollback',{backend,model_id,approved:true}),
  profile:(backend:string,modelId:string)=>request<{profile:LabProfile|null}>('/profile?backend='+encodeURIComponent(backend)+'&model_id='+encodeURIComponent(modelId))
}
