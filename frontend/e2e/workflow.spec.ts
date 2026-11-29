import {expect,test} from "@playwright/test";

test("review a listing and confirm an application",async({page,request})=>{
  const fixture=await request.post("/api/resume-versions",{data:{
    name:"Synthetic resume",content:"Software developer with 4 years of experience. Built imaging tools with DICOM and C#.",
  }});
  expect(fixture.ok()).toBeTruthy();
  const seed=await fixture.json();
  const pdf=await request.get("/api/resumes/"+seed.id+"/export/pdf");
  expect(pdf.ok()).toBeTruthy();
  await page.goto("/");
  await expect(page.getByRole("heading",{name:"Overview"})).toBeVisible();
  await page.getByRole("button",{name:"Resumes",exact:true}).click();
  await page.getByLabel("PDF or DOCX, up to 5 MB").setInputFiles({name:"cv.pdf",mimeType:"application/pdf",buffer:await pdf.body()});
  await page.getByRole("button",{name:"Upload resume"}).click();
  await expect(page.getByRole("status")).toHaveText("Resume uploaded");
  await page.getByRole("button",{name:"Settings",exact:true}).click();
  await page.getByLabel("Default resume").selectOption({label:"cv.pdf"});
  await page.getByRole("button",{name:"Save and rescore jobs"}).click();
  await expect(page.getByRole("status")).toHaveText("Settings saved and jobs rescored");
  const settings=await (await request.get("/api/settings")).json();
  expect(settings.profile.skills).toEqual(expect.arrayContaining(["C#","DICOM"]));
  await page.getByRole("button",{name:"Import job",exact:true}).click();
  const form=page.locator("form").filter({has:page.getByRole("button",{name:"Import and score"})});
  await form.getByLabel("Original HTTPS URL").fill("https://example.com/jobs/imaging");
  await form.getByLabel("Job title",{exact:true}).fill(".NET Developer");
  await form.getByLabel("Company",{exact:true}).fill("Example Imaging");
  await form.getByLabel("Location",{exact:true}).fill("Pune");
  await form.getByLabel("Work arrangement").selectOption("hybrid");
  await page.getByLabel("Required skills, comma-separated").fill("C#, DICOM");
  await page.getByLabel("Minimum years").fill("3");
  await page.getByLabel("Maximum years").fill("5");
  await page.getByLabel("Job description").fill("Build healthcare and medical imaging apps with DICOM.");
  await page.getByRole("button",{name:"Import and score"}).click();
  await expect(page.getByText("90% match",{exact:false})).toBeVisible();
  await expect(page.getByRole("link",{name:"View job"})).toHaveAttribute("href","https://example.com/jobs/imaging");
  await page.getByRole("button",{name:"Save job"}).click();
  await expect(page.getByRole("status")).toHaveText("Job shortlisted");
  await page.getByRole("button",{name:"Prepare application"}).click();
  await expect(page.getByLabel("Application status")).toHaveValue("READY_TO_APPLY");
  await expect(page.getByLabel("Screening answers")).toHaveValue(/Confirm before submitting/);
  await page.context().route("https://example.com/jobs/imaging",route=>route.fulfill({body:"Synthetic employer application page"}));
  const popup=page.waitForEvent("popup");
  await page.getByRole("link",{name:"Open application"}).click();
  const employer=await popup;
  await expect(employer.getByText("Synthetic employer application page")).toBeVisible();
  await employer.close();
  await expect(page.getByLabel("Application status")).toHaveValue("READY_TO_APPLY");
  page.once("dialog",dialog=>dialog.dismiss());
  await page.getByLabel("Application status").selectOption("APPLIED");
  await expect(page.getByLabel("Application status")).toHaveValue("READY_TO_APPLY");
  page.once("dialog",dialog=>dialog.accept());
  await page.getByLabel("Application status").selectOption("APPLIED");
  await expect(page.getByLabel("Application status")).toHaveValue("APPLIED");
});

test("process an alert email in the dashboard",async({page})=>{
  await page.goto("/");
  await page.getByRole("button",{name:"Sources",exact:true}).click();
  await page.getByLabel("LinkedIn, Naukri or Indeed alert").setInputFiles("../tests/fixtures/linkedin.eml");
  await page.getByRole("button",{name:"Import alert email"}).click();
  await expect(page.getByRole("status")).toHaveText("Alert email imported");
  await page.getByRole("button",{name:"Import alert email"}).click();
  await expect(page.getByRole("alert")).toContainText("duplicate");
});
