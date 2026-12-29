import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import numpy as np
from PIL import Image, ImageFilter
from reishi_client import (
    CameraClient,
    CameraError,
    QualityPolicy,
    capture_with_retry,
    inspect_image,
    update_env_camera_source,
)


def jpeg(size=(1600,1200), blur=0, level=None):
    w,h=size
    if level is not None:
        image=Image.new("L",size,level)
    else:
        # high-contrast textured fixture; not a real mushroom image
        y,x=np.indices((h,w))
        image=Image.fromarray(np.where((x//24+y//24)%2==0,60,195).astype("uint8"))
        if blur:image=image.filter(ImageFilter.GaussianBlur(blur))
    buf=io.BytesIO();image.save(buf,format="JPEG",quality=90)
    return buf.getvalue()


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path=="/status":
            raw=b'{"camera_ready":true,"af_ready":true}'
            self.send_response(200);self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        elif self.path=="/wifi/scan":
            raw=json.dumps({"networks":[
                {"ssid":"Farm_2.4G","rssi":-46,"open":False},
                {"ssid":"Guest_Open","rssi":-72,"open":True},
            ]}).encode("utf-8")
            self.send_response(200);self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        elif self.path=="/wifi":
            state=self.server.wifi_states.pop(0) if len(self.server.wifi_states)>1 else self.server.wifi_states[0]
            raw=json.dumps(state).encode("utf-8")
            self.send_response(200);self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        else:self.send_error(404)
    def do_POST(self):
        path=urlsplit(self.path)
        if path.path=="/recover":
            self.server.recoveries+=1
            raw=b"CAMERA_REINITIALIZED";self.send_response(200);self.end_headers();self.wfile.write(raw);return
        if path.path=="/wifi":
            if self.headers.get("X-Reishi-Setup")!="1":
                self.send_error(403);return
            n=int(self.headers.get("Content-Length","0"))
            body=self.rfile.read(n)
            ssid_len=body[0]
            self.server.last_wifi=(body[1:1+ssid_len].decode("utf-8"),body[1+ssid_len:].decode("utf-8"))
            raw=b'{"ok":true,"state":"joining"}'
            self.send_response(200);self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw);return
        if path.path=="/wifi/reset":
            if self.headers.get("X-Reishi-Setup")!="1":
                self.send_error(403);return
            self.server.wifi_resets+=1
            raw=b'{"ok":true,"ap_ssid":"ReishiCam-FINAL","ap_url":"http://192.168.4.1"}'
            self.send_response(200);self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw);return
        if path.path!="/shot":self.send_error(404);return
        query=parse_qs(path.query)
        self.server.queries.append(query)
        item=self.server.responses.pop(0)
        if isinstance(item,int):
            self.send_error(item);return
        if item=="AF_ERROR":
            raw=b"AF_NOT_READY";self.send_response(422);self.end_headers();self.wfile.write(raw);return
        if item=="INCOMPLETE":
            self.send_response(200);self.send_header("Content-Length","100");self.end_headers();self.wfile.write(b"123");return
        size={"5MP":(2560,1920),"UXGA":(1600,1200),"HD":(1280,720)}[query["size"][0]]
        data,af=item
        self.send_response(200)
        self.send_header("Content-Type","image/jpeg")
        self.send_header("X-Image-Width",str(size[0]));self.send_header("X-Image-Height",str(size[1]))
        self.send_header("X-JPEG-Quality",query["quality"][0])
        self.send_header("X-AF-State",af)
        self.send_header("Content-Length",str(len(data)))
        self.end_headers();self.wfile.write(data)


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sharp=jpeg()
        cls.blur=jpeg(blur=15)
        cls.policy=QualityPolicy()
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),MockHandler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.client=CameraClient(f"http://127.0.0.1:{cls.server.server_port}",5)
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()
    def setUp(self):
        self.server.responses=[];self.server.queries=[];self.server.recoveries=0
        self.server.wifi_states=[{"setup":True,"state":"idle","ip":""}]
        self.server.last_wifi=None;self.server.wifi_resets=0
    def test_sharp_vs_blur(self):
        a=inspect_image(self.sharp,self.policy);b=inspect_image(self.blur,self.policy)
        self.assertTrue(a.accepted);self.assertFalse(b.accepted);self.assertGreater(a.sharpness,b.sharpness)
    def test_dark_and_bright(self):
        self.assertIn("DARK",inspect_image(jpeg(level=4),self.policy).reasons)
        self.assertIn("TOO_BRIGHT",inspect_image(jpeg(level=254),self.policy).reasons)
    def test_truncated_dimensions(self):
        with self.assertRaises(CameraError):inspect_image(self.sharp[:-6],self.policy)
        with self.assertRaises(CameraError):inspect_image(self.sharp,self.policy,(2560,1920))
    def test_bad_roi(self):
        with self.assertRaises(ValueError):QualityPolicy(roi=(.9,.1,.5,.6))
        with self.assertRaises(ValueError):QualityPolicy(min_sharpness=float("nan"))
    def test_api_status(self):
        self.assertTrue(self.client.status()["af_ready"])
    def test_wifi_scan_setup_and_reset(self):
        nets=self.client.wifi_scan()
        self.assertEqual(len(nets),2);self.assertEqual(nets[0]["ssid"],"Farm_2.4G")
        self.server.wifi_states=[
            {"setup":True,"state":"joining","ip":""},
            {"setup":True,"state":"joined","ip":"192.168.1.88","hostname":"reishicam.local",
             "lan_url":"http://192.168.1.88","stream_url":"http://192.168.1.88:81/stream"},
        ]
        res=self.client.wifi_setup("Farm_2.4G","secret1234",poll_interval=0.05)
        self.assertEqual(self.server.last_wifi,("Farm_2.4G","secret1234"))
        self.assertEqual(res["ip"],"192.168.1.88")
        with self.assertRaises(ValueError):
            self.client.wifi_setup("Farm_2.4G","short")
        self.server.wifi_states=[{"setup":True,"state":"failed","ip":""}]
        with self.assertRaises(CameraError):
            self.client.wifi_setup("Farm_2.4G","wrongpass123",poll_interval=0.05)
        reset_res=self.client.wifi_reset()
        self.assertTrue(reset_res["ok"]);self.assertEqual(self.server.wifi_resets,1)
    def test_update_env_camera_source(self):
        with tempfile.TemporaryDirectory() as d:
            env_file=Path(d)/".env"
            env_file.write_text("APP_ENV=development\nCAPTURE_CAMERA_SOURCE=rtsp://old\n",encoding="utf-8")
            update_env_camera_source(env_file,"http://192.168.1.88:81/stream","http://192.168.1.88")
            content=env_file.read_text(encoding="utf-8")
            self.assertIn("CAPTURE_CAMERA_SOURCE=http://192.168.1.88:81/stream",content)
            self.assertIn("REISHICAM_URL=http://192.168.1.88",content)
    def test_retry_pass(self):
        self.server.responses=[(self.blur,"FOCUS_REPORTED_LOCKED"),(self.sharp,"FOCUS_REPORTED_LOCKED")]
        with tempfile.TemporaryDirectory() as d:
            result=capture_with_retry(self.client,d,policy=self.policy,size="UXGA",settle_s=0)
            self.assertTrue(result.accepted);self.assertEqual(result.path.parent.name,"accepted")
            self.assertEqual(len(result.attempts),2);self.assertEqual(result.path.read_bytes(),self.sharp)
            self.assertEqual(self.server.queries[0]["focus"],["1"])
            self.assertEqual(len(list((Path(d)/"logs").glob("*.json"))),1)
    def test_reject_all(self):
        self.server.responses=[(self.blur,"FOCUS_REPORTED_LOCKED")]*2
        with tempfile.TemporaryDirectory() as d:
            result=capture_with_retry(self.client,d,policy=self.policy,size="UXGA",retries=2,settle_s=0)
            self.assertFalse(result.accepted);self.assertEqual(result.path.parent.name,"rejected")
            self.assertFalse((Path(d)/"accepted").exists())
    def test_recover_503(self):
        self.server.responses=[503,(self.sharp,"FOCUS_REPORTED_LOCKED")]
        with tempfile.TemporaryDirectory() as d:
            result=capture_with_retry(self.client,d,policy=self.policy,size="UXGA",settle_s=0)
            self.assertTrue(result.accepted);self.assertEqual(self.server.recoveries,1)
    def test_af_not_ready_recovery(self):
        self.server.responses=["AF_ERROR",(self.sharp,"FOCUS_REPORTED_LOCKED")]
        with tempfile.TemporaryDirectory() as d:
            result=capture_with_retry(self.client,d,policy=self.policy,size="UXGA",settle_s=0)
            self.assertTrue(result.accepted);self.assertEqual(self.server.recoveries,1)
    def test_incomplete_http_body(self):
        self.server.responses=["INCOMPLETE"]
        with self.assertRaises(CameraError):self.client.shot(size="UXGA")
    def test_af_must_be_confirmed(self):
        self.server.responses=[(self.sharp,"NOT_REQUESTED")]
        with self.assertRaises(CameraError):self.client.shot(size="UXGA")
    def test_diagnostic_never_accepted(self):
        self.server.responses=[(self.sharp,"NOT_REQUESTED")]
        with tempfile.TemporaryDirectory() as d:
            result=capture_with_retry(self.client,d,policy=self.policy,size="UXGA",focus=False,settle_s=0)
            self.assertFalse(result.accepted);self.assertEqual(result.path.parent.name,"rejected")
    def test_5mp_actual_dimensions(self):
        photo=jpeg((2560,1920))
        self.server.responses=[(photo,"FOCUS_REPORTED_LOCKED")]
        raw,_=self.client.shot()
        self.assertEqual(inspect_image(raw,self.policy,(2560,1920)).width,2560)
    def test_mismatch_jpeg_rejected(self):
        self.server.responses=[(self.sharp,"FOCUS_REPORTED_LOCKED")]
        with tempfile.TemporaryDirectory() as d:
            result=capture_with_retry(self.client,d,policy=self.policy,size="5MP",retries=1,settle_s=0)
            self.assertFalse(result.accepted);self.assertIsNone(result.path)

if __name__=="__main__":unittest.main()
