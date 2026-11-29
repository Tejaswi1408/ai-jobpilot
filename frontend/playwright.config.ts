import {defineConfig} from "@playwright/test";
import {mkdirSync} from "node:fs";
import {resolve} from "node:path";

const root=resolve(process.cwd(),"..");
mkdirSync(resolve(root,"data"),{recursive:true});
const python=process.platform==="win32"?".venv\\Scripts\\python.exe":".venv/bin/python";
export default defineConfig({
  testDir:"./e2e",
  workers:1,
  use:{baseURL:"http://127.0.0.1:8011",
    channel:process.env.PLAYWRIGHT_CHANNEL||undefined},
  webServer:{
    command:python+" -m uvicorn backend.app:app --host 127.0.0.1 --port 8011",
    cwd:root,url:"http://127.0.0.1:8011",
    env:{DATABASE_URL:"sqlite:///data/browser-test-"+process.pid+".db",JOBPILOT_DISABLE_AUTOMATION:"1",JOBPILOT_PORT:"8011"},
  },
});
