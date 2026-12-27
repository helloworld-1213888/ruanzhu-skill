# 软著材料助手 · ruanzhu

用于 Claude Code 的中文 Skill，帮助开发者根据实际项目整理软件著作权申请材料。

## 安装

需要 Git 和 Python 3，建议使用虚拟环境。已有同名 Skill 时请先备份。以下命令可用于 PowerShell 或 Bash。

```sh
git clone https://github.com/helloworld-1213888/ruanzhu-skill.git "$HOME/.claude/skills/ruanzhu"
python -m pip install -r "$HOME/.claude/skills/ruanzhu/requirements.txt"
```

## 使用示例

在项目副本中启动 Claude Code，输入以下指令。

> /ruanzhu 检查项目功能和测试情况，先列出操作说明书目录，等我确认后再写正文。

> /ruanzhu 只整理业务源码副本，保留文件映射，统计文件数和行数。

完整流程包括功能测试、界面与代码检查、目录确认、说明书编写、业务源码平铺、网申字段整理和一致性核对。默认不导出分页的程序鉴别材料。网申信息请自备空白模板，字段要求以实际表单为准。

## 辅助工具

以下命令从本仓库根目录运行，示例路径请替换成自己的副本路径。

```sh
python tools/strip_comments.py ./project-copy --check
python tools/fix_zh_typography.py draft.docx formatted.docx
```

- `--check` 只扫描，请看输出中的命中数。省略它会直接修改文件，可能影响文档字符串和程序行为。保留版权声明、许可说明和原始源码，检查差异并重新测试。
- 排版工具支持 DOCX 和 TXT。指定不同的输出文件名可保留原稿。
- 请勿将申请人身份信息、签章或未公开源码提交到公开仓库。

## 隐私说明

两个工具的命令行输出默认省略文件名和目录，错误只报告类型和排查建议。注释扫描按处理顺序显示文件编号。分享日志时仍需检查终端提示符、执行命令和外部工具的输出。

排版工具保存 DOCX 时会清空核心属性中的作者和最后修改者。省略输出路径时会修改原件，建议始终另存副本。正文署名、批注、修订、图片和自定义属性仍需单独检查。用 Word 再次保存也可能重新写入身份信息。

运行隐私回归测试：`python -m unittest discover -s tests -v`。

## 许可

[MIT](LICENSE)
