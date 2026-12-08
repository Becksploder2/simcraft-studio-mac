"""SimsCraft Studio Mods Center — one workspace, two integrated tools."""
import sys
import tkinter as tk
from tkinter import ttk, messagebox
import sorter, modwatch
def main():
    w=tk.Tk(); w.title("SimsCraft Studio • Mods Center"); w.geometry("1280x820"); w.minsize(1080,650)
    style=ttk.Style();style.theme_use("clam")
    style.configure("TNotebook",background="#111827");style.configure("TNotebook.Tab",padding=(20,9),font=("Helvetica",12,"bold"))
    nb=ttk.Notebook(w);nb.pack(fill="both",expand=True)
    a=tk.Frame(nb,bg="#111827");b=tk.Frame(nb,bg="#111827")
    nb.add(a,text="SimSort • Organize");nb.add(b,text="ModWatch • Updates & compatibility")
    sort=sorter.App(a,embedded=True);watch=modwatch.App(b,embedded=True)
    if len(sys.argv)>1:
        sort.folder.set(sys.argv[1]);watch.path.set(sys.argv[1])
    active=[str(a)]
    def switch(_):
        target=nb.select()
        if target==active[0]:return
        if sort.busy or watch.busy:
            nb.select(active[0]);return
        if target==str(b):
            # Preserve registered source paths; refresh inventory & versions as needed.
            if watch.path.get()!=sort.folder.get():watch.path.set(sort.folder.get())
            watch.scan()
        else:
            if sort.folder.get()!=watch.path.get():sort.folder.set(watch.path.get())
            sort.invalidate()
        active[0]=target
    nb.bind("<<NotebookTabChanged>>",switch)
    def close():
        if sort.busy or watch.busy:messagebox.showinfo("SimsCraft","Wait for the operation to finish.")
        else:w.destroy()
    w.protocol("WM_DELETE_WINDOW",close)
    w.mainloop()
if __name__=="__main__":main()
