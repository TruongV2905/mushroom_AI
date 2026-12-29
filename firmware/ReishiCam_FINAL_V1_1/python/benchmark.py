"""Run a physical capture benchmark after placing a textured mushroom at a known distance."""
import argparse
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from reishi_client import CameraClient, QualityPolicy, SIZES, add_policy_args, capture_with_retry

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url",default="http://192.168.4.1")
    p.add_argument("--distance",type=float,required=True)
    p.add_argument("--size",choices=SIZES,default="5MP")
    p.add_argument("--quality",type=int,default=10)
    p.add_argument("--samples",type=int,default=10)
    p.add_argument("--retries",type=int,default=3)
    p.add_argument("--output",type=Path,default=Path("benchmarks"))
    add_policy_args(p)
    a=p.parse_args()
    if not 1<=a.samples<=100:
        p.error("--samples must be 1..100")
    policy=QualityPolicy(a.min_sharpness,a.min_brightness,a.max_brightness,
                         a.max_dark_fraction,a.max_bright_fraction,a.roi)
    client=CameraClient(a.url)
    run=a.output/(datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")+f"_{a.distance:g}cm_{a.size}")
    results=[]
    for i in range(a.samples):
        started=time.monotonic()
        result=capture_with_retry(client,run,policy=policy,size=a.size,quality=a.quality,
                                  retries=a.retries,distance_cm=a.distance,mushroom_id=f"bench-{i+1:03}")
        entry={"sample":i+1,"accepted":result.accepted,"seconds":round(time.monotonic()-started,2),
               "sharpness":result.metrics.sharpness if result.metrics else None,
               "attempt_count":len(result.attempts),"attempts":result.attempts,
               "file":str(result.path) if result.path else None}
        results.append(entry)
        print(json.dumps(entry,ensure_ascii=False))
    scores=[x["sharpness"] for x in results if x["sharpness"] is not None]
    accepted_count=sum(x["accepted"] for x in results)
    report={"distance_cm":a.distance,"size":a.size,"quality":a.quality,
            "samples":a.samples,"accepted":accepted_count,
            "pass_percent":round(100*accepted_count/a.samples,2),
            "median_sharpness":statistics.median(scores) if scores else None,
            "median_seconds":statistics.median(x["seconds"] for x in results),
            "results":results}
    run.mkdir(parents=True,exist_ok=True)
    (run/"summary.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    print("Summary:",run/"summary.json")
    print(f"Accepted: {accepted_count}/{a.samples} ({report['pass_percent']}%)")
    return 0 if accepted_count==a.samples else 2

if __name__=="__main__":
    raise SystemExit(main())
