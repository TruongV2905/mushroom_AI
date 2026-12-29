"""Run host tests. g++ is optional but recommended; no ESP32 hardware required."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root=Path(__file__).resolve().parents[1]
env=os.environ.copy()
env["PYTHONPATH"]=str(root/"python")+os.pathsep+str(root/"tests")
subprocess.run([sys.executable,"-m","unittest","discover","-s",str(root/"tests"),"-p","test_*.py","-v"],env=env,check=True)
compiler=shutil.which("g++")
if not compiler:
    print("SKIP: native C++ mock tests (g++ not installed)")
    raise SystemExit(0)
stub=root/"tests/native/stubs"
af=root/"lib/OV5640_AF/src"
flags=["-std=c++11","-Wall","-Wextra","-Werror","-I"+str(stub),"-I"+str(root/"include"),"-I"+str(af)]
with tempfile.TemporaryDirectory() as d:
    tmp=Path(d)
    subprocess.run([sys.executable,"-c","from test_client import jpeg; from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(jpeg((2560,1920)))",str(tmp/"fixture.jpg")],env=env,check=True)
    binary=tmp/("core.exe" if os.name=="nt" else "core")
    subprocess.run([compiler,*flags,str(root/"tests/native/test_core.cpp"),str(af/"af_driver.cpp"),"-o",str(binary)],check=True)
    subprocess.run([str(binary),str(tmp/"fixture.jpg")],check=True)
    subprocess.run([compiler,*flags,"-fsyntax-only",str(root/"src/main.cpp")],check=True)
    print("PASS: main.cpp C++11 syntax against local mock interfaces (not an ESP32 build)")

    api=tmp/("firmware_api.exe" if os.name=="nt" else "firmware_api")
    subprocess.run([compiler,*flags,str(root/"tests/native/test_firmware_api.cpp"),str(root/"src/main.cpp"),str(af/"af_driver.cpp"),"-o",str(api)],check=True)
    subprocess.run([str(api)],check=True)
