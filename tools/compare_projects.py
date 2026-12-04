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


def diff_rows(comparison):
    """Trả về hai ô cho mỗi hàng hiển thị, kèm số dòng và màu riêng."""
    blank = (None, "", "blank")
    if comparison.status == UNREADABLE:
        yield (None, comparison.error, "message"), blank
        return
    if comparison.status == UNCHANGED:
        note = (None, "Không thay đổi.", "message")
        yield note, note
        return

    old, new = read_text(comparison.original), read_text(comparison.updated)
    if old is None or new is None:
        note = (None, "File nhị phân hoặc bảng mã chưa hỗ trợ.", "message")
        yield note if comparison.original else blank, note if comparison.updated else blank
        return
    if old == new:
        message = ("Nội dung chữ giống nhau. File khác ở kiểu xuống dòng hoặc bảng mã."
                   if comparison.status == CHANGED else "File trống.")
        note = (None, message, "message")
        yield note if comparison.original else blank, note if comparison.updated else blank
        return

    left = old.splitlines(keepends=True)
    right = new.splitlines(keepends=True)
    matcher = difflib.SequenceMatcher(None, left, right)

    def cell(lines, index, end, style):
        if index >= end:
            return blank
        text = lines[index]
        if not text.endswith("\n"):
            text += "  [Không xuống dòng ở cuối file]"
        return index + 1, text.removesuffix("\n"), style

    for group in matcher.get_grouped_opcodes(3):
        _, left_start, _, right_start, _ = group[0]
        _, _, left_end, _, right_end = group[-1]
        left_range = f"Dòng {left_start + 1}–{left_end}" if left_end > left_start else ""
        right_range = f"Dòng {right_start + 1}–{right_end}" if right_end > right_start else ""
        yield (None, left_range, "header"), (None, right_range, "header")
        for change, left_start, left_end, right_start, right_end in group:
            old_style = "context" if change == "equal" else "removed"
            new_style = "context" if change == "equal" else "added"
            for offset in range(max(left_end - left_start, right_end - right_start)):
                yield (cell(left, left_start + offset, left_end, old_style),
                       cell(right, right_start + offset, right_end, new_style))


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
        self.diff_title = tk.StringVar(value="Chọn file để xem thay đổi")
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
        file_panel.columnconfigure(0, weight=1)
        file_panel.rowconfigure(0, weight=1)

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

        ttk.Label(diff_panel, textvariable=self.diff_title, padding=(0, 8, 0, 4)).grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        diff_panel.rowconfigure(2, weight=1)
        self.diff_panes = []
        for column, title in enumerate(("Bản gốc", "Bản mới")):
            diff_panel.columnconfigure(column, weight=1, uniform="diff")
            ttk.Label(diff_panel, text=title, padding=(8, 4)).grid(row=1, column=column, sticky="ew")
            pane = tk.Text(
                diff_panel, width=50, height=12, wrap="none", font="TkFixedFont",
                state="disabled", padx=8, pady=6
            )
            pane.grid(row=2, column=column, sticky="nsew")
            pane.tag_configure("added", background="#e6ffec", foreground="#116329")
            pane.tag_configure("removed", background="#ffebe9", foreground="#82071e")
            pane.tag_configure("header", background="#ddf4ff", foreground="#0550ae")
            pane.tag_configure("blank", background="#f6f8fa")
            pane.tag_configure("message", foreground="#57606a")
            horizontal = ttk.Scrollbar(diff_panel, orient="horizontal", command=pane.xview)
            horizontal.grid(row=3, column=column, sticky="ew")
            pane.configure(xscrollcommand=horizontal.set)
            self.diff_panes.append(pane)

        self.diff_scroll = ttk.Scrollbar(diff_panel, command=self.diff_panes[0].yview)
        self.diff_scroll.grid(row=2, column=2, sticky="ns")
        left, right = self.diff_panes
        left.configure(yscrollcommand=lambda first, last: self.sync_scroll(right, first, last))
        right.configure(yscrollcommand=lambda first, last: self.sync_scroll(left, first, last))
        ttk.Label(root, textvariable=self.summary, padding=(12, 8)).pack(fill="x")

    def sync_scroll(self, other, first, last):
        self.diff_scroll.set(first, last)
        position = float(first)
        if abs(other.yview()[0] - position) > 0.000001:
            other.yview_moveto(position)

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
        file = self.comparisons[int(selected[0])] if selected else None
        self.diff_title.set(f"{file.path}  ·  {file.status}" if file else "Không có file trong danh sách")
        for pane in self.diff_panes:
            pane.configure(state="normal")
            pane.delete("1.0", "end")
        try:
            if file:
                for row in diff_rows(file):
                    for pane, (number, line, style) in zip(self.diff_panes, row):
                        gutter = f"{number:>6}  │  " if number is not None else " " * 11
                        pane.insert("end", gutter + line + "\n", style)
        except OSError as exc:
            self.diff_panes[0].insert("end", f"Không đọc được file: {exc}", "message")
        finally:
            for pane in self.diff_panes:
                pane.configure(state="disabled")
                pane.yview_moveto(0)
                pane.xview_moveto(0)


if __name__ == "__main__":
    root = tk.Tk()
    CompareApp(root)
    root.mainloop()
