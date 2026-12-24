"""Independent Windows client. Build from the repository root."""
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

root = Path(SPECPATH).parent
backend = root / "backend"
native = root / "native/collider_transport"
name = "ColliderTalk-Independent"
data = [(str(backend / folder), "backend/" + folder) for folder in ("sounds", "sound_schemes")]
data += [(str(native / "licenses"), "licenses")] + collect_data_files("imageio_ffmpeg")
binaries = [(str(native / "target/release/collider_transport.dll"), "."),
            (str(root / "build/dsp/Release/collider_dsp.dll"), ".")]
if (backend / "nvdaControllerClient.dll").exists():
    binaries.append((str(backend / "nvdaControllerClient.dll"), "backend"))
    data.append((str(backend / "nvdaControllerClient_LICENSE.txt"), "backend"))

a = Analysis([str(root / "independent.py")], pathex=[str(backend)], binaries=binaries, datas=data,
             excludes=["TeamTalk5", "backend.TeamTalk5", "teamtalk_client", "backend.teamtalk_client",
                       "media_bot.runtime", "media_bot.client"])
# This Widgets application uses native Windows input and raster profile pictures.
# Qt's automatic plugin collection also brings in Virtual Keyboard, QML and PDF.
unused = {"qtvirtualkeyboardplugin.dll", "qt6virtualkeyboard.dll", "qpdf.dll", "qt6pdf.dll",
          "qt6quick.dll", "qt6qml.dll", "qt6qmlmeta.dll", "qt6qmlmodels.dll", "qt6qmlworkerscript.dll"}
a.binaries = [row for row in a.binaries if Path(row[0]).name.lower() not in unused]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name=name, upx=False)
