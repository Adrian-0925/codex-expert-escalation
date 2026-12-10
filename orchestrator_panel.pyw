"""Codex Expert Escalation control panel: the on/off switch, the expert model, the working-style switches
(light mode, eager escalation, tool auto-approve) and the last task's usage. Run with pythonw (no console).

Codex Desktop reads the switch when it starts, so switching here takes effect after a restart
(when Orchestrator is installed as a plugin, Codex's own Settings > Plugins toggle is the direct way); the
"重启 Codex" button waits for Desktop to be quit and opens it again. The expert model applies to
orchestrator tasks started after it is saved. The executor model is picked in Codex's own model picker.
"""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))

from relay import settings  # noqa: E402

EFFORT_LABEL = {"low": "低", "medium": "中", "high": "高", "xhigh": "极高", "max": "最高", "ultra": "超高"}


def effort_text(e: str) -> str:
    return f"{EFFORT_LABEL[e]} ({e})" if e in EFFORT_LABEL else e


def effort_value(text: str) -> str:
    return text.rsplit("(", 1)[-1].rstrip(")") if "(" in text else text


class Panel:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.models: list[dict] = []
        self.results: queue.Queue = queue.Queue()
        self.root.after(100, self.poll)
        root.title("Codex Expert Escalation")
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
        self.toggle_btn = ttk.Button(f, text="…", width=18, command=self.toggle, state="disabled")
        self.toggle_btn.grid(row=0, column=3, sticky="e")

        ttk.Label(f, text="专家模型（处理难点）").grid(row=1, column=0, sticky="w", pady=(14, 4))
        self.model_box = ttk.Combobox(f, width=24)
        self.model_box.grid(row=1, column=1, padx=6, pady=(14, 4))
        self.effort_box = ttk.Combobox(f, width=12, state="readonly")
        self.effort_box.grid(row=1, column=2, padx=6, pady=(14, 4))
        self.model_box.bind("<<ComboboxSelected>>", lambda _e: self.refresh_efforts())
        self.save_btn = ttk.Button(f, text="保存", command=self.save, state="disabled")
        self.save_btn.grid(row=1, column=3, sticky="e", pady=(14, 4))

        opts = ttk.Frame(f)
        opts.grid(row=2, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.light_var = tk.BooleanVar(value=True)
        self.eager_var = tk.BooleanVar(value=True)
        self.approve_var = tk.BooleanVar(value=True)
        self.light_chk = ttk.Checkbutton(opts, text="小改动轻量模式（不开任务账本）", variable=self.light_var,
                                         command=self.set_light)
        self.eager_chk = ttk.Checkbutton(opts, text="积极找专家（难点先交专家）", variable=self.eager_var,
                                         command=self.set_eager)
        self.approve_chk = ttk.Checkbutton(opts, text="工具免确认", variable=self.approve_var,
                                           command=self.set_approve)
        for i, w in enumerate((self.light_chk, self.eager_chk, self.approve_chk)):
            w.grid(row=0, column=i, sticky="w", padx=(0, 14))

        last = ttk.Frame(f)
        last.grid(row=3, column=0, columnspan=4, sticky="we", pady=(12, 0))
        ttk.Label(last, text="最近一个任务", font=("Microsoft YaHei UI", 10, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Button(last, text="刷新", width=6, command=self.load_last).grid(row=0, column=1, sticky="w", padx=8)
        self.last_var = tk.StringVar(value="读取中…")
        ttk.Label(last, textvariable=self.last_var, wraplength=560, justify="left").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        self.note_var = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.note_var, foreground="#666", wraplength=560, justify="left").grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.restart_btn = ttk.Button(f, text="重启 Codex", command=self.restart, state="disabled")
        self.restart_btn.grid(row=4, column=3, sticky="se", pady=(12, 0))
        self.load()
        self.load_last()

    # --- background work ---------------------------------------------------------------
    def run(self, work, done, busy_text):
        for b in (self.toggle_btn, self.save_btn, self.restart_btn, self.light_chk, self.eager_chk, self.approve_chk):
            b.configure(state="disabled")
        self.note_var.set(busy_text)

        def target():
            try:
                result, error = work(), None
            except Exception as exc:  # noqa: BLE001
                result, error = None, exc
            # Tk must only be touched from the main thread: hand the result over a queue.
            self.results.put((done, result, error))

        threading.Thread(target=target, daemon=True).start()

    def poll(self):
        try:
            while True:
                self.finish(*self.results.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def finish(self, done, result, error):
        if error is not None:
            self.note_var.set("")
            messagebox.showerror("Codex Expert Escalation", f"{type(error).__name__}: {error}")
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
            self.model_box.configure(values=[m["id"] for m in self.models])
            roles = st["roles"]
            self.model_box.set(roles["expert_model"])
            self.effort_box.configure(values=[effort_text(e) for e in self.efforts_for(roles["expert_model"])])
            self.effort_box.set(effort_text(roles["expert_reasoning_effort"]))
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

    def refresh_efforts(self):
        options = self.efforts_for(self.model_box.get().strip())
        current = effort_value(self.effort_box.get())
        self.effort_box.configure(values=[effort_text(e) for e in options])
        if current not in options:
            self.effort_box.set(effort_text("high" if "high" in options else options[0]))

    def show(self, st):
        if not st["installed"]:
            self.state_var.set("Orchestrator：未安装")
            self.toggle_btn.configure(text="先运行 install.ps1", state="disabled")
        else:
            on = st["enabled"]
            self.state_var.set("Orchestrator：已开启" if on else "Orchestrator：已关闭")
            self.toggle_btn.configure(text="关闭 Orchestrator" if on else "开启 Orchestrator", state="normal")
        self.save_btn.configure(state="normal")
        self.restart_btn.configure(state="normal")
        for w in (self.light_chk, self.eager_chk, self.approve_chk):
            w.configure(state="normal")
        self.light_var.set(bool(st.get("light_small_tasks", True)))
        self.eager_var.set(st.get("escalation_mode", "eager") == "eager")
        self.approve_var.set(bool(st.get("auto_approve")))
        lines = []
        if st.get("mode") in ("plugin", "both"):
            lines.append("Orchestrator 以 Codex 插件形式安装：推荐直接在 Codex「设置 → Plugins」里开关，即时生效。")
        if st.get("mode") == "both":
            lines.append("注意：同时还有旧的直接注册，会重复加载。请重新运行 install.ps1 清理。")
        if st.get("legacy"):
            lines.append("注意：还留着改名前的旧版 relay 注册，请重新运行 install.ps1 清理。")
        lines += [
            "这里的开关要在 Codex Desktop 重启后才生效（点右边「重启 Codex」）。",
            "专家模型保存后，对之后新开始的 orchestrator 任务生效，不用重启。",
            "积极找专家：对之后新开始的任务生效。轻量模式、工具免确认：重启 Codex 后生效。",
            "执行模型就是 Codex 对话右下角选的模型，在 Codex 里直接换。",
            "使用：插件开着时，在 Codex 的 Work 里直接写改代码的任务就会自动用 orchestrator 模式；也可以输入 $orchestrator 手动指定。",
            "设置文件：" + st.get("config_path", ""),
        ]
        self.note_var.set("\n".join(lines))
        self.current = st

    # --- actions --------------------------------------------------------------------------
    def toggle(self):
        on = not self.current["enabled"]

        def done(st):
            self.show(st)
            if messagebox.askyesno(
                    "Codex Expert Escalation",
                    ("已开启" if on else "已关闭") + "，重启 Codex 后生效。现在重启吗？\n\n"
                    "选「是」后，请在 Codex 里点「文件 → 退出」（File → Quit）；它退出后这里会自动重新打开。\n"
                    "正在运行的对话会被中断，对话记录不会丢失。"):
                self.restart(confirmed=True)

        self.run(lambda: settings.set_enabled(on), done, "正在开启…" if on else "正在关闭…")

    def restart(self, confirmed: bool = False):
        if not confirmed and not messagebox.askokcancel(
                "Codex Expert Escalation",
                "点「确定」后，请在 Codex 里点「文件 → 退出」（英文界面是 File → Quit；只关窗口不算退出）。\n"
                "Codex 退出后，这里会自动重新打开它，设置随之生效（最多等 3 分钟）。\n\n"
                "正在运行的对话会被中断，对话记录不会丢失。"):
            return

        def done(res):
            self.show(settings.status())
            if res == "STILL_RUNNING":
                messagebox.showwarning("Codex Expert Escalation", "3 分钟内没有等到 Codex 退出，已停止等待。退出 Codex 后可以再点一次「重启 Codex」。")
            elif res == "NOT_INSTALLED":
                messagebox.showwarning("Codex Expert Escalation", "没有找到 Codex Desktop。")

        self.run(settings.restart_codex, done, "等待 Codex 退出（文件 → 退出）…退出后会自动重新打开。")

    def set_light(self):
        on = self.light_var.get()
        self.run(lambda: settings.set_options(light_small_tasks=on), self.show, "正在保存轻量模式…")

    def set_eager(self):
        mode = "eager" if self.eager_var.get() else "balanced"
        self.run(lambda: settings.set_options(escalation_mode=mode), self.show, "正在保存升级方式…")

    def set_approve(self):
        on = self.approve_var.get()
        self.run(lambda: (settings.set_auto_approve(on), settings.status())[1], self.show, "正在保存工具免确认…")

    def load_last(self):
        def done(s):
            if not s:
                self.last_var.set("还没有结束过的 orchestrator 任务。")
                return
            lines = [f"{s['finished_at']}  {s['outcome']}  {s['workspace']}", f"目标：{s['goal']}"]
            lines += [f"· {l}" for l in s["usage_lines"]] or ["· （没有用量数据）"]
            lines.append("报告：" + s["report_path"])
            self.last_var.set("\n".join(lines))

        def target():
            try:
                res = settings.last_task_summary()
            except Exception as exc:  # noqa: BLE001
                res = {"finished_at": "", "outcome": "", "workspace": "", "goal": f"读取失败：{exc}",
                       "usage_lines": [], "report_path": ""}
            self.results.put((done, res, None))

        threading.Thread(target=target, daemon=True).start()

    def save(self):
        model, effort = self.model_box.get().strip(), effort_value(self.effort_box.get())
        self.run(lambda: settings.set_expert(model, effort),
                 lambda st: (self.show(st), messagebox.showinfo("Codex Expert Escalation", f"专家模型已保存：{model} / {effort_text(effort)}")),
                 "正在保存…")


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
