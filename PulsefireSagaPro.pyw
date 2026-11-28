"""Double-click launcher (runs without a console window via pythonw.exe); the code is in saga_pro/."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from saga_pro.app import main

if __name__ == "__main__":
    main()
