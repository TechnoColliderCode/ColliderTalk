"""Independent Windows client. Build from the repository root."""
from pathlib import Path


root = Path(SPECPATH).parent
backend = root / "backend"
native = root / "native/collider_transport"
name = "ColliderTalk-Independent"
data = [(str(backend / "sounds"), "backend/sounds"),
        (str(root / "build/recorder/FFmpeg-n9.0.2/ffmpeg.exe"), "backend"),
        (str(root / "build/windows_media/Release/collider_windows_media.exe"), "backend"),
        (str(native / "licenses"), "licenses")]
binaries = [(str(native / "target/release/collider_transport.dll"), "."),
            (str(root / "build/dsp/Release/collider_dsp.dll"), ".")]

a = Analysis([str(root / "independent.py")], pathex=[str(backend)], binaries=binaries, datas=data,
             hookspath=[str(root / "installer/hooks")],
             excludes=["imageio_ffmpeg", "tkinter", "PIL.ImageTk", "TeamTalk5", "backend.TeamTalk5", "teamtalk_client", "backend.teamtalk_client",
                       "media_bot.runtime", "media_bot.client"])
# This Widgets application uses native Windows input and raster profile pictures.
# Qt's automatic plugin collection also brings in Virtual Keyboard, QML and PDF.
unused = {"qtvirtualkeyboardplugin.dll", "qt6virtualkeyboard.dll", "qpdf.dll", "qt6pdf.dll",
          "qt6quick.dll", "qt6qml.dll", "qt6qmlmeta.dll", "qt6qmlmodels.dll", "qt6qmlworkerscript.dll",
          "ffmpegmediaplugin.dll"}
# Windows 10 and later provide these system components.
def system_crt(name):
    return name == "ucrtbase.dll" or name.startswith("api-ms-win-")

def qt_ffmpeg(destination):
    path = Path(destination)
    return (path.parts[0].lower() == "pyside6"
            and path.name.lower().startswith(("avcodec-", "avformat-", "avutil-", "swscale-",
                                               "swresample-", "avdevice-", "avfilter-")))

a.binaries = [row for row in a.binaries
              if Path(row[0]).name.lower() not in unused
              and not system_crt(Path(row[0]).name.lower())
              and not qt_ffmpeg(row[0])]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name=name, upx=False)
