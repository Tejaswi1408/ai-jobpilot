import {describe,expect,it} from "vitest";
import {label,localDay,split} from "./data";
describe("dashboard formatting",()=>{
  it("formats stage names",()=>expect(label("INTERVIEW_SCHEDULED")).toBe("Interview scheduled"));
  it("removes empty list entries",()=>expect(split("C#, , .NET")).toEqual(["C#",".NET"]));
  it("uses the local calendar day",()=>expect(localDay(new Date("2026-11-24T20:00:00Z"))).toBe("2026-11-25"));
});