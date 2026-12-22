"""Windows: 엔진 실행 파일에 'UTF-8 코드페이지 사용' 표시(매니페스트)를 넣음. 엔진 소스·계산은 그대로, 다시 빌드할 필요 없음.

이유: Windows용 GCC의 std::filesystem은 경로 문자열을 UTF-8로 보는데 한국어 Windows의 기본은 CP949라서,
앱 폴더 경로에 한글이 있으면 'failed to write HBF wear JSON'이나 'Cannot convert character sequence'로 실패함.
Windows 10 1903 이상에서 효과가 있고, 그 아래에서는 표시가 무시됨(전과 같음). 앱이 켜질 때 부르고, 실패해도 원래 파일을 그대로 씀.
"""
import os, subprocess
from pathlib import Path

MANIFEST = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly manifestVersion="1.0" xmlns="urn:schemas-microsoft-com:asm.v1">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{35138b9a-5d96-4fbd-8e2d-a2440225f93a}"/><supportedOS Id="{4a2f28e3-53b9-4441-ba9c-d69d4a4a6e38}"/>
    <supportedOS Id="{1f676c76-80e1-4239-95bb-83d0f6d0da78}"/><supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/></application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <activeCodePage xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings">UTF-8</activeCodePage></windowsSettings></application>
</assembly>
"""
RT_MANIFEST = 24


def _set_manifest(path):
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True); res = lambda i: ctypes.c_void_p(i)
    PROC = ctypes.WINFUNCTYPE(w.BOOL, w.HMODULE, ctypes.c_void_p, ctypes.c_void_p, w.WORD, ctypes.c_void_p)
    k.LoadLibraryExW.restype = w.HMODULE; k.LoadLibraryExW.argtypes = [w.LPCWSTR, w.HANDLE, w.DWORD]
    k.FreeLibrary.argtypes = [w.HMODULE]
    k.EnumResourceLanguagesW.argtypes = [w.HMODULE, ctypes.c_void_p, ctypes.c_void_p, PROC, ctypes.c_void_p]
    k.BeginUpdateResourceW.restype = w.HANDLE; k.BeginUpdateResourceW.argtypes = [w.LPCWSTR, w.BOOL]
    k.UpdateResourceW.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, w.WORD, ctypes.c_char_p, w.DWORD]
    k.EndUpdateResourceW.argtypes = [w.HANDLE, w.BOOL]
    langs = []                                   # 컴파일러가 넣은 기본 매니페스트가 있으면 그 언어 번호까지 지우고 하나만 남김
    m = k.LoadLibraryExW(str(path), None, 0x2)   # LOAD_LIBRARY_AS_DATAFILE
    if m:
        cb = PROC(lambda _m, _t, _n, lang, _p: langs.append(lang) or True)
        k.EnumResourceLanguagesW(m, res(RT_MANIFEST), res(1), cb, None); k.FreeLibrary(m)
    h = k.BeginUpdateResourceW(str(path), False)
    if not h:
        raise ctypes.WinError(ctypes.get_last_error())
    ok = all(k.UpdateResourceW(h, res(RT_MANIFEST), res(1), x, None, 0) for x in langs if x) \
        and k.UpdateResourceW(h, res(RT_MANIFEST), res(1), 0, MANIFEST, len(MANIFEST))
    if not k.EndUpdateResourceW(h, not ok) or not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def ensure(paths):
    """표시가 없는 실행 파일만 사본에 넣어 보고, 사본이 실행되면 바꿔 넣음 → [(파일 이름, 결과)]."""
    out = []
    for p in map(Path, paths):
        if not p.is_file():
            continue
        t = p.with_name(p.stem + ".utf8.tmp.exe")
        try:
            if b"<activeCodePage" in p.read_bytes():
                continue
            t.write_bytes(p.read_bytes()); _set_manifest(t)
            r = subprocess.run([str(t), "--version"], capture_output=True, timeout=60)
            o = subprocess.run([str(p), "--version"], capture_output=True, timeout=60)
            if (r.returncode, r.stdout) != (o.returncode, o.stdout) or b"<activeCodePage" not in t.read_bytes():
                raise OSError("표시를 넣은 사본이 원본처럼 실행되지 않음")
            os.replace(t, p); out.append((p.name, "적용"))
        except Exception as e:  # noqa: BLE001  (백신, 사용 중인 파일 등: 다음에 켤 때 다시 시도)
            out.append((p.name, f"실패: {str(e)[:160]}"))
        finally:
            try:
                t.unlink()
            except OSError:
                pass
    return out
