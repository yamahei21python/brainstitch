#!/usr/bin/env python3
import json, sys, time, urllib.error, urllib.parse, urllib.request
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE="https://api.apify.com"; HOST="api.apify.com"; CONN="custom.apify"
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a): raise RuntimeError("redirect refused")
def call(method,path,body=None,timeout=120):
    data=json.dumps(body).encode() if body is not None else None
    req=urllib.request.Request(BASE+path,method=method,data=data,
        headers={"Content-Type":"application/json"} if data else {})
    add_surrogate_to_request(req,CONN,allowed_hosts=[HOST])
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=timeout) as r:
            return r.status, read_json_response(r)
    except urllib.error.HTTPError as e:
        raw=e.read().decode("utf-8","replace")
        try: return e.code, json.loads(raw)
        except Exception: return e.code, {"raw":raw[:500]}

if sys.argv[1]=="store":
    q=urllib.parse.quote(sys.argv[2])
    st,resp=call("GET",f"/v2/store?search={q}&limit=10")
    items=(resp.get("data") or {}).get("items") or []
    print(st)
    for it in items:
        print(it.get("username"),"/",it.get("name"),"|",it.get("title"),
              "| users:",it.get("stats",{}).get("totalUsers"),
              "| pricing:",(it.get("currentPricingInfo") or {}).get("pricingModel"))
elif sys.argv[1]=="run":
    actor=sys.argv[2]; body=json.loads(sys.argv[3])
    st,resp=call("POST",f"/v2/acts/{actor}/runs?waitForFinish=180",body,timeout=200)
    d=resp.get("data") or {}
    print(st, d.get("id"), d.get("status"), "dataset:", d.get("defaultDatasetId"),
          "usageUsd:", d.get("usageTotalUsd"))
    if resp.get("error"): print(json.dumps(resp)[:800])
elif sys.argv[1]=="items":
    st,resp=call("GET",f"/v2/datasets/{sys.argv[2]}/items?limit=5&clean=true")
    print(st); print(json.dumps(resp,ensure_ascii=False)[:4000])
