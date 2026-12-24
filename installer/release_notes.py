"""Print independent release notes with direct links for the chosen release tag."""
import argparse
from pathlib import Path
from urllib.parse import quote


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="GitHub release tag for the matching installer and source ZIP")
    args = parser.parse_args()
    repository = "https://github.com/TechnoColliderCode/ColliderTalk"
    tag = quote(args.tag, safe="")
    base = f"{repository}/releases/download/{tag}"
    notes = (Path(__file__).resolve().parents[1] / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    notes = notes.split("## Corresponding sources", 1)[0]
    notes = notes.replace("Pending independent Windows release.", f"Independent Windows release {args.tag}.")
    print(notes.rstrip())
    print("\n## Downloads and corresponding sources\n")
    for filename in ("ColliderTalk-Independent-Setup.exe", "ColliderTalk-Independent-Sources.zip"):
        print(f"- [{filename}]({base}/{filename})")
        print(f"- [{filename} SHA-256]({base}/{filename}.sha256)")
    print(f"- [Pinned upstream source downloads]({repository}/blob/{tag}/installer/SOURCE_DOWNLOADS.md)")
    print(f"- [Source build instructions]({repository}/blob/{tag}/installer/SOURCES.md)")


if __name__ == "__main__":
    main()
