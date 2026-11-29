export const stages = ["READY_TO_APPLY","APPLIED","APPLICATION_VIEWED","SHORTLISTED_BY_EMPLOYER","INTERVIEW_SCHEDULED","OFFER_RECEIVED","REJECTED","WITHDRAWN","EXPIRED"];
export const label = (s:string) => s.toLowerCase().replaceAll("_"," ").replace(/^./,c=>c.toUpperCase());
export const split = (s:string) => s.split(",").map(v=>v.trim()).filter(Boolean);
export const localDay = (date:Date) => new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Kolkata",year:"numeric",month:"2-digit",day:"2-digit"}).format(date);
export type Job = {id:number;title:string;company:string;location:string;url:string;arrangement:string;
  description:string;required_skills:string[];recommendation:string;discovered:string;posted:string|null;
  min_years:number|null;max_years:number|null;salary_min:number|null;salary_max:number|null;currency:string;
  deadline:string|null;preferred_skills:string[];employment_type:string;
  sources:{platform:string;url:string;provenance:string}[];
  match:{score:number;category:string;shortlist:boolean;eligible:boolean;matched:string[];missing:string[];unknown:string[];explanation:string}};
export type Application = {job_id:number;status:string;resume_id:number|null;summary:string;cover_letter:string;
  screening_answers:string;checklist:string[];keyword_suggestions?:string[];resume_evidence?:string[];notes:string;recruiter:string;channel:string;applied_at:string|null;
  interview_date:string|null;follow_up:string|null};
export type Resume = {id:number;name:string;content?:string;skills?:string[];experience_mentions?:string[];project_evidence?:string[]};
export type Notice = {id:number;message:string;read:boolean};
export type Settings = {
  profile:{name:string;email:string;summary:string;years:number;skills:string[];domains:string[];notice_period:string;
    default_resume:number|null;employers:string[];projects:string[];education:string[];certifications:string[]};
  preferences:{roles:string[];locations:string[];arrangements:string[];employment_types:string[];
    min_years:number;max_years:number;salary_min:number|null;salary_expected:number|null;currency:string;
    shortlist:number;interval_minutes:number;weights:Record<string,number>;notifications:boolean;ai_provider:string};
};
export async function api<T>(path:string,method="GET",body?:unknown):Promise<T>{
  const multipart=body instanceof FormData;
  const response=await fetch("/api/"+path,{method,headers:body===undefined||multipart?{}:{"Content-Type":"application/json"},
    body:body===undefined?undefined:multipart?body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok) throw new Error(typeof data.detail==="string"?data.detail:
    data.detail?.map((e:{loc:string[];msg:string})=>e.loc.slice(1).join(".")+" "+e.msg).join(", ")||"Request failed");
  return data;
}