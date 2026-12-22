"""macOS: does the window for choosing a folder open in front of the browser?  (temporary check, run by .github/workflows/mac-picker-check.yml)

Another application (Safari) is brought to the front, as when TrapNote is used. Then each variant of the picker is started from this
background process, a screenshot is taken after a few seconds, the frontmost application is noted, and the picker is stopped.
The screenshots are uploaded; a person looks at them."""
import os, subprocess, sys, time

OUT = sys.argv[1] if len(sys.argv) > 1 else "shots"
os.makedirs(OUT, exist_ok=True)

HEAD = "import sys, os\nimport tkinter as tk\nfrom tkinter import filedialog\n"
ACTIVATE = r'''
def mac_front():
    import ctypes, ctypes.util
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    ident = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
    act = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(("objc_msgSend", objc))
    app = ident(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
    act(app, objc.sel_registerName(b"activateIgnoringOtherApps:"), True)
'''
VARIANTS = {
    # 1. as released (v0.5.0): hidden root window, the dialog on its own
    "1_old": HEAD + 'root = tk.Tk()\nroot.withdraw()\nroot.overrideredirect(True)\nroot.attributes("-topmost", True)\nroot.update_idletasks()\nfiledialog.askdirectory(title="Folder", mustexist=True)\n',
    # 2. the same, after asking AppKit to make the process active
    "2_activate": HEAD + ACTIVATE + 'root = tk.Tk()\nroot.withdraw()\nroot.overrideredirect(True)\nroot.attributes("-topmost", True)\nroot.update_idletasks()\nmac_front()\nroot.update()\nfiledialog.askdirectory(title="Folder", mustexist=True)\n',
    # 3. a small visible window kept above other windows, the dialog attached to it as a sheet
    "3_sheet": HEAD + 'root = tk.Tk()\nroot.title("TrapNote")\nw, h = 520, 64\nroot.geometry("%dx%d+%d+%d" % (w, h, (root.winfo_screenwidth() - w) // 2, root.winfo_screenheight() // 5))\n'
                      'tk.Label(root, text="TrapNote: choose a folder").pack(expand=True)\nroot.attributes("-topmost", True)\nroot.lift()\nroot.update()\nfiledialog.askdirectory(parent=root, title="Folder", mustexist=True)\n',
    # 4. the visible window, and also the request to become active
    "4_sheet_activate": HEAD + ACTIVATE + 'root = tk.Tk()\nroot.title("TrapNote")\nw, h = 520, 64\nroot.geometry("%dx%d+%d+%d" % (w, h, (root.winfo_screenwidth() - w) // 2, root.winfo_screenheight() // 5))\n'
                               'tk.Label(root, text="TrapNote: choose a folder").pack(expand=True)\nroot.attributes("-topmost", True)\nroot.lift()\nroot.update()\nmac_front()\nroot.update()\nfiledialog.askdirectory(parent=root, title="Folder", mustexist=True)\n',
}
COMMANDS = {
    # 5. the dialog of osascript itself (what TrapNote falls back to when tkinter is missing)
    "5_osascript": ["osascript", "-e", 'POSIX path of (choose folder with prompt "Folder")'],
}


def front():
    try:
        asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, timeout=10).stdout.strip()
        return subprocess.run(["lsappinfo", "info", "-only", "name", asn], capture_output=True, text=True, timeout=10).stdout.strip() or asn
    except Exception as e:
        return "? (%s)" % e


def shot(name):
    r = subprocess.run(["screencapture", "-x", os.path.join(OUT, name + ".png")], capture_output=True, text=True, timeout=30)
    return r.returncode, (r.stderr or "").strip()[:120]


print("python", sys.version.split()[0], "| macOS", subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip())
try:
    import tkinter
    print("tk", tkinter.Tcl().eval("info patchlevel"))
except Exception as e:
    print("tkinter:", e)
subprocess.run(["open", "-a", "Safari"], timeout=60)
time.sleep(8)
print("front before:", front(), "| screenshot:", shot("0_before"))
for name in list(VARIANTS) + list(COMMANDS):
    cmd = [sys.executable, "-I", "-c", VARIANTS[name]] if name in VARIANTS else COMMANDS[name]
    subprocess.run(["open", "-a", "Safari"], timeout=60)          # the browser is in front again, as after a click in the page
    time.sleep(3)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(6)
    alive = p.poll() is None
    print("%-18s running: %s | front: %s | screenshot: %s" % (name, alive, front(), shot(name)))
    if alive:
        p.kill()
    out, err = p.communicate(timeout=20)
    if err.strip():
        print("   stderr:", err.decode("utf-8", "replace").strip()[-300:])
    time.sleep(2)
