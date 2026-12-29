"""MJPEG live video benchmark and MP4 recorder for ReishiCam V1.1.
Zoom is a client-side crop; the ESP32 sends unmodified MJPEG frames.
"""
from __future__ import annotations
import argparse
import io
import http.client
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import Request
import uuid
from PIL import Image
from reishi_client import CameraClient, CameraError, MAX_IMAGE_BYTES

PROFILES = {"VGA": ("preview_vga", (640,480),16),
            "SVGA": ("preview_svga",(800,600),16),
            "HD": ("preview_hd",(1280,720),18)}
MAX_LINE=1024


def crop_rect(size, zoom=1.0, center=(.5,.5)):
    """Even crop coordinates and dimensions for H.264/YUV420; no upscaling."""
    w,h=size
    if not math.isfinite(zoom) or not 1<=zoom<=4 or len(center)!=2 or not all(
            math.isfinite(v) and 0<=v<=1 for v in center):
        raise ValueError("Zoom must be 1..4 and center x,y within 0..1")
    cw=max(2,int(w/zoom)//2*2);ch=max(2,int(h/zoom)//2*2)
    x=max(0,min(w-cw,int(center[0]*w-cw/2)//2*2))
    y=max(0,min(h-ch,int(center[1]*h-ch/2)//2*2))
    return cw,ch,x,y


def stream_url_for(base):
    host=urlsplit(base).hostname
    if ":" in host: host="["+host+"]"
    return f"http://{host}:81/stream"


def mjpeg_frames(opener,url,timeout=8.0):
    """Read length-delimited MIME parts. Reject malformed headers and truncated frames."""
    with opener.open(Request(url,headers={"Cache-Control":"no-cache"}),timeout=timeout) as response:
        if response.headers.get_content_type()!="multipart/x-mixed-replace":
            raise CameraError("EXPECTED_MJPEG")
        token=response.headers.get_param("boundary")
        if not token or len(token)>100:
            raise CameraError("INVALID_BOUNDARY")
        boundary=b"--"+token.encode("ascii")
        while True:
            line=response.readline(MAX_LINE+1)
            if not line: return
            if len(line)>MAX_LINE: raise CameraError("BOUNDARY_TOO_LONG")
            if line.strip()==b"": continue
            if line.strip()==boundary+b"--": return
            if line.strip()!=boundary: raise CameraError("INVALID_MULTIPART_BOUNDARY")
            headers={}
            for _ in range(16):
                line=response.readline(MAX_LINE+1)
                if not line or len(line)>MAX_LINE: raise CameraError("INVALID_PART_HEADER")
                if line in (b"\r\n",b"\n"): break
                try:
                    key,val=line.decode("ascii").split(":",1)
                    k=key.strip().lower()
                    if k in headers: raise ValueError("duplicate header")
                    headers[k]=val.strip()
                except ValueError as exc: raise CameraError("INVALID_PART_HEADER") from exc
            else: raise CameraError("TOO_MANY_HEADERS")
            if headers.get("content-type","").lower()!="image/jpeg":
                raise CameraError("INVALID_FRAME_CONTENT_TYPE")
            try: n=int(headers.get("content-length",""))
            except ValueError as exc: raise CameraError("MISSING_FRAME_LENGTH") from exc
            if not 4<=n<=MAX_IMAGE_BYTES: raise CameraError("INVALID_FRAME_LENGTH")
            frame=response.read(n)
            if len(frame)!=n: raise CameraError("TRUNCATED_MJPEG_FRAME")
            yield frame


def valid_frame(raw, expected):
    if raw[:2]!=b"\xff\xd8" or raw[-2:]!=b"\xff\xd9":return False
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format!="JPEG" or im.size!=expected:return False
            im.load()
            return True
    except (OSError,ValueError,Image.DecompressionBombError):return False


def find_ffmpeg():
    path=shutil.which("ffmpeg")
    if path:return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError,RuntimeError) as e:
        raise CameraError("Install FFmpeg or run: py -m pip install -r requirements-video.txt") from e


class Mp4Recorder:
    """Encode a constant-rate MP4, resampling frame arrival times (not invented detail).
    Each elapsed output slot receives the last available camera frame.
    """
    def __init__(self, destination, size, zoom, center, fps, ffmpeg=None):
        if not isinstance(fps,int) or not 1<=fps<=30: raise ValueError("fps must be 1..30")
        self.dest=Path(destination).resolve()
        if self.dest.suffix.lower()!=".mp4":raise ValueError("output must end in .mp4")
        if self.dest.exists():raise FileExistsError(f"Output already exists: {self.dest}")
        self.dest.parent.mkdir(parents=True,exist_ok=True)
        self.temp=self.dest.with_name(self.dest.stem+"."+uuid.uuid4().hex[:8]+".partial.mp4")
        self.crop=crop_rect(size,zoom,center)
        cw,ch,x,y=self.crop
        self.fps=fps;self.written=0;self.previous=None;self.last_elapsed=0.
        self.log=tempfile.TemporaryFile()
        args=[ffmpeg or find_ffmpeg(),"-hide_banner","-loglevel","error","-nostdin","-y",
              "-f","image2pipe","-vcodec","mjpeg","-framerate",str(fps),"-i","pipe:0",
              "-an","-vf",f"crop={cw}:{ch}:{x}:{y}", "-c:v","libx264","-preset","veryfast",
              "-pix_fmt","yuv420p","-movflags","+faststart",str(self.temp)]
        options={"creationflags":subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=="nt" else {"start_new_session":True}
        try:self.proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=self.log,**options)
        except Exception:self.log.close();raise

    def _write_until(self,n):
        if self.previous is None:return
        # Very long gaps are rejected by record(); limit work to 30s per call.
        if n-self.written>30*self.fps:raise CameraError("VIDEO_GAP_TOO_LONG")
        while self.written<n:
            try:self.proc.stdin.write(self.previous)
            except (BrokenPipeError,OSError) as exc:raise CameraError("FFMPEG_PIPE_FAILED") from exc
            self.written+=1

    def add(self,frame,elapsed):
        if not math.isfinite(elapsed) or elapsed<self.last_elapsed:raise ValueError("invalid frame time")
        if self.previous is not None:
            self._write_until(int(elapsed*self.fps))
        self.previous=frame;self.last_elapsed=elapsed

    def finish(self,elapsed=None):
        """Flush valid video and finalize MP4 container. No empty MP4 is published."""
        failure=None
        try:
            if self.previous is not None:
                end=self.last_elapsed+1/self.fps if elapsed is None else max(self.last_elapsed,elapsed)
                self._write_until(max(1,math.ceil(end*self.fps)))
        except (CameraError,OSError,ValueError,http.client.HTTPException) as exc:failure=exc
        try:
            try:self.proc.stdin.close()
            except (BrokenPipeError,OSError):pass
            try:rc=self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill();self.proc.wait();rc=-1
            self.log.seek(0);errors=self.log.read().decode("utf-8","replace")
        finally:self.log.close()
        if failure or rc!=0 or self.written==0 or not self.temp.exists() or self.temp.stat().st_size==0:
            self.temp.unlink(missing_ok=True)
            raise CameraError(f"MP4_NOT_SAVED: {failure or errors or 'no valid frames'}")
        # Never overwrite an existing recording even if another process created it.
        if self.dest.exists():
            raise CameraError(f"Destination appeared; recording retained at {self.temp}")
        os.replace(self.temp,self.dest)
        return self.dest


def prepare(client,profile,quality=None,focus="continuous"):
    mode,size,default_quality=PROFILES[profile]
    if quality is not None and not 8<=quality<=30:raise ValueError("quality must be 8..30")
    client.command("/mode",value=mode,quality=quality if quality is not None else default_quality)
    if focus=="continuous":client.command("/af_continuous")
    elif focus=="single":client.command("/af")
    return size


def stop_stream(client):
    try: CameraClient(client.base_url,timeout=5).command("/stream_stop")
    except (CameraError,OSError):pass


def benchmark_stream(opener,stream_url,size,seconds=10,timeout=8):
    """Return FPS calculated from arrival times of fully decoded valid frames."""
    if not math.isfinite(seconds) or seconds<=0:raise ValueError("seconds must be positive")
    start=time.monotonic();first=None;last=None;good=bad=total=0;error=None
    try:
        frames=mjpeg_frames(opener,stream_url,timeout)
        try:
            for raw in frames:
                now=time.monotonic()
                if valid_frame(raw,size):
                    if first is None:first=now
                    last=now;good+=1;total+=len(raw)
                else:bad+=1
                if now-(first if first is not None else start)>=seconds:break
        finally:frames.close()
    except (CameraError,OSError,ValueError,http.client.HTTPException) as exc:error=str(exc)
    span=(last-first) if first is not None and last is not None else 0
    complete=span>=seconds*.9 if good>1 else False
    return {"width":size[0],"height":size[1],"valid_frames":good,"invalid_frames":bad,
            "fps":round((good-1)/span,2) if span>0 else 0,
            "seconds":round(span,3),"first_frame_seconds":round(first-start,3) if first is not None else None,
            "received_mbit_s":round(total*8/1e6/max(span,.001),3) if span>0 else 0,
            "complete":complete,"error":error}


def record_stream(opener,stream_url,size,destination,*,zoom=1,center=(.5,.5),fps=10,duration=15,timeout=8,ffmpeg=None):
    if not math.isfinite(duration) or duration<0:raise ValueError("duration must be >=0")
    recorder=Mp4Recorder(destination,size,zoom,center,fps,ffmpeg)
    first=last=None;valid=bad=0;interrupted=False;error=None;complete=False
    frames=mjpeg_frames(opener,stream_url,timeout)
    try:
        for raw in frames:
            now=time.monotonic()
            if not valid_frame(raw,size):
                bad+=1
                if bad>30 and valid==0:raise CameraError("NO_VALID_VIDEO_FRAMES")
                if last is not None and now-last>min(timeout+1,30):raise CameraError("VIDEO_GAP_TOO_LONG")
                if duration and first is not None and now-first>=duration:raise CameraError("NO_VALID_FRAME_AT_END")
                continue
            if first is None:first=now
            elapsed=now-first
            if last is not None and now-last>min(timeout+1,30):raise CameraError("VIDEO_GAP_TOO_LONG")
            if duration and elapsed>=duration:
                complete=True;break
            recorder.add(raw,elapsed)
            last=now;valid+=1
    except KeyboardInterrupt:
        interrupted=True
    except (CameraError,OSError,ValueError,http.client.HTTPException) as exc:error=str(exc)
    finally:frames.close()
    # Preserve a playable partial recording on disconnect, but report it as incomplete.
    if first is None or valid==0:
        try:recorder.finish()
        except CameraError:pass
        raise CameraError(error or "NO_VALID_VIDEO_FRAMES")
    elapsed=(last-first) if last is not None else 0.
    target=duration if complete else elapsed+1/fps
    path=recorder.finish(target)
    result={"file":str(path),"source_size":list(size),"crop_size":list(recorder.crop[:2]),
            "zoom":zoom,"center":list(center),"valid_received_frames":valid,"invalid_frames":bad,
            "mp4_frames":recorder.written,"target_fps":fps,"duration_seconds":round(recorder.written/fps,3),
            "completed":complete or interrupted,"stopped_by_user":interrupted,"error":error or (None if complete or interrupted else "STREAM_ENDED_EARLY")}
    path.with_suffix(".json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    return result


def parse_center(text):
    return tuple(map(float,text.split(",")))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    b=sub.add_parser("benchmark",help="measure delivered valid FPS; close browser live first")
    b.add_argument("--profile",choices=[*PROFILES,"all"],default="all")
    b.add_argument("--seconds",type=float,default=10)
    r=sub.add_parser("record",help="record MP4 and stop with Ctrl+C or duration")
    r.add_argument("--profile",choices=PROFILES,default="VGA")
    r.add_argument("--output",type=Path,default=Path("recordings/reishi.mp4"))
    r.add_argument("--zoom",type=float,default=1)
    r.add_argument("--center",type=parse_center,default=(.5,.5))
    r.add_argument("--fps",type=int,default=10,help="MP4 playback FPS (not measured source FPS)")
    r.add_argument("--duration",type=float,default=15,help="seconds; 0 = until Ctrl+C")
    for command in (b,r):
        command.add_argument("--url",default="http://192.168.4.1")
        command.add_argument("--quality",type=int,default=None)
        command.add_argument("--af",choices=["continuous","single","none"],default="continuous")
        command.add_argument("--timeout",type=float,default=8)
        command.add_argument("--stream-url",default=None,help="optional override for testing")
    a=p.parse_args()
    client=None
    try:
        if not math.isfinite(a.timeout) or a.timeout<=0:raise ValueError("timeout must be positive")
        client=CameraClient(a.url)
        url=a.stream_url or stream_url_for(a.url)
        if a.action=="benchmark":
            rows=[]
            for profile in PROFILES if a.profile=="all" else [a.profile]:
                try:
                    sz=prepare(client,profile,a.quality,a.af)
                    report=benchmark_stream(client.opener,url,sz,a.seconds,a.timeout)
                except (CameraError,OSError,ValueError,http.client.HTTPException) as exc:
                    report={"complete":False,"error":str(exc)}
                finally:stop_stream(client)
                report["profile"]=profile;rows.append(report)
                print(json.dumps(report,ensure_ascii=False))
            return 0 if all(x["complete"] and not x["error"] for x in rows) else 2
        crop_rect(PROFILES[a.profile][1],a.zoom,a.center)
        sz=prepare(client,a.profile,a.quality,a.af)
        print("Recording... Ctrl+C to stop",flush=True)
        result=record_stream(client.opener,url,sz,a.output,zoom=a.zoom,center=a.center,
                             fps=a.fps,duration=a.duration,timeout=a.timeout)
        print(json.dumps(result,indent=2))
        return 0 if result["completed"] and not result["error"] else 2
    except (CameraError,OSError,ValueError,http.client.HTTPException) as exc:
        print("ERROR:",exc)
        return 1
    finally:
        if client:stop_stream(client)

if __name__=="__main__":raise SystemExit(main())
