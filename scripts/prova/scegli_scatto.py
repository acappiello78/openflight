#!/usr/bin/env python3
"""Chi fa scattare la misura. Stampa: suono, radar o annulla."""
import tkinter as tk

root = tk.Tk()
root.title("OpenFlight: scatto")
root.configure(bg="#111111")
root.geometry(f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0")
root.attributes("-fullscreen", True)
scelta = ["annulla"]


def scegli(valore):
    scelta[0] = valore
    root.destroy()


def pulsante(testo, valore, sfondo, colore, punti):
    return tk.Button(
        root, text=testo, command=lambda: scegli(valore), bg=sfondo, fg=colore,
        activebackground=sfondo, activeforeground=colore, relief="flat", bd=0,
        highlightthickness=0, font=("DejaVu Sans", punti, "bold"),
    )


tk.Label(root, text="Chi fa scattare la misura?", bg="#111111", fg="#f2f2f2",
         font=("DejaVu Sans", 26, "bold")).pack(pady=(30, 14))
pulsante("SUONO\ncome il 23 dicembre", "suono", "#ff7a00", "#000000", 24).pack(
    fill="both", expand=True, padx=40, pady=8)
pulsante("RADAR\nsolo con il filo GATE staccato", "radar", "#2f6fd0", "#ffffff", 24).pack(
    fill="both", expand=True, padx=40, pady=8)
pulsante("Annulla", "annulla", "#333333", "#f2f2f2", 18).pack(
    fill="x", padx=40, pady=(8, 30), ipady=12)
root.bind("<Escape>", lambda _evento: scegli("annulla"))
root.mainloop()
print(scelta[0])
