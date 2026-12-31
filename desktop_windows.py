"""Windows launcher for Play to Clinch."""
import ctypes
import os
from pathlib import Path


def support():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Play to Clinch"


def show_error(message):
    ctypes.windll.user32.MessageBoxW(None, message, "Play to Clinch", 0x10)


if __name__ == "__main__":
    from desktop_game import launch
    launch()
