"""Check typical game processes before performing any mod file changes."""
import os,subprocess
def game_running():
    if os.name=="nt":
        result=subprocess.run(["tasklist","/FO","CSV","/NH"],capture_output=True,text=True,timeout=8,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=True)
        import csv
        return any(row and row[0].casefold() in {"ts4.exe","ts4_x64.exe","ts4_dx9_x64.exe","ts4_dx11_x64.exe","thesims4.exe"} for row in csv.reader(result.stdout.splitlines()))
    result=subprocess.run(["ps","-ax","-o","comm="],capture_output=True,text=True,timeout=8,check=True)
    return any(line.strip().split("/")[-1].casefold() in {"the sims 4","ts4","ts4_x64","thesims4"} for line in result.stdout.splitlines())
def require_closed():
    if game_running():raise ValueError("Close The Sims 4 before changing mod files.")
