"""Mac launcher for Play to Clinch."""
from pathlib import Path
import subprocess


def support():
    return Path.home() / "Library" / "Application Support" / "Play to Clinch"


def show_error(message):
    subprocess.run(["/usr/bin/osascript", "-e", "on run argv",
                    "-e", 'display alert "Play to Clinch" message (item 1 of argv)',
                    "-e", "end run", "--", message])


if __name__ == "__main__":
    from desktop_game import launch
    launch()
