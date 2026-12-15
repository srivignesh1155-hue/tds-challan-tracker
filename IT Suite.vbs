' Double-click to start the IT Compliance Suite (no command window).
Option Explicit
Dim shell, fso, folder
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = folder
shell.Run "pyw.exe """ & fso.BuildPath(folder, "Scripts\main.py") & """", 1, False
