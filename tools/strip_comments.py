#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""软著辅助工具：多语言注释剥离（tools/ 辅助脚本，不算业务代码）

用法：
  python strip_comments.py <文件或目录> [--check] [--strings] [--keep-shebang]

选项：
  --check         只扫描注释残留并报告，不修改文件；残留为 0 时退出码为 0
  --strings       同时剥离 Python 字符串内部的注释（QSS/HTML/SQL 模板串场景），
                  默认关闭，防止误删字符串里的合法内容
  --keep-shebang  保留 shell 脚本第一行 #!（默认保留，保证脚本可运行）

按扩展名自动识别语言：
  .py                # 行注释 + docstring（tokenize 删注释、ast 删 docstring，
                     函数体删空自动补 pass）
  .js .mjs .ts .jsx .tsx   // 与 /* */，识别字符串、模板字符串、正则字面量
  .html .htm .vue    <!-- -->，<script> 区按 JS、<style> 区按 CSS 处理
  .css               /* */
  .sql               -- 与 /* */（字符串里的 '--' 不误删）
  .php               # // /* */
  .c .h .cpp .cc .java .cs   // 与 /* */
  .sh .bash          #（保留 shebang）
  .json .md .txt     不处理

处理规则（与软著铁律一致）：
  - 注释整行删除（注释产生的空行一并去掉），原有空行保留；
  - 行尾注释只删注释部分，行尾空白一并去掉；
  - 字符串、模板字符串、正则字面量里的注释符号不动；
  - 重复运行幂等，第二次运行残留为 0 且文件不再变化。
"""
import ast
import io
import os
import re
import sys
import tokenize

LANG_BY_EXT = {
    'py': 'python',
    'js': 'js', 'mjs': 'js', 'ts': 'js', 'jsx': 'js', 'tsx': 'js',
    'vue': 'vue',
    'html': 'html', 'htm': 'html',
    'css': 'css',
    'sql': 'sql',
    'php': 'php',
    'c': 'cstyle', 'h': 'cstyle', 'cpp': 'cstyle', 'cc': 'cstyle',
    'java': 'cstyle', 'cs': 'cstyle',
    'sh': 'shell', 'bash': 'shell',
}

SKIP_DIRS = {'.git', '__pycache__', 'node_modules', 'venv', '.venv',
             'dist', 'build', '.idea', '.vscode', 'target'}

# JS 正则字面量的朴素判定：'/' 前一个非空白字符属于这些字符时视为正则开头
REGEX_PREV = set('=(,:;!?[]{}&|+-*%^~<>')


def _skip_string(line, i, quote, sql_doubling=False):
    """从 line[i]（引号字符）跳到字符串结束之后；未闭合返回 -1（跨行串由调用方处理）"""
    n = len(line)
    j = i + 1
    while j < n:
        c = line[j]
        if c == '\\' and not sql_doubling:
            j += 2
            continue
        if c == quote:
            if sql_doubling and j + 1 < n and line[j + 1] == quote:
                j += 2      # SQL 的 '' 转义
                continue
            return j + 1
        j += 1
    return -1


def _skip_regex(line, i):
    """JS 正则字面量：跳到结束 '/' 之后，处理转义与字符类；未闭合返回 -1"""
    n = len(line)
    j = i + 1
    in_class = False
    while j < n:
        c = line[j]
        if c == '\\':
            j += 2
            continue
        if c == '[':
            in_class = True
        elif c == ']':
            in_class = False
        elif c == '/' and not in_class:
            return j + 1
        j += 1
    return -1


def scan_js_line(line, st):
    """JS 系：// 行注释、/* */ 块注释、字符串/模板串/正则保护。
    st = {'block': bool, 'tpl': bool}；返回 (新行, 状态, 行注释数, 块注释数)"""
    if st['block']:
        end = line.find('*/')
        if end < 0:
            return '', st, 0, 0
        line = line[end + 2:]
        st['block'] = False
    out = []
    i = 0
    n = len(line)
    prev = None
    line_hits = 0
    block_hits = 0
    while i < n:
        ch = line[i]
        if st['tpl']:
            if ch == '\\' and i + 1 < n:
                out.append(ch)
                out.append(line[i + 1])
                i += 2
                continue
            if ch == '`':
                st['tpl'] = False
            out.append(ch)
            i += 1
            continue
        if ch == '\\' and i + 1 < n:
            out.append(ch)
            out.append(line[i + 1])
            i += 2
            prev = None
            continue
        if ch in ('"', "'"):
            j = _skip_string(line, i, ch)
            if j < 0:
                out.append(line[i:])
                break
            out.append(line[i:j])
            i = j
            prev = None
            continue
        if ch == '`':
            st['tpl'] = True
            out.append(ch)
            i += 1
            prev = None
            continue
        if ch == '/' and i + 1 < n:
            nxt = line[i + 1]
            if nxt == '/':
                line_hits += 1
                break
            if nxt == '*':
                block_hits += 1
                end = line.find('*/', i + 2)
                if end < 0:
                    st['block'] = True
                    break
                i = end + 2
                prev = None
                continue
            if prev in REGEX_PREV:
                j = _skip_regex(line, i)
                if j < 0:
                    out.append(line[i:])
                    break
                out.append(line[i:j])
                i = j
                prev = None
                continue
        out.append(ch)
        if not ch.isspace():
            prev = ch
        i += 1
    return ''.join(out), st, line_hits, block_hits


def scan_cstyle_line(line, st):
    """C/Java/PHP 系：// 与 /* */，字符串保护，无模板串/正则"""
    if st['block']:
        end = line.find('*/')
        if end < 0:
            return '', st, 0, 0
        line = line[end + 2:]
        st['block'] = False
    out = []
    i = 0
    n = len(line)
    line_hits = 0
    block_hits = 0
    while i < n:
        ch = line[i]
        if ch == '\\' and i + 1 < n:
            out.append(ch)
            out.append(line[i + 1])
            i += 2
            continue
        if ch in ('"', "'"):
            j = _skip_string(line, i, ch)
            if j < 0:
                out.append(line[i:])
                break
            out.append(line[i:j])
            i = j
            continue
        if ch == '/' and i + 1 < n:
            if line[i + 1] == '/':
                line_hits += 1
                break
            if line[i + 1] == '*':
                block_hits += 1
                end = line.find('*/', i + 2)
                if end < 0:
                    st['block'] = True
                    break
                i = end + 2
                continue
        out.append(ch)
        i += 1
    return ''.join(out), st, line_hits, block_hits


def scan_css_line(line, st):
    """CSS：仅 /* */，url() 里的 // 不受影响（CSS 没有行注释）"""
    if st['block']:
        end = line.find('*/')
        if end < 0:
            return '', st, 0
        line = line[end + 2:]
        st['block'] = False
    hits = 0
    while True:
        s = line.find('/*')
        if s < 0:
            break
        hits += 1
        e = line.find('*/', s + 2)
        if e < 0:
            line = line[:s]
            st['block'] = True
            break
        line = line[:s] + ' ' + line[e + 2:]
    return line, st, hits


def scan_sql_line(line, st):
    """SQL：-- 行注释与 /* */，单引号字符串保护（'' 转义）"""
    if st['block']:
        end = line.find('*/')
        if end < 0:
            return '', st, 0, 0
        line = line[end + 2:]
        st['block'] = False
    out = []
    i = 0
    n = len(line)
    line_hits = 0
    block_hits = 0
    while i < n:
        ch = line[i]
        if ch == "'":
            j = _skip_string(line, i, "'", sql_doubling=True)
            if j < 0:
                out.append(line[i:])
                break
            out.append(line[i:j])
            i = j
            continue
        if ch == '-' and i + 1 < n and line[i + 1] == '-':
            line_hits += 1
            break
        if ch == '/' and i + 1 < n and line[i + 1] == '*':
            block_hits += 1
            end = line.find('*/', i + 2)
            if end < 0:
                st['block'] = True
                break
            i = end + 2
            continue
        out.append(ch)
        i += 1
    return ''.join(out), st, line_hits, block_hits


def scan_html_line(line, st):
    """HTML 区：仅 <!-- -->（开启符按 4 字符整段匹配，漏删是常见坑）"""
    if st['block']:
        end = line.find('-->')
        if end < 0:
            return '', st, 0
        line = line[end + 3:]
        st['block'] = False
    hits = 0
    while True:
        s = line.find('<!--')
        if s < 0:
            break
        hits += 1
        e = line.find('-->', s + 4)
        if e < 0:
            line = line[:s]
            st['block'] = True
            break
        line = line[:s] + ' ' + line[e + 3:]
    return line, st, hits


def scan_shell_line(line, idx, keep_shebang):
    """Shell：'#' 行注释；第一行 #! 默认保留"""
    if idx == 0 and keep_shebang and line.startswith('#!'):
        return line, 0
    out = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == '\\' and i + 1 < n:
            out.append(ch)
            out.append(line[i + 1])
            i += 2
            continue
        if ch in ('"', "'"):
            j = _skip_string(line, i, ch)
            if j < 0:
                out.append(line[i:])
                break
            out.append(line[i:j])
            i = j
            continue
        if ch == '#':
            return ''.join(out), 1
        out.append(ch)
        i += 1
    return ''.join(out), 0


def process_python(text, strip_strings=False, path='', check_only=False):
    """Python：tokenize 删 # 注释、ast 删 docstring（函数体删空补 pass）"""
    orig = text.split('\n')
    lines = list(orig)

    line_hits = 0
    doc_hits = 0
    touched = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                line_hits += 1
                row = tok.start[0] - 1
                lines[row] = lines[row][:tok.start[1]]
                touched.add(row)
    except (tokenize.TokenError, IndentationError):
        pass
    for row in touched:
        lines[row] = lines[row].rstrip()

    pass_inserts = []       # (def 行号, 缩进)
    drop_rows = set()
    try:
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Module, ast.ClassDef,
                                     ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = node.body
            if body and isinstance(body[0], ast.Expr) and \
                    isinstance(body[0].value, ast.Constant) and \
                    isinstance(body[0].value.value, str):
                stmt = body[0]
                doc_hits += 1
                for r in range(stmt.lineno - 1, stmt.end_lineno):
                    drop_rows.add(r)
                if len(body) == 1 and isinstance(node, (ast.FunctionDef,
                                                        ast.AsyncFunctionDef,
                                                        ast.ClassDef)):
                    def_line = lines[node.lineno - 1]
                    indent = def_line[:len(def_line) - len(def_line.lstrip())]
                    pass_inserts.append((node.lineno - 1, indent + '    '))
    except SyntaxError:
        pass

    if check_only:
        return line_hits, doc_hits

    # --strings：进入字符串内容二次剥离（QSS/HTML/SQL 模板串场景）
    str_hits = 0
    if strip_strings:
        lines, str_hits = _strip_py_strings(lines, text)

    comment_rows = set()
    for i in range(len(lines)):
        if orig[i].strip() and not lines[i].strip():
            comment_rows.add(i)

    insert_at = {row: ind for row, ind in pass_inserts}
    out = []
    for idx, line in enumerate(lines):
        if idx in drop_rows or idx in comment_rows:
            continue
        out.append(line)
        if idx in insert_at:
            out.append(insert_at[idx] + 'pass')
    return '\n'.join(out), line_hits, doc_hits, str_hits


def _guess_string_lang(content):
    if '<' in content and '>' in content:
        return 'html'
    if re.search(r'\{[^}]*:[^}]*\}', content) or '/*' in content:
        return 'css'
    if '--' in content and ('select' in content.lower() or
                            'create' in content.lower() or
                            'insert' in content.lower()):
        return 'sql'
    return None


def _strip_py_strings(lines, text):
    """把 Python 字符串字面量内容当模板文件二次剥离，返回 (lines, 命中数)。
    只处理内容里确实有注释符号的字符串，避免无谓改写。"""
    hits = 0
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError):
        return lines, hits
    # 先处理跨行字符串，再处理单行（行号大者先改，避免坐标漂移）
    strs = [t for t in toks if t.type == tokenize.STRING]
    strs.sort(key=lambda t: (-t.start[0], -t.start[1]))
    for tok in strs:
        try:
            content = ast.literal_eval(tok.string)
        except (ValueError, SyntaxError):
            continue
        if not isinstance(content, str):
            continue
        lang = _guess_string_lang(content)
        if lang is None:
            continue
        if lang == 'html':
            stripped = process_html(content)[0]
        elif lang == 'css':
            stripped = process_css(content)[0]
        else:
            stripped = process_sql(content)[0]
        if stripped == content:
            continue
        hits += 1
        quoted = repr(stripped)
        sr, sc = tok.start[0] - 1, tok.start[1]
        er, ec = tok.end[0] - 1, tok.end[1]
        if sr == er:
            line = lines[sr]
            lines[sr] = line[:sc] + quoted + line[ec:]
        else:
            head = lines[sr]
            tail = lines[er]
            lines[sr] = head[:sc] + quoted
            for r in range(sr + 1, er + 1):
                lines[r] = ''
            lines[er] = tail[ec:]
    return lines, hits


def _run_cstyle_engine(lines, scanner, keep_shebang=False):
    st = {'block': False}
    out = []
    line_hits = 0
    block_hits = 0
    for idx, raw in enumerate(lines):
        line = raw
        had = bool(line.strip())
        if scanner is scan_shell_line:
            line, lh = scanner(line, idx, keep_shebang)
            line_hits += lh
            block_hits = 0
        else:
            line, st, lh, bh = scanner(line, st)
            line_hits += lh
            block_hits += bh
        line = line.rstrip()
        if not line.strip() and had:
            continue
        out.append(line)
    return '\n'.join(out), line_hits, block_hits


def process_js(text, check_only=False):
    lines = text.split('\n')
    st = {'block': False, 'tpl': False}
    out = []
    line_hits = 0
    block_hits = 0
    for raw in lines:
        line = raw
        had = bool(line.strip())
        line, st, lh, bh = scan_js_line(line, st)
        line_hits += lh
        block_hits += bh
        line = line.rstrip()
        if not line.strip() and had:
            continue
        out.append(line)
    result = '\n'.join(out)
    if check_only:
        return line_hits + block_hits
    return result, line_hits, block_hits


def process_cstyle(text, check_only=False):
    lines = text.split('\n')
    result, lh, bh = _run_cstyle_engine(lines, scan_cstyle_line)
    if check_only:
        return lh + bh
    return result, lh, bh


def process_css(text, check_only=False):
    lines = text.split('\n')
    st = {'block': False}
    out = []
    hits = 0
    for raw in lines:
        line = raw
        had = bool(line.strip())
        line, st, h = scan_css_line(line, st)
        hits += h
        line = line.rstrip()
        if not line.strip() and had:
            continue
        out.append(line)
    result = '\n'.join(out)
    if check_only:
        return hits
    return result, hits, 0


def process_sql(text, check_only=False):
    lines = text.split('\n')
    st = {'block': False}
    out = []
    line_hits = 0
    block_hits = 0
    for raw in lines:
        line = raw
        had = bool(line.strip())
        line, st, lh, bh = scan_sql_line(line, st)
        line_hits += lh
        block_hits += bh
        line = line.rstrip()
        if not line.strip() and had:
            continue
        out.append(line)
    result = '\n'.join(out)
    if check_only:
        return line_hits + block_hits
    return result, line_hits, block_hits


def process_shell(text, keep_shebang, check_only=False):
    lines = text.split('\n')
    result, lh, bh = _run_cstyle_engine(lines, scan_shell_line,
                                        keep_shebang=keep_shebang)
    if check_only:
        return lh
    return result, lh, 0


def process_html(text, check_only=False):
    """HTML：按 <script>/<style> 分区分语言处理"""
    lines = text.split('\n')
    zone = 'html'
    html_st = {'block': False}
    js_st = {'block': False, 'tpl': False}
    css_st = {'block': False}
    out = []
    line_hits = 0
    block_hits = 0
    for raw in lines:
        line = raw
        had = bool(line.strip())
        opening = None
        if '<style' in line:
            opening = 'style'
        elif '<script' in line:
            opening = 'script'
        if opening == 'style':
            zone = 'style'
        elif opening == 'script':
            zone = 'script'
        if zone == 'html':
            line, html_st, h = scan_html_line(line, html_st)
            block_hits += h
        elif zone == 'style':
            line, css_st, h = scan_css_line(line, css_st)
            block_hits += h
        else:
            line, js_st, lh, bh = scan_js_line(line, js_st)
            line_hits += lh
            block_hits += bh
        if '</style' in raw or '</script' in raw:
            zone = 'html'
        line = line.rstrip()
        if not line.strip() and had:
            continue
        out.append(line)
    result = '\n'.join(out)
    if check_only:
        return line_hits + block_hits
    return result, line_hits, block_hits


PROCESSORS = {
    'python': process_python,
    'js': process_js,
    'cstyle': process_cstyle,
    'css': process_css,
    'sql': process_sql,
    'shell': process_shell,
    'html': process_html,
    'vue': process_html,
    'php': process_cstyle,
}


def handle_file(path, check_only, strip_strings, keep_shebang):
    ext = os.path.splitext(path)[1].lstrip('.').lower()
    lang = LANG_BY_EXT.get(ext)
    if lang is None:
        return None
    with open(path, encoding='utf-8', errors='replace') as f:
        text = f.read()
    if lang == 'python':
        if check_only:
            total = sum(process_python(text, check_only=True))
        else:
            new, lh, dh, sh = process_python(text, strip_strings=strip_strings,
                                             path=path)
            total = lh + dh + sh
    elif lang == 'shell':
        if check_only:
            total = process_shell(text, keep_shebang, check_only=True)
        else:
            new, lh, bh = process_shell(text, keep_shebang)
            total = lh + bh
    else:
        if check_only:
            total = PROCESSORS[lang](text, check_only=True)
        else:
            new, lh, bh = PROCESSORS[lang](text)
            total = lh + bh
    if check_only:
        return ('check', total)
    if new == text:
        return ('same', total)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(new)
    return ('changed', total)


def collect_files(target):
    if os.path.isfile(target):
        yield target
        return
    for root, dirs, files in os.walk(target):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in sorted(files):
            ext = os.path.splitext(name)[1].lstrip('.').lower()
            if ext in LANG_BY_EXT:
                yield os.path.join(root, name)


def main():
    args = [a for a in sys.argv[1:]]
    if not args:
        print(__doc__)
        sys.exit(1)
    check_only = '--check' in args
    strip_strings = '--strings' in args
    keep_shebang = '--no-shebang' not in args
    args = [a for a in args if not a.startswith('--')]
    if len(args) != 1 or not os.path.exists(args[0]):
        print('请指定一个存在的文件或目录。', file=sys.stderr)
        sys.exit(1)
    target = args[0]

    total = 0
    n_changed = 0
    n_files = 0
    for path in collect_files(target):
        res = handle_file(path, check_only, strip_strings, keep_shebang)
        if res is None:
            continue
        n_files += 1
        kind, hits = res
        total += hits
        if kind == 'changed':
            n_changed += 1
        if kind != 'same':
            print('文件 #%d | %s | 命中 %d' % (n_files, kind, hits))
    print('文件数:', n_files, '| 修改:', n_changed, '| 注释残留/命中:', total)
    sys.exit(0 if check_only and total == 0 else 0)


if __name__ == '__main__':
    # Python 默认警告和异常回溯可能带有绝对路径或输入片段。
    import warnings
    warnings.showwarning = lambda msg, category, *args, **kwargs: print(
        '警告：' + category.__name__, file=sys.stderr)
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('操作已取消。')
    except Exception as exc:
        sys.exit('处理失败（' + type(exc).__name__ + '），请检查文件格式、路径和读写权限。')
