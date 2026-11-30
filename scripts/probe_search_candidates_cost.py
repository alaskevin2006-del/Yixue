"""Compare complete old/new search work inside one SQLite transaction.

Diagnostic only: fresh synthetic metadata from the equivalence regression,
no sockets or SMTP, no downloads, no acceptance claim. Alternating old/new
order limits order bias. Uses actual filtering, views, pagination and SQLite.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/v1"))
from test_search_candidates import SETUP

BODY = r'''
import math, statistics
cases=[]
for keyword in ["Load-00037", "load", "STRASSE", "旧别名", "missing-keyword"]:
    records={"original":[],"candidate":[]}
    for iteration in range(40):
        order=["original","candidate"] if iteration%2 else ["candidate","original"]
        results={}
        for mode in order:
            with core.db() as conn:
                begin,cpu=time.perf_counter(),time.thread_time()
                query=QueryParams({"keyword":keyword,"sort":"latest","page_size":20})
                items=core.rows(conn,"resource") if mode=="original" else domain.resource_candidates(conn,query)
                items=[x for x in items if domain.visible(x,{"id":"user","role":"user"})]
                results[mode]=domain.page([domain.view(conn,x) for x in domain.filtered(conn,items,query)],query)
                records[mode].append({"held_ms":(time.perf_counter()-begin)*1000,"cpu_ms":(time.thread_time()-cpu)*1000})
        assert results["original"]==results["candidate"]
    def summarize(rows):
        out={}
        for field in ("held_ms","cpu_ms"):
            values=sorted(r[field] for r in rows)
            out[field]={"p50":values[19],"p95":values[37],"p99":values[39],"mean":statistics.mean(values)}
        return out
    cases.append({"keyword":keyword,"iterations_per_version":40,"total":results["original"]["total"],
                  "metrics":{mode:summarize(rows) for mode,rows in records.items()},"raw":records})
print(json.dumps(cases))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():
        parser.error("Preserve prior output; use a new path")
    with tempfile.TemporaryDirectory(prefix="yixue-search-cost-") as directory:
        env={k:v for k,v in os.environ.items() if not k.startswith("YIXUE_")}
        env.update(YIXUE_DATA_DIR=directory,YIXUE_ENV="development",
                   YIXUE_EMAIL_DOMAINS="example.test",YIXUE_SMTP_HOST="127.0.0.1",
                   YIXUE_SMTP_MODE="plain",PYTHONDONTWRITEBYTECODE="1")
        cases=json.loads(subprocess.check_output([sys.executable,"-c",SETUP+BODY],cwd=ROOT,env=env,text=True))
    result={"scope":"DB processing diagnostic only; not HTTP/100-user acceptance",
            "temporary_state_removed":not Path(directory).exists(),"cases":cases,
            "domain_sha256":hashlib.sha256((ROOT/'backend/domain.py').read_bytes()).hexdigest(),
            "probe_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    for case in cases:
        print(json.dumps({k:v for k,v in case.items() if k!='raw'},ensure_ascii=False))


if __name__=="__main__":
    main()
