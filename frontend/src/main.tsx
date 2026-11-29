import {useEffect,useState} from "react";
import type {FormEvent,ReactNode} from "react";
import {createRoot} from "react-dom/client";
import {api,label,localDay,split,stages} from "./data";
import type {Application,Job,Notice,Resume,Settings} from "./data";
import "./style.css";

const tabs=["Overview","Jobs","Applications","Resumes","Sources","Settings","Notifications"];
type Sources={gmail:boolean;feeds:string[];runs:{id:number;source:string;status:string;detail:string}[]};
const list=(values:string[])=>values.join(", ")||"Unknown";
const statusOptions=stages.map(s=>[s,label(s)] as [string,string]);
const arrangements=[["","Unknown"],["remote","Remote"],["hybrid","Hybrid"],["on-site","On-site"]] as [string,string][];
type Values=Record<string,FormDataEntryValue>;
const str=(v:Values,k:string)=>String(v[k]??"").trim();
const num=(v:Values,k:string)=>str(v,k)===""?null:Number(v[k]);
const resumeOptions=(resumes:Resume[]):[string,string][]=>[["","None"],...resumes.map(r=>[String(r.id),r.name] as [string,string])];

function field(name:string,title:string,value:string|number|null="",type="text"){
  return <label key={name}>{title}<input name={name} type={type} defaultValue={value??""} step={type==="number"?"any":undefined}/></label>;
}
function area(name:string,title:string,value=""){
  return <label key={name}>{title}<textarea name={name} defaultValue={value} rows={4}/></label>;
}
function select(name:string,title:string,options:[string,string][],value=""){
  return <label key={name}>{title}<select name={name} defaultValue={value}>{options.map(([id,text])=><option key={id} value={id}>{text}</option>)}</select></label>;
}
function Form({children,save,submit}:{children:ReactNode;save:(v:Values)=>void;submit:string}){
  function onSubmit(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    save(Object.fromEntries(new FormData(event.currentTarget)));
  }
  return <form onSubmit={onSubmit} className="form">{children}<button className="primary">{submit}</button></form>;
}
function App(){
  const [tab,setTab]=useState("Overview"),[jobs,setJobs]=useState<Job[]>([]),[apps,setApps]=useState<Application[]>([]);
  const [resumes,setResumes]=useState<Resume[]>([]),[settings,setSettings]=useState<Settings>();
  const [notices,setNotices]=useState<Notice[]>([]),[message,setMessage]=useState(""),[error,setError]=useState("");
  const [selected,setSelected]=useState<number|null>(null),[editing,setEditing]=useState<Resume>();
  const [pending,setPending]=useState(false),[showImport,setShowImport]=useState(false);
  const [filter,setFilter]=useState<Record<string,string>>({});
  const [sources,setSources]=useState<Sources>();
  const [editJob,setEditJob]=useState(false);
  async function reload(){
    const [j,a,r,s,n,sourceData]=await Promise.all([api<Job[]>("jobs"),api<Application[]>("applications"),api<Resume[]>("resumes"),
      api<Settings>("settings"),api<Notice[]>("notifications"),api<Sources>("sources")]);
    setJobs(j);setApps(a);setResumes(r);setSettings(s);setNotices(n);setSources(sourceData);
  }
  async function run(action:()=>Promise<unknown>,feedback="Saved"){
    setPending(true);setError("");setMessage("");
    try{await action();await reload();setMessage(feedback);}
    catch(e){setError(e instanceof Error?e.message:"Unexpected error");}
    finally{setPending(false);}
  }
  useEffect(()=>{
    void run(async()=>{},"");
    const timer=window.setInterval(()=>{void reload().catch(()=>{});},60_000);
    return ()=>window.clearInterval(timer);
  },[]);
  function navigate(next:string){setTab(next);setSelected(null);setEditJob(false);setError("");setMessage("");}
  function update(id:number,status:string){
    const confirmed=status==="APPLIED"&&!apps.find(a=>a.job_id===id)?.applied_at;
    if(confirmed&&!window.confirm("Confirm that you submitted this application on the employer website."))return;
    void run(()=>api("applications/"+id,"PATCH",{status,confirmed}),"Application status updated");
  }
  const current=jobs.find(j=>j.id===selected), application=apps.find(a=>a.job_id===selected);
  const visible=jobs.filter(j=>{
    const has=(value:string,key:string)=>value.toLowerCase().includes((filter[key]??"").toLowerCase());
    return (filter.visibility==="hidden"?j.recommendation==="HIDDEN":filter.visibility==="shortlist"?j.recommendation==="SHORTLISTED":j.recommendation!=="HIDDEN")
      &&has([j.title,j.company,j.location,j.description].join(" "),"query")&&has(j.title,"title")&&has(j.location,"location")
      &&(!filter.platform||j.sources.some(s=>s.platform===filter.platform))
      &&(!filter.arrangement||j.arrangement===filter.arrangement)&&(!filter.score||j.match.score>=Number(filter.score))
      &&(!filter.years||((j.min_years!==null||j.max_years!==null)&&(j.min_years??0)<=Number(filter.years)&&(j.max_years??60)>=Number(filter.years)))
      &&(!filter.salary||(j.currency===(settings?.preferences.currency??"INR")&&(j.salary_max??-1)>=Number(filter.salary)))
      &&(!filter.posted||(j.posted!==null&&j.posted>=filter.posted));
  }).sort((a,b)=>filter.sort==="fresh"?b.discovered.localeCompare(a.discovered):b.match.score-a.match.score);
  const input=(key:string,title:string,type="text")=><label>{title}<input type={type} value={filter[key]??""} onChange={e=>setFilter({...filter,[key]:e.target.value})}/></label>;
  const choose=(key:string,title:string,options:[string,string][]) => <label>{title}<select value={filter[key]??""} onChange={e=>setFilter({...filter,[key]:e.target.value})}><option value="">All</option>{options.map(([value,name])=><option key={value} value={value}>{name}</option>)}</select></label>;
  function card(j:Job){
    return <button className="job" key={j.id} onClick={()=>{setTab("Jobs");setSelected(j.id);setEditJob(false);}}>
      <span className="monogram">{(j.company||j.title||"?").slice(0,2).toUpperCase()}</span>
      <span className="job-info"><strong>{j.title||"Untitled listing"}</strong>
      <small>{[j.company||"Unknown employer",j.location||"Unknown location",j.arrangement].filter(Boolean).join(" / ")}</small>
      <small>{j.sources.map(s=>s.platform).filter((v,i,a)=>a.indexOf(v)===i).join(" / ")}{j.recommendation==="SHORTLISTED"&&" / Saved"}</small></span>
      <span className={j.match.shortlist?"score strong":"score"}>{j.match.score}%</span>
    </button>;
  }
  const metrics:[string,number][]=[["Discovered jobs",jobs.length],["New today",jobs.filter(j=>localDay(new Date(j.discovered+"Z"))===localDay(new Date())).length],
    ["Strong matches",jobs.filter(j=>j.match.shortlist&&j.recommendation!=="HIDDEN").length],["Applications submitted",apps.filter(a=>a.applied_at).length],
    ["Interviews scheduled",apps.filter(a=>a.status==="INTERVIEW_SCHEDULED").length],["Offers received",apps.filter(a=>a.status==="OFFER_RECEIVED").length],
    ["Rejections",apps.filter(a=>a.status==="REJECTED").length],["Pending applications",apps.filter(a=>a.status==="READY_TO_APPLY").length]];
  const demo=()=>void run(()=>api("demo","POST"),"Synthetic jobs loaded");
  return <div className="shell"><aside><div className="brand"><span>JP</span> AI JobPilot</div>
    <nav aria-label="Workspace">{tabs.map(t=><button key={t} className={tab===t?"active":""} onClick={()=>navigate(t)}>{t}{t==="Notifications"&&notices.some(n=>!n.read)&&<i/>}</button>)}</nav>
    <div className="local"><i/> Local workspace</div></aside>
    <main><header><h1>{tab}</h1><button className="primary" onClick={()=>{navigate("Jobs");setShowImport(true);}}>Import job</button></header>
    {error&&<p role="alert" className="error">{error}</p>}{message&&<p role="status" className="message">{message}</p>}
    <fieldset disabled={pending} className="workspace">
    {tab==="Overview"&&<><div className="metrics">{metrics.map(([name,n])=><article key={name}><span>{name}</span><strong>{n}</strong></article>)}</div>
      <section><div className="section-title"><h2>Top opportunities</h2><button onClick={()=>navigate("Jobs")}>Browse jobs</button></div>
      {jobs.some(j=>j.recommendation!=="HIDDEN")?jobs.filter(j=>j.recommendation!=="HIDDEN").sort((a,b)=>b.match.score-a.match.score).slice(0,5).map(card):
        <div className="empty"><p>Import a listing to see your first match.</p><button onClick={demo}>Load demo jobs</button></div>}</section></>}
    {tab==="Jobs"&&<>
      {showImport&&<section><div className="section-title"><h2>Import a listing</h2><button onClick={()=>setShowImport(false)}>Close</button></div>
        <Form submit="Import and score" save={v=>void run(async()=>{
          const j=await api<Job>("jobs","POST",{
            ...Object.fromEntries(["url","title","company","location","arrangement","employment_type","description"].map(k=>[k,str(v,k)])),
            ...Object.fromEntries(["min_years","max_years","salary_min","salary_max"].map(k=>[k,num(v,k)])),
            required_skills:split(str(v,"required_skills")),preferred_skills:split(str(v,"preferred_skills")),
            currency:str(v,"currency").toUpperCase(),posted:str(v,"posted")||null,deadline:str(v,"deadline")||null});
          setSelected(j.id);setShowImport(false);
        },"Job imported")}>
          {field("url","Original HTTPS URL")}{field("title","Job title")}{field("company","Company")}{field("location","Location")}
          {select("arrangement","Work arrangement",arrangements)}
          {select("employment_type","Employment",[["","Unknown"],["full-time","Full-time"],["part-time","Part-time"],["contract","Contract"]])}
          {field("required_skills","Required skills, comma-separated")}{field("preferred_skills","Preferred skills, comma-separated")}
          {field("min_years","Minimum years",null,"number")}{field("max_years","Maximum years",null,"number")}
          {field("salary_min","Minimum annual salary",null,"number")}{field("salary_max","Maximum annual salary",null,"number")}
          {field("currency","Salary currency")}{field("posted","Date posted",null,"date")}{field("deadline","Deadline",null,"date")}{area("description","Job description")}
        </Form></section>}
      {current?<section><div className="section-title"><h2>{current.title||"Untitled listing"}</h2><button onClick={()=>setSelected(null)}>Back to jobs</button></div>
        <p>{current.company||"Unknown employer"} / {current.location||"Unknown location"} / {current.match.score}% match ({current.match.category})</p>
        <p>{current.match.explanation}</p>{!current.match.eligible&&<p className="error">A known requirement falls outside your preferences.</p>}
        <dl><dt>Required skills</dt><dd>{list(current.required_skills)}</dd><dt>Matched skills</dt><dd>{current.match.matched.join(", ")||"None recorded"}</dd>
        <dt>Missing skills</dt><dd>{current.match.missing.join(", ")||"None identified"}</dd>
        <dt>Recommended resume</dt><dd>{resumes.find(r=>r.id===settings?.profile.default_resume)?.name||"Choose a default in Settings"}</dd></dl>
        <p className="description">{current.description||"No description was supplied."}</p>
        <dl><dt>Work arrangement</dt><dd>{current.arrangement||"Unknown"}</dd>
        <dt>Experience</dt><dd>{current.min_years ?? "Unknown"} to {current.max_years ?? "Unknown"} years</dd>
        <dt>Annual salary</dt><dd>{current.salary_min ?? "Unknown"} to {current.salary_max ?? "Unknown"} {current.currency}</dd>
        <dt>Posted</dt><dd>{current.posted || "Unknown"}</dd><dt>Deadline</dt><dd>{current.deadline || "Unknown"}</dd></dl>
        <p>Source links: {current.sources.map(s=><a key={s.url} className="source-link" href={s.url} target="_blank" rel="noopener noreferrer" title={s.provenance}>{s.platform}</a>)}</p>
        {editJob&&<Form key={current.id} submit="Save details and rescore" save={v=>void run(async()=>{
          await api("jobs/"+current.id+"/details","PUT",{title:str(v,"title"),company:str(v,"company"),location:str(v,"location"),
            arrangement:str(v,"arrangement"),description:str(v,"description"),required_skills:split(str(v,"required_skills")),
            preferred_skills:split(str(v,"preferred_skills")),employment_type:str(v,"employment_type"),
            ...Object.fromEntries(["min_years","max_years","salary_min","salary_max"].map(k=>[k,num(v,k)])),
            currency:str(v,"currency").toUpperCase(),posted:str(v,"posted")||null,deadline:str(v,"deadline")||null});setEditJob(false);
        })}>{field("title","Job title",current.title)}{field("company","Company",current.company)}
        {field("location","Location",current.location)}{select("arrangement","Work arrangement",arrangements,current.arrangement)}
        {field("required_skills","Required skills",current.required_skills.join(", "))}
        {field("preferred_skills","Preferred skills",current.preferred_skills.join(", "))}
        {select("employment_type","Employment",[["","Unknown"],["full-time","Full-time"],["part-time","Part-time"],["contract","Contract"]],current.employment_type)}
        {field("min_years","Minimum years",current.min_years,"number")}{field("max_years","Maximum years",current.max_years,"number")}
        {field("salary_min","Minimum annual salary",current.salary_min,"number")}{field("salary_max","Maximum annual salary",current.salary_max,"number")}
        {field("currency","Salary currency",current.currency)}{field("posted","Date posted",current.posted,"date")}
        {field("deadline","Deadline",current.deadline,"date")}{area("description","Description",current.description)}</Form>}
        <div className="actions"><a className="button" href={current.url} target="_blank" rel="noopener noreferrer">View job</a>
        <button onClick={()=>setEditJob(!editJob)}>{editJob?"Cancel edit":"Edit details"}</button>
        <button onClick={()=>void run(()=>api("jobs/"+current.id,"PATCH",{status:"SHORTLISTED"}),"Job shortlisted")}>Save job</button>
        <button className="primary" onClick={()=>void run(async()=>{await api("applications/"+current.id+"/prepare","POST");setTab("Applications");},"Application prepared")}>Prepare application</button>
        {application&&<button onClick={()=>update(current.id,"APPLIED")}>Mark applied</button>}
        <button onClick={()=>void run(async()=>{await api("jobs/"+current.id,"PATCH",{status:current.recommendation==="HIDDEN"?"MATCHED":"HIDDEN"});setSelected(null);})}>{current.recommendation==="HIDDEN"?"Restore job":"Hide job"}</button></div>
      </section>:<section><div className="section-title"><h2>Job search</h2><button onClick={demo}>Load demo jobs</button></div>
        <div className="form filters">{input("query","Search")}{input("title","Job title")}{input("location","Location")}
          {choose("platform","Platform",Array.from(new Set(jobs.flatMap(j=>j.sources.map(s=>s.platform)))).map(s=>[s,s]))}
          {choose("arrangement","Work arrangement",arrangements.slice(1))}{input("years","Experience in years","number")}
          {input("salary","Minimum salary","number")}{input("posted","Posted since","date")}{input("score","Minimum match","number")}
          {choose("visibility","Visibility",[["shortlist","Shortlisted"],["hidden","Hidden"]])}
          {choose("sort","Sort by",[["fresh","Freshness"],["match","Match score"]])}</div>
        {visible.length?visible.map(card):<p className="empty">No jobs match these filters.</p>}</section>}
    </>}
    {tab==="Applications"&&<>
      <section><h2>Application tracker</h2><div className="board">{stages.map(status=><div key={status} className="column" onDragOver={e=>e.preventDefault()} onDrop={e=>{
        e.preventDefault();const id=Number(e.dataTransfer.getData("text/plain"));if(apps.some(a=>a.job_id===id))update(id,status);
      }}><h3>{label(status)}</h3>{apps.filter(a=>a.status===status).map(a=><button key={a.job_id} draggable
        onDragStart={e=>e.dataTransfer.setData("text/plain",String(a.job_id))} onClick={()=>setSelected(a.job_id)}>{jobs.find(j=>j.id===a.job_id)?.title||"Open position"}</button>)}</div>)}</div></section>
      {application&&current&&<section key={application.job_id}><div className="section-title"><h2>{current.title||"Open position"}</h2>
        <a className="button" href={current.url} target="_blank" rel="noopener noreferrer">Open application</a></div>
        <p>{application.summary}</p>
        {application.resume_id&&<button onClick={()=>void run(async()=>{
          const version=await api<Resume>("applications/"+application.job_id+"/tailored-resume","POST");
          setEditing(version);navigate("Resumes");
        },"Tailored resume created for review")}>Create tailored resume version</button>}
        {!!application.keyword_suggestions?.length&&<p>Relevant profile keywords: {list(application.keyword_suggestions)}</p>}
        {!!application.resume_evidence?.length&&<details><summary>Relevant lines from the selected resume</summary><ul>
          {application.resume_evidence.map((line,index)=><li key={index}>{line}</li>)}</ul></details>}
        <ul>{application.checklist.map(item=><li key={item}>{item}</li>)}</ul>
        <label>Application status<select value={application.status} onChange={e=>update(application.job_id,e.target.value)}>
          {statusOptions.map(([s,title])=><option key={s} value={s}>{title}</option>)}</select></label>
        <Form submit="Save application" save={v=>void run(()=>api("applications/"+application.job_id,"PATCH",{
          resume_id:num(v,"resume_id"),cover_letter:str(v,"cover_letter"),screening_answers:str(v,"screening_answers"),notes:str(v,"notes"),
          recruiter:str(v,"recruiter"),channel:str(v,"channel"),interview_date:str(v,"interview_date")||null,follow_up:str(v,"follow_up")||null}))}>
          {select("resume_id","Resume version",resumeOptions(resumes),String(application.resume_id??""))}
          {field("recruiter","Recruiter",application.recruiter)}{field("channel","Channel",application.channel)}
          {field("interview_date","Interview date",application.interview_date,"date")}{field("follow_up","Follow-up date",application.follow_up,"date")}
          {area("cover_letter","Cover letter",application.cover_letter)}{area("screening_answers","Screening answers",application.screening_answers)}
          {area("notes","Notes",application.notes)}</Form></section>}
    </>}
    {tab==="Resumes"&&<><section><h2>Resume versions</h2>
      <Form submit="Upload resume" save={v=>void run(async()=>{const data=new FormData();data.append("file",v.file);setEditing(await api<Resume>("resumes","POST",data));},"Resume uploaded")}>
        <label>PDF or DOCX, up to 5 MB<input required name="file" type="file" accept=".pdf,.docx"/></label></Form>
      {resumes.map(r=><div className="resume" key={r.id}><button onClick={()=>void run(async()=>setEditing(await api<Resume>("resumes/"+r.id)),"")}>{r.name}</button>
        {settings?.profile.default_resume===r.id&&<span>Default</span>}<a href={"/api/resumes/"+r.id+"/export/pdf"}>PDF</a><a href={"/api/resumes/"+r.id+"/export/docx"}>DOCX</a></div>)}</section>
      {editing&&<section key={editing.id}><h2>{editing.name}</h2><p>Detected skills for review: {list(editing.skills??[])}</p>
        {!!editing.experience_mentions?.length&&<p>Experience phrases found: {list(editing.experience_mentions)}</p>}
        {!!editing.project_evidence?.length&&<details><summary>Project lines for review</summary><ul>
          {editing.project_evidence.map((line,index)=><li key={index}>{line}</li>)}</ul></details>}
        <Form submit="Save as new version" save={v=>void run(async()=>setEditing(await api<Resume>("resume-versions","POST",{name:str(v,"name"),content:str(v,"content")})),"New resume version saved")}>
          {field("name","Version name",editing.name)}{area("content","Extracted resume text",editing.content)}</Form></section>}</>}
    {tab==="Sources"&&<section><div className="section-title"><h2>Job sources</h2>
      <button onClick={()=>void run(async()=>{
        const result=await api<{running:boolean;sources:unknown[]}>("sources/collect","POST");
        if(result.running)throw new Error("Collection is already running");
        if(!result.sources.length)throw new Error("Configure Gmail or an employer feed first.");
      },"Collection finished. See the run history below.")}>Collect now</button></div>
      <p>Gmail alerts: {sources?.gmail?"Configured":"Setup required"}</p>
      <p>Employer feeds: {sources?.feeds.length?list(sources.feeds):"Setup required"}</p>
      <p>Automatic submission requires an authorized integration. Applications use manual review.</p>
      <Form submit="Import alert email" save={v=>void run(async()=>{
        const data=new FormData();data.append("file",v.file);
        const result=await api<{imported:number;status:string}>("sources/email","POST",data);
        if(!result.imported)throw new Error("Email processing result: "+result.status);
      },"Alert email imported")}><label>LinkedIn, Naukri or Indeed alert<input required name="file" type="file" accept=".eml,message/rfc822"/></label></Form>
      <h3 className="subheading">Collection history</h3>{sources?.runs.length?sources.runs.map(row=><div className="resume" key={row.id}>
        <strong>{row.source}</strong><span>{label(row.status)} / {row.detail}</span></div>):<p>No collection runs yet.</p>}
    </section>}
    {tab==="Settings"&&settings&&<><SettingsForm settings={settings} resumes={resumes} save={v=>void run(()=>api("settings","PUT",v),"Settings saved and jobs rescored")}/>
      <section><h2>Local data</h2><div className="actions"><a className="button" href="/api/data/export">Export data</a>
      <button onClick={()=>{if(window.prompt("Type DELETE JOBPILOT DATA to remove all workspace records.")==="DELETE JOBPILOT DATA"){
        void run(async()=>{await api("data/delete","POST",{confirmation:"DELETE JOBPILOT DATA"});setEditing(undefined);navigate("Overview");},"Workspace data deleted");
      }}}>Delete local data</button></div></section></>}
    {tab==="Notifications"&&<section><h2>Notifications</h2>{notices.length?notices.map(n=><div className="resume" key={n.id}><span>{n.message}</span>
      {!n.read&&<button onClick={()=>void run(()=>api("notifications/"+n.id,"PATCH"))}>Mark read</button>}</div>):<p className="empty">No notifications yet.</p>}</section>}
    </fieldset></main></div>;
}
function SettingsForm({settings,resumes,save}:{settings:Settings;resumes:Resume[];save:(s:Settings)=>void}){
  const p=settings.profile,f=settings.preferences;
  const profileLists=["skills","domains","employers","projects","education","certifications"] as const;
  const prefLists=["roles","locations","arrangements","employment_types"] as const;
  return <section><h2>Candidate profile and preferences</h2><Form submit="Save and rescore jobs" save={v=>save({
    profile:{...p,name:str(v,"name"),email:str(v,"email"),summary:str(v,"summary"),years:num(v,"years")??p.years,
      notice_period:str(v,"notice_period"),default_resume:num(v,"default_resume"),
      ...Object.fromEntries(profileLists.map(k=>[k,split(str(v,k))]))},
    preferences:{...f,min_years:num(v,"min_years")??f.min_years,max_years:num(v,"max_years")??f.max_years,
      salary_min:num(v,"salary_min"),salary_expected:num(v,"salary_expected"),currency:str(v,"currency").toUpperCase(),
      shortlist:num(v,"shortlist")??f.shortlist,interval_minutes:num(v,"interval_minutes")??f.interval_minutes,
      notifications:str(v,"notifications")==="yes",ai_provider:str(v,"ai_provider"),weights:Object.fromEntries(Object.keys(f.weights).map(k=>[k,num(v,"weight_"+k)??0])),
      ...Object.fromEntries(prefLists.map(k=>[k,split(str(v,k))]))}})}>
    {field("name","Name",p.name)}{field("email","Email",p.email,"email")}{field("years","Years of experience",p.years,"number")}
    {field("notice_period","Notice period",p.notice_period)}{area("summary","Professional summary",p.summary)}
    {profileLists.map(k=>field(k,label(k)+" (comma-separated)",p[k].join(", ")))}
    {select("default_resume","Default resume",resumeOptions(resumes),String(p.default_resume??""))}
    {prefLists.map(k=>field(k,label(k)+" (comma-separated)",f[k].join(", ")))}
    {field("min_years","Minimum role experience",f.min_years,"number")}{field("max_years","Maximum role experience",f.max_years,"number")}
    {field("salary_min","Minimum annual CTC",f.salary_min,"number")}{field("salary_expected","Expected annual CTC",f.salary_expected,"number")}
    {field("currency","Currency",f.currency)}{field("shortlist","Shortlist threshold",f.shortlist,"number")}
    {select("interval_minutes","Collection interval",[["30","Every 30 minutes"],["60","Every hour"],["360","Every 6 hours"],["1440","Daily"]],String(f.interval_minutes))}
    {select("notifications","Dashboard notifications",[["yes","Enabled"],["no","Disabled"]],f.notifications?"yes":"no")}
    {select("ai_provider","Semantic matching",[["deterministic","Offline matching"],["ollama","Local Ollama"],["openai-compatible","OpenAI-compatible cloud"]],f.ai_provider)}
    {Object.entries(f.weights).map(([k,v])=>field("weight_"+k,label(k)+" weight",v,"number"))}
  </Form></section>;
}
createRoot(document.getElementById("root")!).render(<App/>);
