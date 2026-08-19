"""화면에 필요한 React 파일을 한 번 내려받는다.

번들러를 쓰지 않으므로 Node 를 설치하지 않아도 된다. 내려받은 파일은
저장소에 넣지 않으니 처음 한 번만 실행하면 된다.

실행: python web/fetch_vendor.py
"""
import pathlib
import urllib.request

FILES = {
    "react.production.min.js":
        "https://unpkg.com/react@18.3.1/umd/react.production.min.js",
    "react-dom.production.min.js":
        "https://unpkg.com/react-dom@18.3.1/umd/react-dom.production.min.js",
    "babel.min.js":
        "https://unpkg.com/@babel/standalone@7.25.6/babel.min.js",
}

out = pathlib.Path(__file__).resolve().parent / "vendor"
out.mkdir(parents=True, exist_ok=True)
for name, url in FILES.items():
    request = urllib.request.Request(url, headers={"User-Agent": "etri-capstone/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    (out / name).write_bytes(data)
    print("%-32s %9d bytes" % (name, len(data)))
