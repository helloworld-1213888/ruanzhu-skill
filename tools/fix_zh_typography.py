# -*- coding: utf-8 -*-
# 软著文档中文排版修复脚本
#
# 两项修复：
# 1) 中文与英文、数字相邻不加空格：数字或英文字母隔着空格挨着的字符如果是中文
#    （汉字或中文标点），删掉空格；如果是英文、数字或西文标点，空格保留。
#    例：24 点 -> 24点；Windows 环境 -> Windows环境；Chrome 90 保留；8 GB 保留。
#    另外数学运算符（× ÷ ＋ － ＝ 及半角 * + - / =）贴着数字或字母时也不留空格：
#    例：6 × 4 -> 6×4；用 * 与 / 这种夹在中文里的写法不受影响。
# 2) docx 里的中文标点（引号 "" ''、破折号 ——、省略号 …… 等）所在文本段加
#    rFonts 的 w:hint="eastAsia" 标记，强制 Word 用中文字体（宋体）渲染，
#    不再按西文字体（Times New Roman）显示。
#
# 用法：
#   python fix_zh_typography.py 文件.docx [输出.docx]   # 缺省原地覆盖
#   python fix_zh_typography.py 文件.txt  [输出.txt]    # 纯文本只处理空格
import copy
import re
import sys

from docx import Document
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# 汉字之外，这些中文标点也按"中文侧"处理
CJK_PUNCT = '，。、；：？！“”‘’（）《》〈〉【】「」『』·～—…－　'


def is_cjk(ch):
    return ('一' <= ch <= '鿿') or (ch in CJK_PUNCT)


def fix_num_space(text):
    """英文/数字（可带小数点）两侧的空格：另一侧是中文就删掉，否则保留。
    返回 (处理后的文本, 删掉的空格数)。"""
    chars = list(text)
    removed = 0
    # 从右往左处理，删空格不影响前面的坐标
    for m in reversed(list(re.finditer(r'[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*', text))):
        s, e = m.span()
        # 右侧：跳过连续空格，看第一个非空格字符
        j = e
        while j < len(chars) and chars[j] == ' ':
            j += 1
        if j > e and j < len(chars) and is_cjk(chars[j]):
            removed += j - e
            del chars[e:j]
        # 左侧：同样跳过连续空格，看第一个非空格字符
        j = s - 1
        while j >= 0 and chars[j] == ' ':
            j -= 1
        if j < s - 1 and j >= 0 and is_cjk(chars[j]):
            removed += s - 1 - j
            del chars[j + 1:s]
    return ''.join(chars), removed


MATH_OPS = '×÷＋－＝=*+-/'


def fix_math_space(text):
    """数学运算符两侧的空格：另一侧是数字或字母就删掉，否则保留。
    例：6 × 4 -> 6×4；Ctrl+A 这种字母间的 + 不受影响。"""
    chars = list(text)
    removed = 0
    for m in reversed(list(re.finditer(r'[×÷＋－＝=*+-/]', text))):
        i = m.start()
        # 右侧
        j = i + 1
        while j < len(chars) and chars[j] == ' ':
            j += 1
        if j > i + 1 and j < len(chars) and chars[j].isascii() and chars[j].isalnum():
            removed += j - i - 1
            del chars[i + 1:j]
        # 左侧
        j = i - 1
        while j >= 0 and chars[j] == ' ':
            j -= 1
        if j < i - 1 and j >= 0 and chars[j].isascii() and chars[j].isalnum():
            removed += i - 1 - j
            del chars[j + 1:i]
    return ''.join(chars), removed


def fix_all_spaces(text):
    t, n1 = fix_num_space(text)
    t, n2 = fix_math_space(t)
    return t, n1 + n2


def split_by_east(text):
    """把文本切成 中文侧/西文侧 两类的段，返回 [(文本, 是否中文侧), ...]"""
    segs = []
    cur = ''
    cur_east = None
    for ch in text:
        east = is_cjk(ch)
        if cur_east is None:
            cur, cur_east = ch, east
        elif east == cur_east:
            cur += ch
        else:
            segs.append((cur, cur_east))
            cur, cur_east = ch, east
    if cur:
        segs.append((cur, cur_east))
    return segs


def set_hint_east(r_el):
    """给 run 的 rFonts 加 w:hint="eastAsia"，让 Word 按中文字体渲染这个 run"""
    rPr = r_el.find(qn('w:rPr'))
    if rPr is None:
        rPr = OxmlElement('w:rPr')
        r_el.insert(0, rPr)
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = OxmlElement('w:rFonts')
        rPr.append(rFonts)
    rFonts.set(qn('w:hint'), 'eastAsia')


def strip_hint(rPr_el):
    """去掉 rFonts 上的 hint 标记，恢复"按字符自动选字体"的默认状态"""
    if rPr_el is None:
        return
    rf = rPr_el.find(qn('w:rFonts'))
    if rf is not None and qn('w:hint') in rf.attrib:
        del rf.attrib[qn('w:hint')]


def has_field(p):
    xml = p._p.xml
    return '<w:fldChar' in xml or '<w:fldSimple' in xml


def run_text(r_el):
    """w:r 元素里的全部文字（w:t 拼接）"""
    return ''.join(t.text or '' for t in r_el.findall(qn('w:t')))


def process_docx(path, out=None):
    out = out or path
    doc = Document(path)

    paras = list(doc.paragraphs)
    for sec in doc.sections:
        paras += list(sec.header.paragraphs) + list(sec.footer.paragraphs)
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                paras += list(cell.paragraphs)

    space_removed = 0
    run_fixed = 0
    for p in paras:
        # 文本 run 和域 run 分开：文字合并统一删空格，域 run 保持原样
        # （上次处理可能已把空格拆成独立 run，逐 run 处理看不见跨界空格）
        text_runs = []
        first_field = None
        for r_el in p._p.findall(qn('w:r')):
            if '<w:fldChar' in r_el.xml:
                if first_field is None:
                    first_field = r_el
            else:
                text_runs.append(r_el)
        t = ''.join(run_text(r_el) for r_el in text_runs)
        t2, n = fix_all_spaces(t)
        if t2 != t:
            space_removed += n
            rPr = None
            if text_runs:
                rPr = text_runs[0].find(qn('w:rPr'))
            for r_el in text_runs:
                p._p.remove(r_el)
            if t2:
                new_r = OxmlElement('w:r')
                if rPr is not None:
                    copied = copy.deepcopy(rPr)
                    strip_hint(copied)
                    new_r.append(copied)
                t_el = OxmlElement('w:t')
                t_el.set(qn('xml:space'), 'preserve')
                t_el.text = t2
                new_r.append(t_el)
                if first_field is not None:
                    first_field.addprevious(new_r)
                else:
                    p._p.append(new_r)
        # 第二步：按中文侧/西文侧拆 run，中文侧标 eastAsia
        for r in list(p.runs):
            t = r.text
            if not t:
                continue
            segs = split_by_east(t)
            if len(segs) == 1:
                if segs[0][1]:
                    set_hint_east(r._r)
                continue
            rPr = r._r.find(qn('w:rPr'))
            prev = None
            for seg_text, east in segs:
                new_r = OxmlElement('w:r')
                if rPr is not None:
                    new_r.append(copy.deepcopy(rPr))
                t_el = OxmlElement('w:t')
                t_el.set(qn('xml:space'), 'preserve')
                t_el.text = seg_text
                new_r.append(t_el)
                if east:
                    set_hint_east(new_r)
                if prev is None:
                    r._r.addprevious(new_r)
                else:
                    prev.addnext(new_r)
                prev = new_r
            r._r.getparent().remove(r._r)
            run_fixed += 1

    # 只清除核心属性，不改正文署名、批注或修订。
    doc.core_properties.author = ''
    doc.core_properties.last_modified_by = ''
    doc.save(out)
    print('DOCX 处理完成，已清除作者和最后修改者。')
    print('  删除中文与英文数字之间的空格:', space_removed, '个')
    print('  拆开并标注中文字体的 run:', run_fixed, '个')


def process_txt(path, out=None):
    out = out or path
    with open(path, encoding='utf-8') as f:
        text = f.read()
    fixed, n = fix_all_spaces(text)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(fixed)
    print('TXT 处理完成', '（删除空格', n, '个）')


def main():
    if len(sys.argv) < 2:
        print('用法: python fix_zh_typography.py <文件.docx|文件.txt> [输出路径]')
        sys.exit(1)
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else None
    if src.lower().endswith('.docx'):
        process_docx(src, out)
    else:
        process_txt(src, out)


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
