// Isolate the real stdio server from the network and record only the request contract.
const fs = require("node:fs");
const fixture = require("./exa_contract.json");
let current;
globalThis.fetch = async (target, init) => {
  const path = new URL(target).pathname;
  const body = init.body && JSON.parse(init.body);
  const beta = new Headers(init.headers).get("exa-beta");
  fs.appendFileSync(process.env.MCP_TEST_LOG, JSON.stringify({path, body, beta}) + "\n");
  const q = body?.query ?? new URL(target).searchParams.get("q");
  if (q === "abort") {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => resolve(Response.json({})), 3000);
      init.signal.addEventListener("abort", () => {
        clearTimeout(timer);
        fs.appendFileSync(process.env.MCP_TEST_LOG, "aborted");
        reject(init.signal.reason);
      }, {once:true});
    });
  }
  if (q === "redirect" && init.redirect !== "error") throw Error("automatic redirect");
  if (q === "no-body") return new Response(null, {status:204});
  if (q === "invalid-param") return new Response("bad request", {status:422});
  if (q === "array") return Response.json([]);
  if (q === "limit-invalid") return new Response("", {status:429,headers:{"retry-after":"-1"}});
  if (q === "bad-json") return new Response("<html>Sorry</html>");
  if (q === "limit") return Response.json({error:{code:"RATE_LIMITED"}}, {status:429,headers:{"retry-after":"31"}});
  if (q === "plan") return Response.json({error:{code:"OPTION_NOT_IN_PLAN",meta:{component:"authentication"}}}, {status:400});
  if (q === "unavailable") return Response.json({error:{code:"OVERLOADED"}}, {status:503});
  if (q === "wait-body") {
    return { async text() {
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => resolve("{}"), 800);
        init.signal.addEventListener("abort", () => {
          clearTimeout(timer);
          reject(init.signal.reason);
        }, {once:true});
      });
    }, ok:true, status:200 };
  }
  if (path.startsWith("/res/")) return Response.json({web:{results:[{url:"https://example.com",title:"Example"}]}});
  if (path === "/agent/runs") {
    current = body.query;
    if (current === "lost") throw Error("offline");
    return Response.json({id:"r", status:"queued"});
  }
  if (path === "/agent/runs/r" && current === "slow") return Response.json({id:"r", status:"running"});
  if (path === "/agent/runs/r" && current === "offline") throw Error("offline");
  if (path.startsWith("/agent/")) return Response.json(fixture.completed);
  if (body.query === "dates") {
    return Response.json({results:[], warnings:[{code:"IGNORED_FIELD", path:"/startPublishedDate", message:"ignored"}]});
  }
  return Response.json(fixture.response);
};
