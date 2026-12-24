"""Verify the reusable Android library, including both supported native ABIs."""
from io import BytesIO
from pathlib import Path
import struct
import sys
import zipfile


def main():
    root = Path(__file__).resolve().parent
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "transport/build/outputs/aar/transport-debug.aar"
    with zipfile.ZipFile(path) as archive:
        expected = {f"jni/{abi}/lib{stem}.so" for abi in ("arm64-v8a", "x86_64")
                    for stem in ("collider_transport", "collider_transport_jni", "collider_dsp")}
        actual = {name for name in archive.namelist() if name.endswith(".so")}
        assert actual == expected, (actual, expected)
        assert not any("teamtalk5" in name.casefold() for name in archive.namelist())
        for name in expected:
            data = archive.read(name)
            assert data[:6] == b"\x7fELF\x02\x01", name
            assert struct.unpack_from("<H", data, 18)[0] == (183 if "arm64-v8a" in name else 62), name
            program_offset = struct.unpack_from("<Q", data, 32)[0]
            entry_size, count = struct.unpack_from("<HH", data, 54)
            loads = []
            dynamic = []
            for index in range(count):
                kind, _, offset, address, _, file_size, _, alignment = struct.unpack_from("<IIQQQQQQ", data, program_offset + index * entry_size)
                if kind == 1:  # PT_LOAD
                    assert alignment >= 16384, (name, alignment)
                    loads.append((address, offset, file_size))
                elif kind == 2:  # PT_DYNAMIC
                    dynamic = [struct.unpack_from("<qQ", data, position)
                               for position in range(offset, offset + file_size, 16)]
            string_address = next(value for tag, value in dynamic if tag == 5)
            string_offset = next(offset + string_address - address for address, offset, size in loads
                                 if address <= string_address < address + size)
            def string(value):
                start = string_offset + value
                return data[start:data.index(b"\0", start)].decode("ascii")
            needed = {string(value) for tag, value in dynamic if tag == 1}
            assert all("/" not in item and "\\" not in item for item in needed), (name, needed)
            if name.endswith("libcollider_transport_jni.so"):
                assert "libcollider_transport.so" in needed, (name, needed)
        with zipfile.ZipFile(BytesIO(archive.read("classes.jar"))) as classes:
            assert "org/collidertalk/transport/TransportSession.class" in classes.namelist()
        assert b"org.collidertalk.transport.TransportSession" in archive.read("proguard.txt")
    print(f"Verified both Android ABIs, 16 KiB load alignment, JNI classes and consumer rules in {path.name}.")


if __name__ == "__main__":
    main()
