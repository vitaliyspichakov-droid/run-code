#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_code.py — универсальный запускатор кода и разметки.

Примеры:
  python run_code.py script.py                 # запуск по расширению
  python run_code.py main.c -- 1 2 3           # компиляция и запуск, аргументы программе
  python run_code.py build.sh                  # bash / sh по shebang или расширению
  python run_code.py -l bash -c "echo hello"   # код строкой
  echo 'console.log(42)' | python run_code.py -l js   # код из stdin
  python run_code.py data.json                 # проверит и красиво выведет
  python run_code.py --list                    # какие языки доступны на этой машине

Для запуска произвольного языка добавьте запись в LANGS: расширения и команды.
Плейсхолдеры в командах:
  {file} путь к файлу, {dir} папка файла, {stem} имя без расширения,
  {out} путь для бинарника, {py} текущий python.
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT = 15  # секунд на один шаг выполнения


# ---------------------------------------------------------------- обработчики разметки и данных

def run_markdown(path: Path) -> int:
    if shutil.which("pandoc"):
        return subprocess.run(["pandoc", "-t", "plain", str(path)]).returncode
    print(path.read_text(encoding="utf-8", errors="replace"))
    return 0


def run_latex(path: Path) -> int:
    if not shutil.which("pdflatex"):
        print("Нужен pdflatex (TeX Live / MiKTeX).", file=sys.stderr)
        return 1
    r = subprocess.run(["pdflatex", "-interaction=nonstopmode",
                        "-output-directory", str(path.parent), str(path)],
                       cwd=path.parent)
    if r.returncode == 0:
        print(f"PDF: {path.parent / (path.stem + '.pdf')}")
    return r.returncode


def run_json(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"Ошибка JSON: {e}", file=sys.stderr)
        return 1
    print(json.dumps(data, indent=2, ensure_ascii=False))
    return 0


def run_yaml(path: Path) -> int:
    try:
        import yaml
    except ImportError:
        print("Нужен пакет: pip install pyyaml", file=sys.stderr)
        return 1
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        print(f"Ошибка YAML: {e}", file=sys.stderr)
        return 1
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    return 0


def run_toml(path: Path) -> int:
    try:
        import tomllib as toml  # Python 3.11+
    except ImportError:
        try:
            import tomli as toml
        except ImportError:
            print("Нужен Python 3.11+ или пакет tomli", file=sys.stderr)
            return 1
    try:
        data = toml.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"Ошибка TOML: {e}", file=sys.stderr)
        return 1
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    return 0


def run_xml(path: Path) -> int:
    from xml.dom import minidom
    try:
        dom = minidom.parse(str(path))
    except Exception as e:
        print(f"Ошибка XML: {e}", file=sys.stderr)
        return 1
    print(dom.toprettyxml(indent="  "))
    return 0


def run_csv(path: Path) -> int:
    with path.open(encoding="utf-8", newline="", errors="replace") as f:
        rows = list(csv.reader(f))
    if not rows:
        print("(пусто)")
        return 0
    widths = [max(len(str(r[i])) if i < len(r) else 0 for r in rows)
              for i in range(max(len(r) for r in rows))]
    for row in rows[:50]:
        print(" | ".join(str(c).ljust(widths[i]) for i, c in enumerate(row)))
    if len(rows) > 50:
        print(f"... ещё {len(rows) - 50} строк")
    return 0


def run_batch(path: Path) -> int:
    # .bat / .cmd нужны cmd.exe. На Windows — нативно, иначе через wine.
    if os.name == "nt":
        cmd = ["cmd", "/c", str(path)]
    elif shutil.which("wine"):
        cmd = ["wine", "cmd", "/c", str(path)]
    else:
        print("Batch-файлы работают только в Windows (или нужен wine).", file=sys.stderr)
        return 1
    return subprocess.run(cmd, cwd=path.parent).returncode


def run_scratch(path: Path) -> int:
    # Scratch (.sb3) — графический язык, блоки без текстового кода.
    # Запускать без браузера нельзя, поэтому показываем состав проекта.
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            project = json.loads(z.read("project.json"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as e:
        print(f"Не похоже на проект Scratch (.sb3): {e}", file=sys.stderr)
        return 1
    for t in project.get("targets", []):
        kind = "сцена" if t.get("isStage") else "спрайт"
        blocks = sum(1 for b in t.get("blocks", {}).values() if isinstance(b, dict))
        print(f"{kind}: {t.get('name')} — блоков: {blocks}")
    print("\nЗапуск блоков Scratch требует браузера: откройте файл в scratch.mit.edu.")
    return 0


# ---------------------------------------------------------------- реестр языков

LANGS = {
    # --- скриптовые
    "python":     dict(ext=[".py", ".pyw"], aliases=["py"], steps=[["{py}", "{file}"]]),
    "javascript": dict(ext=[".js", ".mjs", ".cjs"], aliases=["js", "node"], steps=[["node", "{file}"]]),
    "typescript": dict(ext=[".ts", ".mts"], aliases=["ts"], steps=[["npx", "-y", "tsx", "{file}"]]),
    "bash":       dict(ext=[".sh", ".bash"], aliases=[], steps=[["bash", "{file}"]]),
    "sh":         dict(ext=[], aliases=["shell"], steps=[["sh", "{file}"]]),
    "zsh":        dict(ext=[".zsh"], aliases=[], steps=[["zsh", "{file}"]]),
    "fish":       dict(ext=[".fish"], aliases=[], steps=[["fish", "{file}"]]),
    "powershell": dict(ext=[".ps1"], aliases=["ps1", "pwsh"], steps=[["pwsh", "-NoProfile", "-File", "{file}"]]),
    "batch":      dict(ext=[".bat", ".cmd"], aliases=["cmd", "bat"], func=run_batch),
    "ruby":       dict(ext=[".rb"], aliases=["rb"], steps=[["ruby", "{file}"]]),
    "perl":       dict(ext=[".pl"], aliases=[], steps=[["perl", "{file}"]]),
    "php":        dict(ext=[".php"], aliases=[], steps=[["php", "{file}"]]),
    "lua":        dict(ext=[".lua"], aliases=[], steps=[["lua", "{file}"]]),
    "r":          dict(ext=[".r"], aliases=["rlang"], steps=[["Rscript", "{file}"]]),
    "julia":      dict(ext=[".jl"], aliases=[], steps=[["julia", "{file}"]]),
    "awk":        dict(ext=[".awk"], aliases=[], steps=[["awk", "-f", "{file}"]]),
    "elixir":     dict(ext=[".exs", ".ex"], aliases=[], steps=[["elixir", "{file}"]]),
    "dart":       dict(ext=[".dart"], aliases=[], steps=[["dart", "run", "{file}"]]),
    "haskell":    dict(ext=[".hs"], aliases=["hs"], steps=[["runghc", "{file}"]]),
    "scala":      dict(ext=[".scala"], aliases=[], steps=[["scala", "{file}"]]),
    "swift":      dict(ext=[".swift"], aliases=[], steps=[["swift", "{file}"]]),
    "go":         dict(ext=[".go"], aliases=["golang"], steps=[["go", "run", "{file}"]]),
    "csharp":     dict(ext=[".cs"], aliases=["c#", "cs"],
                       steps=[["mcs", "{file}", "-out:{out}.exe"], ["mono", "{out}.exe"]]),
    "assembly":   dict(ext=[".asm", ".s"], aliases=["asm", "nasm"],
                       steps=[["nasm", "-felf64", "{file}", "-o", "{out}.o"],
                              ["ld", "{out}.o", "-o", "{out}"], ["{out}"]]),
    "fortran":    dict(ext=[".f90", ".f95", ".f", ".for"], aliases=["f90", "f95", "gfortran"],
                       steps=[["gfortran", "{file}", "-o", "{out}"], ["{out}"]]),
    "matlab":     dict(ext=[".m"], aliases=["octave-matlab"],
                       steps=[["matlab", "-batch", "run('{file}')"]]),
    "pascal":     dict(ext=[".pas", ".pp"], aliases=["fpc", "delphi"],
                       steps=[["fpc", "{file}", "-o{out}"], ["{out}"]]),
    "basic":      dict(ext=[".bas"], aliases=["freebasic", "fb"],
                       steps=[["fbc", "{file}", "-x", "{out}"], ["{out}"]]),
    "lisp":       dict(ext=[".lisp", ".lsp", ".cl"], aliases=["commonlisp", "sbcl"],
                       steps=[["sbcl", "--script", "{file}"]]),
    "prolog":     dict(ext=[".pro", ".prolog"], aliases=["swipl"],
                       steps=[["swipl", "-q", "{file}", "-g", "halt"]]),
    # 1С:Предприятие — закрытая среда; здесь открытый аналог OneScript
    "onescript":  dict(ext=[".os"], aliases=["1c", "1с", "1c-enterprise"],
                       steps=[["oscript", "{file}"]]),
    "scratch":    dict(ext=[".sb3"], aliases=["sb3"], func=run_scratch),
    # --- компилируемые (компиляция, затем запуск)
    "rust":       dict(ext=[".rs"], aliases=["rs"],
                       steps=[["rustc", "{file}", "-o", "{out}"], ["{out}"]]),
    "c":          dict(ext=[".c"], aliases=[],
                       steps=[["gcc", "{file}", "-o", "{out}"], ["{out}"]]),
    "cpp":        dict(ext=[".cpp", ".cc", ".cxx"], aliases=["c++", "cxx"],
                       steps=[["g++", "{file}", "-o", "{out}"], ["{out}"]]),
    "java":       dict(ext=[".java"], aliases=[],
                       steps=[["javac", "{file}"], ["java", "-cp", "{dir}", "{stem}"]]),
    "kotlin":     dict(ext=[".kt", ".kts"], aliases=["kt"],
                       steps=[["kotlinc", "{file}", "-include-runtime", "-d", "{out}.jar"],
                              ["java", "-jar", "{out}.jar"]]),
    # --- SQL
    "sql":        dict(ext=[".sql"], aliases=["sqlite"],
                       steps=[["sqlite3", ":memory:", ".read {file}"]]),
    # --- разметка и данные
    "markdown":   dict(ext=[".md", ".markdown"], aliases=["md"], func=run_markdown),
    "latex":      dict(ext=[".tex"], aliases=["tex"], func=run_latex),
    "json":       dict(ext=[".json"], aliases=[], func=run_json),
    "yaml":       dict(ext=[".yaml", ".yml"], aliases=["yml"], func=run_yaml),
    "toml":       dict(ext=[".toml"], aliases=[], func=run_toml),
    "xml":        dict(ext=[".xml", ".svg"], aliases=[], func=run_xml),
    "csv":        dict(ext=[".csv"], aliases=[], func=run_csv),
}

SHEBANG_HINTS = {
    "python": "python", "node": "javascript", "bash": "bash", "zsh": "zsh",
    "fish": "fish", "ruby": "ruby", "perl": "perl", "php": "php", "lua": "lua",
    "Rscript": "r", "julia": "julia", "pwsh": "powershell", "awk": "awk",
    "elixir": "elixir", "runghc": "haskell",
    "sh": "sh",
}


def resolve_lang(name: str):
    """Имя или алиас языка -> ключ LANGS."""
    name = name.lower().lstrip(".")
    if name in LANGS:
        return name
    for key, spec in LANGS.items():
        if name in spec.get("aliases", []):
            return key
    return None


def detect(path: Path):
    """Язык по расширению, а если его нет — по shebang."""
    ext = path.suffix.lower()
    if ext:
        for key, spec in LANGS.items():
            if ext in spec["ext"]:
                return key
    try:
        first = path.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
    except (IndexError, OSError):
        return None
    if first.startswith("#!"):
        for token, key in SHEBANG_HINTS.items():
            if token in first:
                return key
    return None


def missing_programs(lang: str):
    spec = LANGS[lang]
    if "func" in spec:
        return []
    progs = [step[0] for step in spec["steps"] if not step[0].startswith("{")]
    return [p for p in progs if p != "{py}" and not shutil.which(p)]


# ---------------------------------------------------------------- запуск

def run(lang: str, path: Path, extra_args, timeout: int) -> int:
    spec = LANGS[lang]
    if "func" in spec:
        return spec["func"](path)

    fmt = dict(py=sys.executable, file=str(path), dir=str(path.parent),
               stem=path.stem, out=str(path.parent / path.stem))
    steps = spec["steps"]
    for i, step in enumerate(steps):
        cmd = [s.format(**fmt) for s in step]
        if i == len(steps) - 1:
            cmd += extra_args  # аргументы программе — только на последнем шаге
        if not (os.path.exists(cmd[0]) or shutil.which(cmd[0])):
            print(f"Программа '{cmd[0]}' не установлена (нужна для {lang}).", file=sys.stderr)
            return 127
        try:
            r = subprocess.run(cmd, cwd=path.parent, timeout=timeout)
        except subprocess.TimeoutExpired:
            print(f"\n[остановлено: превышен лимит {timeout} с]", file=sys.stderr)
            return 124
        if r.returncode != 0:
            print(f"\n[код выхода {r.returncode}]", file=sys.stderr)
            return r.returncode
    return 0


def show_list():
    print(f"{'язык':<12} {'расширения':<22} статус")
    for key, spec in LANGS.items():
        exts = ", ".join(spec["ext"]) or "—"
        if "func" in spec:
            status = "встроенный обработчик"
        else:
            miss = missing_programs(key)
            status = "готово" if not miss else "нет: " + ", ".join(miss)
        print(f"{key:<12} {exts:<22} {status}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Запуск кода и разметки на любом языке")
    ap.add_argument("target", nargs="?", help="файл для запуска")
    ap.add_argument("-l", "--lang", help="язык, если его нельзя определить по файлу")
    ap.add_argument("-c", "--code", help="код строкой (нужен -l)")
    ap.add_argument("-t", "--timeout", type=int, default=TIMEOUT, help="лимит времени, с")
    ap.add_argument("--list", action="store_true", help="показать языки и что установлено")
    ap.add_argument("rest", nargs=argparse.REMAINDER, help="аргументы программе (после --)")
    a = ap.parse_args()

    if a.list:
        show_list()
        return 0

    extra = a.rest[1:] if a.rest and a.rest[0] == "--" else a.rest

    tmpdir = None
    try:
        if a.target:
            path = Path(a.target).expanduser().resolve()
            if not path.is_file():
                print(f"Файл не найден: {path}", file=sys.stderr)
                return 2
            lang = resolve_lang(a.lang) if a.lang else detect(path)
            if not lang:
                print("Не удалось определить язык. Укажите его через -l.", file=sys.stderr)
                return 2
        else:
            if a.code is not None:
                code = a.code
            elif not sys.stdin.isatty():
                code = sys.stdin.read()
            else:
                ap.print_help()
                return 2
            if not a.lang:
                print("Для кода из -c или stdin укажите язык через -l.", file=sys.stderr)
                return 2
            lang = resolve_lang(a.lang)
            if not lang:
                print(f"Неизвестный язык: {a.lang}. Список: --list", file=sys.stderr)
                return 2
            tmpdir = Path(tempfile.mkdtemp(prefix="runcode_"))
            exts = LANGS[lang]["ext"]
            path = tmpdir / ("snippet" + (exts[0] if exts else ""))
            path.write_text(code, encoding="utf-8")

        if lang not in LANGS:
            print(f"Неизвестный язык: {lang}", file=sys.stderr)
            return 2
        return run(lang, path, extra, a.timeout)
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
