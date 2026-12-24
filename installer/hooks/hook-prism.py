"""Include Prism's dynamically imported CFFI module and all wheel notices."""
from importlib.metadata import distribution
from pathlib import Path

dist = distribution("prismatoid")
native = dist.locate_file("prism/_native")
hiddenimports = ["_cffi_backend"]
binaries = [(str(path), "prism/_native") for path in native.iterdir() if path.is_file()
            and (path.suffix in (".pyd", ".dll", ".so", ".dylib") or ".so." in path.name)]
datas = []
for file in dist.files:
    if ".dist-info/licenses/" in file.as_posix():
        relative = Path(*file.parts[2:])
        datas.append((str(dist.locate_file(file)), str("licenses/prismatoid" / relative.parent)))
