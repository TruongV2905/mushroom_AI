import io
import os
import subprocess
import json
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from PIL import Image
from reishi_client import CameraClient, CameraError
from video import crop_rect, mjpeg_frames, valid_frame, benchmark_stream, record_stream, find_ffmpeg

def jpeg(size=(640,480)):
    b=io.BytesIO();Image.new("RGB",size,(90,120,150)).save(b,format="JPEG");return b.getvalue()

class StreamHandler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        self.send_response(200);self.send_header("Content-Type","multipart/x-mixed-replace; boundary=reishiFrame")
        self.end_headers()
        frame=self.server.frame
        try:
            for _ in range(self.server.count):
                n=len(frame)+10 if self.server.truncate else len(frame)
                self.wfile.write(b"\r\n--reishiFrame\r\nContent-Type: image/jpeg\r\nContent-Length: "+str(n).encode()+b"\r\n\r\n")
                self.wfile.write(frame);self.wfile.flush()
                if self.server.truncate:return
                time.sleep(self.server.interval)
            self.wfile.write(b"\r\n--reishiFrame--\r\n")
        except (BrokenPipeError,ConnectionResetError):pass

class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),StreamHandler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.url=f"http://127.0.0.1:{cls.server.server_port}/stream"
        cls.client=CameraClient(f"http://127.0.0.1:{cls.server.server_port}")
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()
    def setUp(self):
        self.server.frame=jpeg();self.server.count=20;self.server.interval=.025;self.server.truncate=False
    def test_crop_dimensions(self):
        self.assertEqual(crop_rect((1280,720),4), (320,180,480,270))
        self.assertEqual(crop_rect((640,480),1), (640,480,0,0))
        self.assertEqual(crop_rect((800,600),4,(0,1)), (200,150,0,450))
        with self.assertRaises(ValueError):crop_rect((640,480),5)
    def test_stream_parse(self):
        self.server.count=3
        frames=list(mjpeg_frames(self.client.opener,self.url))
        self.assertEqual(len(frames),3);self.assertTrue(all(valid_frame(f,(640,480)) for f in frames))
        self.assertFalse(valid_frame(frames[0],(1280,720)))
    def test_truncated_stream(self):
        self.server.truncate=True
        with self.assertRaises(CameraError):list(mjpeg_frames(self.client.opener,self.url))
    def test_benchmark(self):
        result=benchmark_stream(self.client.opener,self.url,(640,480),.16)
        self.assertTrue(result["complete"]);self.assertGreater(result["fps"],0)
        self.assertEqual(result["invalid_frames"],0)
    def test_mp4_real_encode(self):
        try:ffmpeg=find_ffmpeg()
        except CameraError:self.skipTest("FFmpeg not available")
        self.server.frame=jpeg((1280,720));self.server.count=40
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"video.mp4"
            result=record_stream(self.client.opener,self.url,(1280,720),out,zoom=4,fps=10,duration=.4,ffmpeg=ffmpeg)
            self.assertTrue(result["completed"]);self.assertEqual(result["crop_size"],[320,180])
            self.assertTrue(out.exists());self.assertGreater(out.stat().st_size,100)
            self.assertEqual(result["mp4_frames"],4)
            # Decode actual MP4 and verify first frame dimensions from PNG inside FFmpeg.
            raw=subprocess.check_output([ffmpeg,"-v","error","-i",str(out),"-frames:v","1","-f","image2pipe","-vcodec","png","-threads","1","pipe:1"])
            with Image.open(io.BytesIO(raw)) as im:self.assertEqual(im.size,(320,180))
            self.assertTrue(out.with_suffix(".json").exists())
    def test_ctrl_c_finalizes_mp4(self):
        try:ffmpeg=find_ffmpeg()
        except CameraError:self.skipTest("FFmpeg not available")
        def interrupted(*args):
            yield jpeg()
            time.sleep(.05)
            yield jpeg()
            raise KeyboardInterrupt
        with tempfile.TemporaryDirectory() as d,patch("video.mjpeg_frames",interrupted):
            out=Path(d)/"stopped.mp4"
            result=record_stream(self.client.opener,self.url,(640,480),out,duration=0,ffmpeg=ffmpeg)
            self.assertTrue(result["completed"]);self.assertTrue(result["stopped_by_user"])
            self.assertTrue(out.exists())
            subprocess.run([ffmpeg,"-v","error","-i",str(out),"-f","null","-"],check=True)
    def test_early_disconnect_keeps_partial(self):
        try:ffmpeg=find_ffmpeg()
        except CameraError:self.skipTest("FFmpeg not available")
        self.server.count=3
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"partial.mp4"
            result=record_stream(self.client.opener,self.url,(640,480),out,duration=2,ffmpeg=ffmpeg)
            self.assertFalse(result["completed"]);self.assertTrue(out.exists());self.assertEqual(result["error"],"STREAM_ENDED_EARLY")

if __name__=="__main__":unittest.main()
