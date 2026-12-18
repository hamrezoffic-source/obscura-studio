import tkinter as tk
from tkinter import filedialog
import sys

sys.stdout.reconfigure(encoding="utf-8")

root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
try:
    print(filedialog.askdirectory(title="Obscura — پوشهٔ ذخیره", mustexist=True))
finally:
    root.destroy()
