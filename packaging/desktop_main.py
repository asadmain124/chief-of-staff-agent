"""Entry point PyInstaller freezes into the Mac and Windows apps."""
import multiprocessing
import sys

from chief_of_staff.desktop import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
