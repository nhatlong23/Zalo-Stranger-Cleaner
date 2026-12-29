import tkinter as tk

root = tk.Tk()
root.title("Test UniKey")
root.geometry("400x150")

entry = tk.Entry(root, width=40, font=("Arial", 14))
entry.pack(padx=20, pady=30)

root.mainloop()