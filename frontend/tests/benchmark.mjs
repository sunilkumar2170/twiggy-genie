// Loopback-only benchmark using an isolated demo. No tokens or chat content logged.
import {chromium} from "@playwright/test";
import assert from "node:assert/strict";
const browser=await chromium.launch();
const page=await browser.newPage({baseURL:"http://localhost:3100"});
const calls={}, failures=[];
page.on("request",r=>{
 const url=new URL(r.url());
 if(url.pathname.startsWith("/api/")){
 const k=r.method()+" "+url.pathname;
 calls[k]=(calls[k]||0)+1;
 }
});
page.on("console",m=>{if(m.type()==="error")failures.push("console")});
page.on("pageerror",()=>failures.push("page"));
const round=n=>Math.round(n*10)/10;
function stats(values){
 const a=values.slice(1).sort((a,b)=>a-b);
 return {first:round(values[0]),p50:round(a[Math.ceil(a.length*.5)-1]),p95:round(a[Math.ceil(a.length*.95)-1])};
}
try {
 const home=[];
 for(let i=0;i<4;i++){
 const start=performance.now();
 await page.goto("/",{waitUntil:"commit"});
 await page.waitForFunction(()=>document.querySelector("a.card h3"));
 home.push(round(performance.now()-start));
 if(i===0)console.log("initial",await page.evaluate(()=>{
 const entries=performance.getEntriesByType("resource");
 const js=entries.filter(e=>e.name.includes(".js"));
 return {TTFB:Math.round(performance.getEntriesByType("navigation")[0].responseStart),JSbytes:js.reduce((n,e)=>n+e.encodedBodySize,0),decoded:js.reduce((n,e)=>n+e.decodedBodySize,0),waterfall:entries.filter(e=>e.name.includes("/api/")).map(e=>[new URL(e.name).pathname,Math.round(e.startTime),Math.round(e.responseEnd)])};
 }));
 }
 console.log("home ready",home);
 for(const k in calls)delete calls[k];
 const nav=[];
 for(let i=0;i<6;i++){
 for(const [path,selector] of [["/login","input[type=email]"],["/genie","main h2"]]){
 const start=performance.now();
 await page.evaluate(p=>document.querySelector('nav a[href="'+p+'"]').click(),path);
 await page.waitForFunction(([p,s])=>location.pathname===p&&document.querySelector(s),[path,selector]);
 nav.push(performance.now()-start);
 }}
 console.log("guest nav ms",stats(nav),"requests",calls);
 await page.goto("/login");
 await page.getByText("Try a one-hour demo").click();
 await page.getByLabel("Delivery address").waitFor();
 await page.goto("/restaurants/R001");
 await page.getByText("Add to cart").first().waitFor();
 await page.waitForTimeout(300);
 for(const k in calls)delete calls[k];
 await page.getByText("Add to cart").first().click();
 await page.getByText("Cart · 1").waitFor();
 await page.waitForTimeout(450);
 console.log("one add",calls);
 const routes=["/restaurants?city=Bengaluru&page=1","/restaurants/R001/menu?city=Bengaluru&page=1","/cart","/session","/search?city=Bengaluru&q=dosa"];
 for(const route of routes){
 const timings=await page.evaluate(async path=>{
 const results=[];
 for(let i=0;i<21;i++){
 const start=performance.now(),r=await fetch("/api"+path,{cache:"no-store"});
 if(!r.ok)throw Error("API "+r.status);
 await r.json();results.push(performance.now()-start);
 }
 return results;
 },route);
 console.log(route,stats(timings));
 }
 await page.goto("/genie");
 await page.getByLabel("Draft message").waitFor();
 await page.waitForTimeout(500);
 for(const k in calls)delete calls[k];
 await page.getByLabel("Draft message").fill("I want dosa");
 await page.getByRole("button",{name:"Ask Genie"}).click();
 await page.locator(".assistant").first().waitFor();
 await page.waitForTimeout(650);
 console.log("one chat",calls,"browser errors",failures.length);
 assert.deepEqual(failures,[]);
}finally{await browser.close()}
