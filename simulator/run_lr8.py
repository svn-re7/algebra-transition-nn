"""Обучение двух персептронов в установленном Нейросимуляторе LR8."""

import argparse
import csv
from contextlib import contextmanager
import ctypes
import hashlib
import json
import math
import msvcrt
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from . import lr8_win32 as win


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = Path(__file__).with_name("excel_bridge.ps1")
VARIANTS = ("mlp_raw", "mlp_structured")
GET_CONTROL_ID = win.bind("GetDlgCtrlID", ctypes.c_int, win.wintypes.HWND)
WINDOW_DPI = win.bind("GetDpiForWindow", win.wintypes.UINT, win.wintypes.HWND)


def json_file(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def log(message):
    print(message, flush=True)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def powershell(*args):
    executable = shutil.which("pwsh")
    if not executable:
        raise RuntimeError("Установите PowerShell 7 для обмена данными с Excel")
    subprocess.run(
        [executable, "-NoProfile", "-File", str(BRIDGE), *map(str, args)],
        check=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )


def by_control(parent, class_=None, name=None, *, direct=False, visible=True):
    return [
        h for h in win.descendants(parent, direct)
        if (class_ is None or win.class_name(h) == class_)
        and (name is None or win.caption(h) == name)
        and (not visible or win.is_window_visible(h))
    ]


def first_control(parent, class_=None, name=None, *, direct=False, visible=True):
    handles = by_control(parent, class_, name, direct=direct, visible=visible)
    if not handles:
        raise RuntimeError(f"Элемент управления не найден: {class_}, {name}")
    return handles[0]


def excel_windows():
    found = []

    @win.ENUM_PROC
    def collect(handle, _):
        if win.class_name(handle) == "XLMAIN" and win.is_window_visible(handle):
            found.append(handle)
        return True

    win.enum_windows(collect, 0)
    return set(found)


@contextmanager
def excel_export_lock(path):
    with path.open("a+b") as file:
        def lock():
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return False
            return True

        win.wait_for(lock, "доступ к окну выгрузки Excel", 1800)
        try:
            yield
        finally:
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def replace_edit(handle, value):
    win.click(handle, 6, 8)
    time.sleep(0.10)
    win.message(handle, 0x00B1, 0, -1)
    buffer = ctypes.create_unicode_buffer(str(value))
    win.message(handle, 0x00C2, 1, ctypes.addressof(buffer))
    if win.text(handle) != str(value):
        raise RuntimeError(f"Не удалось задать значение поля {value}")


def select_option(handle, label):
    for index in range(win.message(handle, 0x0146)):
        text = ctypes.create_unicode_buffer(256)
        win.message(handle, 0x0148, index, ctypes.addressof(text))
        if text.value == label:
            win.message(handle, 0x014E, index)
            code = (1 << 16) | (GET_CONTROL_ID(handle) & 0xFFFF)
            win.post_message(win.get_parent(handle), 0x0111, code, handle)
            return
    raise RuntimeError(f"В списке LR8 нет параметра {label}")


class Lr8:
    def __init__(self, source, work):
        self.busy = False
        work.mkdir(parents=True, exist_ok=True)
        executable = work / "LR8.exe"
        shutil.copy2(source, executable)
        settings = source.with_name("SETT.xml")
        if settings.is_file():
            shutil.copy2(settings, work / settings.name)
        self.process = subprocess.Popen([str(executable)], cwd=work)
        self.main = win.wait_for(
            lambda: self.visible_window("TfrmMain"), "главное окно LR8", 30,
        )
        self.scale = WINDOW_DPI(self.main) / 96 or 1
        self.tabs = win.get_parent(first_control(self.main, name="Проектирование сети"))

    def visible_window(self, kind, name=None):
        return next((
            h for h in win.windows(self.process.pid)
            if win.class_name(h) == kind and win.is_window_visible(h)
            and (name is None or win.caption(h) == name)
        ), None)

    def tab(self, name):
        positions = {"Проектирование сети": 63, "Обучение": 154, "Проверка": 212}
        win.click(self.tabs, round(positions[name] * self.scale), round(14 * self.scale))
        return win.wait_for(
            lambda: next(iter(by_control(self.tabs, "TTabSheet", name, direct=True)), None),
            name,
        )

    def configure(self, width, hidden, epochs, rate):
        self.busy = True
        design = self.tab("Проектирование сети")
        inputs = first_control(design, "TGroupBox", "Входной слой")
        replace_edit(first_control(inputs, "TSpinEdit"), width)
        internal = first_control(design, "TGroupBox", "Скрытые слои")
        hidden_spin = min(by_control(internal, "TSpinEdit"), key=lambda h: win.rect(h)[0])
        replace_edit(hidden_spin, hidden)
        output = first_control(design, "TGroupBox", "Выходной слой")
        activation = next(
            handle for handle in by_control(output, "TComboBox")
            if win.message(handle, 0x0146) > 0
        )
        select_option(activation, "Сигмоида")
        dialog = win.wait_for(
            lambda: self.visible_window("TfrmSett", "Сигмоидальная активационная функция"),
            "настройка сигмоиды",
        )
        buttons = sorted(by_control(dialog, "TPngBitBtn"), key=lambda h: win.rect(h)[0])
        win.click(buttons[0])
        win.wait_for(lambda: not win.is_window_visible(dialog), "применение сигмоиды")
        activation = next(
            handle for handle in by_control(output, "TComboBox")
            if win.message(handle, 0x0146) > 0
        )
        if win.text(activation) != "Сигмоида":
            raise RuntimeError("Не удалось задать сигмоиду выходного слоя")

        page = self.tab("Обучение")
        parameters = first_control(page, "TGroupBox", "Параметры алгоритма")
        replace_edit(first_control(parameters, "TSpinEdit"), epochs)
        rate_input = min(by_control(parameters, "TFloatEdit"), key=lambda h: win.rect(h)[1])
        replace_edit(rate_input, str(rate).replace(".", ","))
        scaling = first_control(page, "TGroupBox", "Масштабирование данных")
        scaling_combo = first_control(scaling, "TComboBox")
        select_option(scaling_combo, "Нет")
        win.wait_for(lambda: win.text(scaling_combo) == "Нет", "отключение масштабирования")
        init_group = first_control(page, "TGroupBox", "Инициализация весов")
        initialization = win.text(first_control(init_group, "TComboBox"))
        self.busy = False
        return page, initialization

    def toolbar_controls(self, page, position):
        _, top, _, _ = win.rect(page)
        panel = next(
            handle for handle in by_control(page, "TPanel", direct=True)
            if win.rect(handle)[1] == top and win.rect(handle)[3] - top < 75 * self.scale
        )
        left, _, _, _ = win.rect(panel)
        return [
            handle for handle in by_control(panel, "TPngBitBtn", direct=True)
            if abs(win.rect(handle)[0] - left - round(position * self.scale)) <= 2
        ]

    def toolbar(self, page, position):
        choices = self.toolbar_controls(page, position)
        if len(choices) != 1:
            raise RuntimeError(f"Не удалось определить кнопку панели LR8 {position}")
        return choices[0]

    def file_dialog(self, title, button_id, path):
        dialog = win.wait_for(lambda: self.visible_window("#32770", title), title, 30)
        edit = first_control(dialog, "Edit")
        button = next(
            handle for handle in by_control(dialog, "Button")
            if GET_CONTROL_ID(handle) == button_id
        )
        win.set_text(edit, path)
        win.post_message(button, 0x00F5, 0, 0)
        win.wait_for(lambda: not win.is_window_visible(dialog), f"ввод пути {path.name}", 35)

    def import_book(self, page, path, ready):
        self.busy = True
        start = time.monotonic()
        existing = win.process_ids("EXCEL.EXE")
        win.click(self.toolbar(page, 195))
        self.file_dialog("Открыть", 1, path)
        # после закрытия диалога локальный импорт Excel ещё выполняется
        saw_excel = False
        opened_at = time.monotonic()

        def loaded():
            nonlocal saw_excel
            if self.process.poll() is not None:
                raise RuntimeError(f"LR8 завершился при импорте {path.name}")
            excel = win.process_ids("EXCEL.EXE") - existing
            saw_excel |= bool(excel)
            if excel or (not saw_excel and time.monotonic() - opened_at < 4):
                return False
            if not ready():
                return False
            try:
                win.message(self.main, 0, timeout_ms=1000)
            except TimeoutError:
                return False
            return True
        win.wait_for(loaded, f"импорт {path.name}", 1800)
        self.busy = False
        elapsed = time.monotonic() - start
        log(f"Импорт {path.name}: {elapsed:.1f} с")
        return elapsed

    def train(self, page, workbook, chart_file):
        imported = self.import_book(page, workbook, lambda: self.training_data_ready(page))
        self.save(chart_file.with_name("train_imported.nnp"))
        return imported, self.train_loaded(page, chart_file)

    def training_data_ready(self, page):
        return any(win.is_window_enabled(h) for h in self.toolbar_controls(page, 250))

    def train_loaded(self, page, chart_file):
        train_button = first_control(page, "TPngBitBtn", "Обучить сеть")
        start = time.monotonic()
        self.busy = True
        win.click(train_button)
        return self.finish_training(chart_file, start)

    def finish_training(self, chart_file, start):
        def chart_window():
            if self.process.poll() is not None:
                raise RuntimeError("LR8 завершился при обучении")
            return self.visible_window("TfrmGraph")

        chart = win.wait_for(chart_window, "график обучения", 7200)

        def chart_ready():
            if self.process.poll() is not None:
                raise RuntimeError("LR8 завершился при показе графика")
            try:
                win.message(chart, 0, timeout_ms=1000)
            except TimeoutError:
                return False
            buttons = by_control(chart, "TPngBitBtn", "Учимся")
            return bool(buttons and win.is_window_enabled(buttons[0]))

        win.wait_for(chart_ready, "окончание обучения", 7200)
        elapsed = time.monotonic() - start
        bmp = chart_file.with_suffix(".bmp")
        win.click(first_control(chart, "TPngBitBtn", "Сохранить как рисунок"))
        self.file_dialog("Сохранение", 1, bmp)
        win.wait_for(bmp.is_file, "нативный график обучения", 30)
        from PIL import Image

        with Image.open(bmp) as image:
            image.save(chart_file)
        win.click(first_control(chart, "TPngBitBtn", "Закрыть"))
        win.wait_for(lambda: not win.is_window_visible(chart), "закрытие графика")
        self.busy = False
        log(f"Нативное обучение завершено: {elapsed:.1f} с")
        return elapsed

    def predict(self, workbook, export_csv, rows, columns):
        page = self.tab("Проверка")
        compute = self.toolbar(page, 295)
        self.import_book(page, workbook, lambda: win.is_window_enabled(compute))
        self.busy = True
        win.click(compute)
        win.wait_for(
            lambda: win.is_window_enabled(self.toolbar(page, 150)),
            "готовность выгрузки оценок", 160,
        )
        with excel_export_lock(export_csv.parent.parent / "excel-export.lock"):
            existing = excel_windows()
            win.click(self.toolbar(page, 150))

            def export_window():
                windows = excel_windows() - existing
                return next(iter(windows), None) if len(windows) == 1 else None

            handle = win.wait_for(export_window, "новое окно Excel с выгрузкой LR8", 1800)
        powershell("-ExcelWindow", handle, "-ExportCsv", export_csv,
                   "-ExpectedRows", rows + 1, "-ExpectedColumns", columns)
        self.busy = False

    def save(self, path):
        self.busy = True
        left_tab = min(
            by_control(self.main, "TPageControl", direct=True),
            key=lambda h: win.rect(h)[0],
        )
        buttons = sorted(by_control(left_tab, "TPngBitBtn"), key=lambda h: win.rect(h)[1])
        win.click(buttons[0])
        self.file_dialog("Сохранение", 1, path)

        def saved():
            if self.process.poll() is not None:
                raise RuntimeError(f"LR8 завершился при сохранении {path.name}")
            if not path.is_file():
                return False
            try:
                win.message(self.main, 0, timeout_ms=1000)
            except TimeoutError:
                return False
            return path.stat().st_size > 0

        win.wait_for(saved, f"проект {path.name}", 60)
        self.busy = False

    def close(self):
        if self.process.poll() is None and not getattr(self, "busy", False):
            win.post_message(self.main, 0x0010, 0, 0)


def numeric_export(input_file, export_file, ids_file):
    ids = ids_file.read_text(encoding="utf-8-sig").splitlines()
    with input_file.open(encoding="utf-8-sig", newline="") as input_stream:
        source = csv.DictReader(input_stream)
        fields = source.fieldnames
        expected = list(source)
    with export_file.open(encoding="utf-8-sig", newline="") as output_stream:
        exported = csv.DictReader(output_stream)
        if not fields or exported.fieldnames != fields + ["y1"]:
            raise RuntimeError(f"Не совпали заголовки таблицы {export_file}")
        observed = list(exported)
    if len(expected) != len(observed) or len(observed) != len(ids) or len(ids) != len(set(ids)):
        raise RuntimeError(f"Не совпало число строк в выгрузке {export_file}")
    scores = []
    for example_id, input_row, result in zip(ids, expected, observed):
        for key in input_row:
            if not math.isclose(
                float(input_row[key]), float(result[key]), rel_tol=0, abs_tol=0.00006,
            ):
                raise RuntimeError(f"Нарушен порядок строк: {example_id}, столбец {key}")
        score = float(result["y1"])
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise RuntimeError(f"Некорректная оценка LR8 для {example_id}: {score}")
        scores.append((example_id, score))
    return scores


def evaluation_workbook(data, work):
    workbook = work / "evaluation.xlsx"
    csv_path = workbook.with_suffix(".csv")
    ids_path = work / "example_ids_evaluation.txt"
    ids = {}
    reference_header = None
    with csv_path.open("w", newline="", encoding="utf-8") as output_stream:
        for split in ("val", "test"):
            ids[split] = (data / f"example_ids_{split}.txt").read_text(encoding="utf-8-sig").splitlines()
            with (data / f"{split}.csv").open(newline="", encoding="utf-8-sig") as input_stream:
                header = input_stream.readline()
                if reference_header is None:
                    reference_header = header
                    output_stream.write(header)
                if header != reference_header:
                    raise RuntimeError(f"Неверные заголовки таблицы {split}")
                shutil.copyfileobj(input_stream, output_stream)
    ids_path.write_text("\n".join(ids["val"] + ids["test"]) + "\n", encoding="utf-8")
    powershell("-Csv", csv_path, "-Workbook", workbook)
    return workbook, ids_path, ids


def run_variant(variant, executable, args, dataset_hash):
    data = args.root / "data" / "lr8" / variant
    output = args.root / "results" / "lr8" / variant
    work_root = args.root / "simulator" / ".work"
    output.mkdir(parents=True, exist_ok=True)
    work_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"{variant}-", dir=work_root))
    train_book = work / "train.xlsx"
    powershell("-Csv", data / "train.csv", "-Workbook", train_book)
    with (data / "train.csv").open(newline="", encoding="utf-8-sig") as file:
        width = len(next(csv.reader(file))) - 1
    model = Lr8(executable, work)
    try:
        train, initialization = model.configure(width, args.hidden, args.epochs, args.rate)
        imported, elapsed = model.train(train, train_book, work / "training_curve.png")
        export_results(model, variant, executable, args, dataset_hash, width, initialization, imported, elapsed, work)
    finally:
        model.close()


def export_results(model, variant, executable, args, dataset_hash, width, initialization, imported, elapsed, work):
    data = args.root / "data" / "lr8" / variant
    output = args.root / "results" / "lr8" / variant
    model.save(work / "trained.nnp")
    config = {
        "dataset_sha256": dataset_hash,
        "program": "LR8.exe",
        "program_sha256": sha256(executable),
        "width": width,
        "hidden": args.hidden,
        "outputs": 1,
        "activation_hidden": "sigmoid",
        "activation_output": "sigmoid",
        "optimizer": "backpropagation",
        "initialization": initialization,
        "initialization_distribution": {"name": "normal", "mean": 0, "std": 1},
        "initialization_seed_exposed": False,
        "epochs": args.epochs,
        "learning_rate": args.rate,
        "data_scaling": "none",
        "shuffle": False,
        "export_score_decimals": 4,
        "train_import_seconds": imported,
        "training_seconds": elapsed,
    }
    if not (output / "predictions.csv").is_file():
        shutil.copy2(work / "trained.nnp", output / "trained.nnp")
        shutil.copy2(work / "training_curve.png", output / "training_curve.png")
    freeze_ids = data / "example_ids_freeze.txt"
    freeze_rows = len(freeze_ids.read_text(encoding="utf-8-sig").splitlines())
    freeze_export = work / "freeze_excel.csv"
    freeze_book = work / "freeze.xlsx"
    powershell("-Csv", data / "freeze.csv", "-Workbook", freeze_book)
    model.predict(freeze_book, freeze_export, freeze_rows, width + 2)
    scores = numeric_export(data / "freeze.csv", freeze_export, freeze_ids)
    with (work / "freeze_scores.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["example_id", "score"])
        writer.writerows(scores)
    log(f"{variant} freeze: сверены ID, входы, метки и {len(scores)} оценок LR8")

    workbook, ids_path, ids = evaluation_workbook(data, work)
    eval_export = work / "evaluation_excel.csv"
    model.predict(workbook, eval_export, len(ids["val"]) + len(ids["test"]), width + 2)
    scores = numeric_export(workbook.with_suffix(".csv"), eval_export, ids_path)
    val_count = len(ids["val"])
    log(f"{variant}: сверены ID, входы, метки и все оценки LR8 (val {val_count}, test {len(ids['test'])})")
    with (work / "predictions.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["example_id", "split", "score"])
        writer.writerows((example_id, "val", score) for example_id, score in scores[:val_count])
        writer.writerows((example_id, "test", score) for example_id, score in scores[val_count:])
    config["predictions_sha256"] = sha256(work / "predictions.csv")
    config["freeze_scores_sha256"] = sha256(work / "freeze_scores.csv")
    config["project_sha256"] = sha256(work / "trained.nnp")
    json_file(work / "config.json", config)
    for name in ("trained.nnp", "training_curve.png", "predictions.csv", "freeze_scores.csv", "config.json"):
        temporary = output / f".{work.name}-{name}"
        shutil.copy2(work / name, temporary)
        temporary.replace(output / name)


def main():
    if os.name != "nt":
        raise RuntimeError("Нейросимулятор LR8 требует Windows")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--variant", choices=VARIANTS, action="append")
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--hidden", type=int, default=16)
    parser.add_argument("--rate", type=float, default=0.08)
    args = parser.parse_args()
    args.root = args.root.resolve()
    if args.epochs < 1 or args.hidden < 1 or args.rate <= 0:
        parser.error("эпохи, число скрытых нейронов и скорость должны быть положительными")
    executable = next(iter(args.root.glob("*/LR8.exe")), None)
    if executable is None:
        raise FileNotFoundError("Не найден установленный LR8.exe")
    dataset_hash = sha256(args.root / "data" / "dataset.csv")
    for variant in args.variant or VARIANTS:
        log(f"Нативный запуск {variant}")
        run_variant(variant, executable, args, dataset_hash)


if __name__ == "__main__":
    main()
