"""So sánh hai thư mục dự án bằng giao diện Tkinter."""

import codecs
import difflib
import filecmp
import os
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


UNCHANGED = "Không thay đổi"
CHANGED = "Đã thay đổi"
ADDED = "Chỉ có ở bản mới"
REMOVED = "Chỉ có ở bản gốc"
UNREADABLE = "Không đọc được"
IGNORED_DIRS = {".git", "__pycache__"}


@dataclass
class FileComparison:
    path: str
    original: Path | None
    updated: Path | None
    status: str
    error: str = ""


def list_files(root):
    def fail(error):
        raise error

    files = {}
    for directory, subdirs, filenames in os.walk(root, onerror=fail):
        subdirs[:] = [
            name for name in subdirs
            if name not in IGNORED_DIRS and not Path(directory, name).is_symlink()
        ]
        for name in filenames:
            path = Path(directory, name)
            if path.is_file() and not path.is_symlink():
                files[path.relative_to(root).as_posix()] = path
    return files


def compare_folders(original, updated):
    original_files = list_files(original)
    updated_files = list_files(updated)
    filecmp.clear_cache()
    comparisons = []
    for name in sorted(original_files.keys() | updated_files.keys(), key=str.casefold):
        old, new = original_files.get(name), updated_files.get(name)
        error = ""
        if old is None:
            status = ADDED
        elif new is None:
            status = REMOVED
        else:
            try:
                status = UNCHANGED if filecmp.cmp(old, new, shallow=False) else CHANGED
            except OSError as exc:
                status, error = UNREADABLE, str(exc)
        comparisons.append(FileComparison(name, old, new, status, error))
    return comparisons


def read_text(path):
    if path is None:
        return ""
    data = path.read_bytes()
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encoding = "utf-32"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    elif b"\x00" in data:
        return None
    else:
        encoding = "utf-8-sig"
    try:
        return data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        return None


def diff_lines(comparison):
    if comparison.status == UNREADABLE:
        yield comparison.error, "message"
        return
    if comparison.status == UNCHANGED:
        yield f"{comparison.path}\nKhông thay đổi.\n", "message"
        return

    old, new = read_text(comparison.original), read_text(comparison.updated)
    if old is None or new is None:
        yield f"{comparison.path}\n{comparison.status}. Không có diff từng dòng cho file nhị phân hoặc bảng mã chưa hỗ trợ.\n", "message"
        return
    if old == new:
        message = ("Nội dung chữ giống nhau. File khác ở kiểu xuống dòng hoặc bảng mã."
                   if comparison.status == CHANGED else "File trống.")
        yield f"{comparison.path}\n{comparison.status}. {message}\n", "message"
        return

    diff = difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True),
        fromfile=f"a/{comparison.path}" if comparison.original else "/dev/null",
        tofile=f"b/{comparison.path}" if comparison.updated else "/dev/null",
        n=3,
    )
    for index, line in enumerate(diff):
        if index < 2 or line.startswith("@@"):
            style = "header"
        elif line.startswith("+"):
            style = "added"
        elif line.startswith("-"):
            style = "removed"
        else:
            style = "context"
        if line.endswith("\n"):
            yield line, style
        else:
            yield line + "\n", style
            yield "\\ Không có ký tự xuống dòng ở cuối file\n", "message"


class CompareApp:
    def __init__(self, root):
        self.root = root
        root.title("So sánh thư mục dự án")
        root.geometry("1200x780")
        root.minsize(820, 500)
        self.original = tk.StringVar()
        self.updated = tk.StringVar()
        self.only_differences = tk.BooleanVar(value=False)
        self.summary = tk.StringVar(value="Chọn thư mục bản gốc và bản mới để bắt đầu.")
        self.comparisons = []

        controls = ttk.Frame(root, padding=12)
        controls.pack(fill="x")
        controls.columnconfigure(1, weight=1)
        for row, (label, value) in enumerate(
            (("Thư mục bản gốc", self.original), ("Thư mục bản mới", self.updated))
        ):
            ttk.Label(controls, text=label).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Entry(controls, textvariable=value).grid(row=row, column=1, sticky="ew", padx=10)
            ttk.Button(controls, text="Chọn thư mục…", command=lambda var=value: self.browse(var)).grid(
                row=row, column=2
            )
        ttk.Button(controls, text="So sánh", command=self.compare).grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Checkbutton(
            controls, text="Chỉ hiện file có khác biệt", variable=self.only_differences, command=self.show_files
        ).grid(row=2, column=1, sticky="w", padx=10, pady=(8, 0))

        panes = ttk.Panedwindow(root, orient="vertical")
        panes.pack(fill="both", expand=True, padx=12)
        file_panel, diff_panel = ttk.Frame(panes), ttk.Frame(panes)
        panes.add(file_panel, weight=1)
        panes.add(diff_panel, weight=3)
        for panel in (file_panel, diff_panel):
            panel.columnconfigure(0, weight=1)
            panel.rowconfigure(0, weight=1)

        self.files = ttk.Treeview(file_panel, columns=("path", "status"), show="headings", selectmode="browse", height=9)
        self.files.heading("path", text="Đường dẫn tương đối")
        self.files.heading("status", text="Trạng thái")
        self.files.column("path", width=600)
        self.files.column("status", width=175, stretch=False)
        self.files.grid(row=0, column=0, sticky="nsew")
        self.files.bind("<<TreeviewSelect>>", self.show_diff)
        file_scroll = ttk.Scrollbar(file_panel, command=self.files.yview)
        file_scroll.grid(row=0, column=1, sticky="ns")
        self.files.configure(yscrollcommand=file_scroll.set)

        self.diff = tk.Text(diff_panel, wrap="none", font="TkFixedFont", state="disabled", padx=8, pady=6)
        self.diff.grid(row=0, column=0, sticky="nsew")
        self.diff.tag_configure("added", background="#e6ffec", foreground="#116329")
        self.diff.tag_configure("removed", background="#ffebe9", foreground="#82071e")
        self.diff.tag_configure("header", background="#ddf4ff", foreground="#0550ae")
        self.diff.tag_configure("message", foreground="#57606a")
        vertical = ttk.Scrollbar(diff_panel, command=self.diff.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(diff_panel, orient="horizontal", command=self.diff.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        self.diff.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        ttk.Label(root, textvariable=self.summary, padding=(12, 8)).pack(fill="x")

    def browse(self, variable):
        folder = filedialog.askdirectory(parent=self.root)
        if folder:
            variable.set(folder)

    def compare(self):
        values = (self.original.get().strip(), self.updated.get().strip())
        if any(not value or not Path(value).is_dir() for value in values):
            messagebox.showerror("Thiếu thư mục", "Hãy chọn hai thư mục hợp lệ.", parent=self.root)
            return
        try:
            self.comparisons = compare_folders(*map(Path, values))
        except OSError as exc:
            messagebox.showerror("Không thể so sánh", str(exc), parent=self.root)
            return
        self.show_files()

    def show_files(self):
        children = self.files.get_children()
        if children:
            self.files.delete(*children)
        counts = dict.fromkeys((UNCHANGED, CHANGED, ADDED, REMOVED, UNREADABLE), 0)
        for index, file in enumerate(self.comparisons):
            counts[file.status] += 1
            if not self.only_differences.get() or file.status != UNCHANGED:
                self.files.insert("", "end", iid=str(index), values=(file.path, file.status))
        self.summary.set("  ·  ".join(f"{status}: {count}" for status, count in counts.items()))
        rows = self.files.get_children()
        if rows:
            first_change = next((row for row in rows if self.comparisons[int(row)].status != UNCHANGED), rows[0])
            self.files.selection_set(first_change)
            self.files.see(first_change)
        self.show_diff()

    def show_diff(self, _event=None):
        selected = self.files.selection()
        self.diff.configure(state="normal")
        self.diff.delete("1.0", "end")
        try:
            if selected:
                file = self.comparisons[int(selected[0])]
                for line, style in diff_lines(file):
                    self.diff.insert("end", line, style)
            else:
                self.diff.insert("end", "Không có file trong danh sách.", "message")
        except OSError as exc:
            self.diff.insert("end", f"Không đọc được file: {exc}", "message")
        finally:
            self.diff.configure(state="disabled")
            self.diff.yview_moveto(0)
            self.diff.xview_moveto(0)


if __name__ == "__main__":
    root = tk.Tk()
    CompareApp(root)
    root.mainloop()
