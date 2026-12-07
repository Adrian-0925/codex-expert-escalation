"""Codex Relay control panel: one switch and the default models. Run with pythonw (no console).

Changes apply to Codex threads started after the change; a thread that is already open keeps the
setup it started with.
"""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))

from relay import settings  # noqa: E402

EFFORT_LABEL = {"low": "低", "medium": "中", "high": "高", "xhigh": "极高"}


def effort_text(e: str) -> str:
    return f"{EFFORT_LABEL[e]} ({e})" if e in EFFORT_LABEL else e


def effort_value(text: str) -> str:
    return text.rsplit("(", 1)[-1].rstrip(")") if "(" in text else text


class Panel:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.models: list[dict] = []
        root.title("Codex Relay")
        root.resizable(False, False)
        try:
            root.tk.call("tk", "scaling", root.winfo_fpixels("1i") / 72.0)
        except tk.TclError:
            pass
        f = ttk.Frame(root, padding=16)
        f.grid()

        self.state_var = tk.StringVar(value="读取中…")
        ttk.Label(f, textvariable=self.state_var, font=("Microsoft YaHei UI", 13, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w")
        self.toggle_btn = ttk.Button(f, text="…", width=14, command=self.toggle, state="disabled")
        self.toggle_btn.grid(row=0, column=3, sticky="e")

        self.follow_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            f, variable=self.follow_var,
            text="开启时把 Codex 的默认模型切换为执行模型，关闭时恢复原来的默认模型",
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 12))

        self.rows = {}
        for r, (key, title) in enumerate([("executor", "执行模型（日常干活）"), ("expert", "专家模型（处理难点）")], start=2):
            ttk.Label(f, text=title).grid(row=r, column=0, sticky="w", pady=4)
            model = ttk.Combobox(f, width=24)
            model.grid(row=r, column=1, padx=6)
            effort = ttk.Combobox(f, width=12, state="readonly")
            effort.grid(row=r, column=2, padx=6)
            model.bind("<<ComboboxSelected>>", lambda _e, k=key: self.refresh_efforts(k))
            self.rows[key] = (model, effort)
        self.save_btn = ttk.Button(f, text="保存模型", command=self.save, state="disabled")
        self.save_btn.grid(row=2, column=3, rowspan=2, sticky="nse")

        self.note_var = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.note_var, foreground="#666", wraplength=560, justify="left").grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(12, 0))
        self.load()

    # --- background work ---------------------------------------------------------------
    def run(self, work, done, busy_text):
        self.toggle_btn.configure(state="disabled")
        self.save_btn.configure(state="disabled")
        self.note_var.set(busy_text)

        def target():
            try:
                result, error = work(), None
            except Exception as exc:  # noqa: BLE001
                result, error = None, exc
            self.root.after(0, lambda: self.finish(done, result, error))

        threading.Thread(target=target, daemon=True).start()

    def finish(self, done, result, error):
        if error is not None:
            self.note_var.set("")
            messagebox.showerror("Codex Relay", f"{type(error).__name__}: {error}")
            self.show(settings.status())
            return
        done(result)

    def load(self):
        def work():
            st = settings.status()
            try:
                models = settings.list_models()
            except Exception:  # noqa: BLE001  (offline / codex missing: free text still works)
                models = []
            return st, models

        def done(res):
            st, self.models = res
            names = [m["id"] for m in self.models]
            for model, _ in self.rows.values():
                model.configure(values=names)
            self.follow_var.set(st["follow_default"])
            roles = st["roles"]
            self.set_row("executor", roles["executor_model"], roles["executor_reasoning_effort"])
            self.set_row("expert", roles["expert_model"], roles["expert_reasoning_effort"])
            self.show(st)
            if not self.models:
                self.note_var.set(self.note_var.get() + "\n（没能读取模型列表，可以直接输入模型名。）")

        self.run(work, done, "正在读取设置和可用模型…")

    # --- UI helpers -----------------------------------------------------------------------
    def efforts_for(self, model_id: str) -> list[str]:
        for m in self.models:
            if m["id"] == model_id:
                return m["efforts"]
        return list(settings.EFFORTS)

    def set_row(self, key, model_id, effort):
        model, eff = self.rows[key]
        model.set(model_id)
        eff.configure(values=[effort_text(e) for e in self.efforts_for(model_id)])
        eff.set(effort_text(effort))

    def refresh_efforts(self, key):
        model, eff = self.rows[key]
        options = self.efforts_for(model.get().strip())
        current = effort_value(eff.get())
        eff.configure(values=[effort_text(e) for e in options])
        if current not in options:
            eff.set(effort_text("medium" if "medium" in options else options[0]))

    def show(self, st):
        if not st["installed"]:
            self.state_var.set("Relay：未安装")
            self.toggle_btn.configure(text="先运行 install.ps1", state="disabled")
        else:
            on = st["enabled"]
            self.state_var.set("Relay：已开启" if on else "Relay：已关闭")
            self.toggle_btn.configure(text="关闭 Relay" if on else "开启 Relay", state="normal")
        self.save_btn.configure(state="normal")
        d = st["codex_default"]
        lines = [
            f"Codex 当前默认模型：{d.get('model') or '未设置'} / {effort_text(d.get('effort') or '') or '未设置'}",
            "开关和模型的改动对之后新建的 Codex 对话生效；已经打开的对话保持原样。",
            "开启后，在 Codex 输入框输入 $relay 并从补全里选 Relay，再写任务。",
        ]
        if st["enabled"] and not st["follow_default"]:
            lines.append("执行模型就是对话右下角模型选择器里选的模型；这里的执行模型只在勾选上面的选项时会被自动设为默认。")
        self.note_var.set("\n".join(lines))
        self.current = st

    # --- actions --------------------------------------------------------------------------
    def toggle(self):
        on = not self.current["enabled"]
        follow = self.follow_var.get()
        self.run(lambda: settings.set_enabled(on, follow_default=follow), self.show,
                 "正在开启…" if on else "正在关闭…")

    def save(self):
        (em, ee), (xm, xe) = self.rows["executor"], self.rows["expert"]
        args = (em.get().strip(), effort_value(ee.get()), xm.get().strip(), effort_value(xe.get()))
        follow = self.follow_var.get()

        def work():
            st = settings.status()
            if st["follow_default"] != follow:
                settings.set_enabled(st["enabled"], follow_default=follow)
            return settings.set_roles(*args)

        self.run(work, lambda st: (self.show(st), messagebox.showinfo("Codex Relay", "已保存。")), "正在保存…")


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    Panel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
