"""Windows launcher for Play to Clinch."""
import ctypes
import os
from pathlib import Path


def support():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Play to Clinch"


def choose_mode(*, check=False):
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Play to Clinch")
    root.resizable(False, False)
    root.configure(background="white")
    mark = tk.PhotoImage(file=str(Path(__file__).parent / "desktop" / "mark.png"))
    root.iconphoto(True, mark)
    frame = tk.Frame(root, background="white", padx=28, pady=24)
    frame.pack()
    tk.Label(frame, text="Play to Clinch", image=mark, compound="left",
             padx=10, bg="white", fg="#174c37", font=("Segoe UI", 21, "bold")).pack(anchor="w")
    choice = []

    def select(mode):
        choice.append(mode)
        root.destroy()

    for mode, label, caption in [
        ("college", "College tennis", "Coach a team, recruit players or follow a league."),
        ("lab", "High school tennis", "Simulate seasons and follow Jefferson’s players.")]:
        tk.Label(frame, text=caption, font=("Segoe UI", 11), bg="white",
                 fg="#20332b").pack(anchor="w", pady=(18, 5))
        button = ttk.Button(frame, text=label, padding=9, command=lambda m=mode: select(m))
        button.pack(fill="x")
        if mode == "college":
            button.focus_set()
        if mode == check:
            root.after(200, button.invoke)
    tk.Label(frame, text="Each game saves separately on this PC.", bg="white",
             fg="#476151", font=("Segoe UI", 10)).pack(anchor="w", pady=(20, 0))
    root.bind("<Escape>", lambda event: root.destroy())
    root.update_idletasks()
    x = max(0, (root.winfo_screenwidth() - root.winfo_width()) // 2)
    y = max(0, (root.winfo_screenheight() - root.winfo_height()) // 2)
    root.geometry(f"+{x}+{y}")
    root.mainloop()
    return choice[0] if choice else None


def show_error(message):
    ctypes.windll.user32.MessageBoxW(None, message, "Play to Clinch", 0x10)


if __name__ == "__main__":
    from desktop_game import launch
    launch()
