"""Cloudflare usage for a time window, from Cloudflare's own analytics (GraphQL).

    CF_ACCOUNT_ID=<id> python bench/cf_usage.py 2026-12-24T05:29:00Z 2026-12-24T05:41:00Z

Uses wrangler's own login on this machine (read only, never printed, never in the app).
Prints Worker requests, Durable Object requests, rows read and written, and active time.
"""
import json, os, re, sys, urllib.request, pathlib
tok = re.search(r'oauth_token = "([^"]+)"', (pathlib.Path.home()/"Library/Preferences/.wrangler/config/default.toml").read_text()).group(1)
acct = os.environ["CF_ACCOUNT_ID"]  # from: npx wrangler whoami
q = """query($a:String!,$s:Time!,$e:Time!){viewer{accounts(filter:{accountTag:$a}){
 w: workersInvocationsAdaptive(limit:50, filter:{datetime_geq:$s, datetime_leq:$e}){ sum{requests errors subrequests} dimensions{scriptName} }
 d: durableObjectsInvocationsAdaptiveGroups(limit:50, filter:{datetimeMinute_geq:$s, datetimeMinute_leq:$e}){ sum{requests} }
 p: durableObjectsPeriodicGroups(limit:50, filter:{datetimeMinute_geq:$s, datetimeMinute_leq:$e}){ sum{activeTime cpuTime rowsWritten rowsRead inboundWebsocketMsgCount} }
}}}"""
s, e = sys.argv[1], sys.argv[2]
body = json.dumps({"query": q, "variables": {"a": acct, "s": s, "e": e}}).encode()
r = urllib.request.Request("https://api.cloudflare.com/client/v4/graphql", data=body, headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
out = json.load(urllib.request.urlopen(r))
if out.get("errors"): print("errors:", [x.get("message") for x in out["errors"]]); 
print(json.dumps(out.get("data"), indent=1))
