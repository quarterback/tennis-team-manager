"""Mac launcher for Play to Clinch."""
from pathlib import Path
import subprocess


def support():
    return Path.home() / "Library" / "Application Support" / "Play to Clinch"


def choose_mode(*, check=False):
    result = subprocess.run([
        "/usr/bin/osascript", "-e",
        'button returned of (display dialog "College Tennis — Coach a team or follow the league.\n\n'
        'High School Tennis — Simulate seasons in Jefferson and follow players over time.\n\nEach game saves automatically on this Mac." with title "Play to Clinch" '
        'buttons {"Quit", "High School", "College"} default button "College"'
        + (' giving up after 1)' if check else ')')
    ], capture_output=True, text=True, check=True)
    if check:
        return
    return {"College": "college", "High School": "lab", "Quit": None}[result.stdout.strip()]


def show_error(message):
    subprocess.run(["/usr/bin/osascript", "-e", "on run argv",
                    "-e", 'display alert "Play to Clinch" message (item 1 of argv)',
                    "-e", "end run", "--", message])


if __name__ == "__main__":
    from desktop_game import launch
    launch()
