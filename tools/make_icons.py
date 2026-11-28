"""Regenerate assets/app.ico and assets/app.png from icons.py (pure stdlib, any OS)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from saga_pro.ui import icons  # noqa: E402


def main() -> None:
    out_dir = os.path.join(ROOT, "assets")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "app.ico"), "wb") as fh:
        fh.write(icons.app_icon_ico())
    with open(os.path.join(out_dir, "app.png"), "wb") as fh:
        fh.write(icons.app_icon(256).png())
    print(f"Wrote {out_dir}{os.sep}app.ico and app.png")


if __name__ == "__main__":
    main()
