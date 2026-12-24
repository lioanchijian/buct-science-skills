# 按版式迁移并复查科学标记

按 [SKILL.md](SKILL.md) 准备依赖，在本目录运行。示例目标目录需为新路径。

```sh
python -B scripts/test_migrate.py sample-migrate
python -B scripts/check_science.py
python -B scripts/check_units.py
```

第一项演示正常迁移和漏掉对象的差异。第二项回读原生文本、表格、图表数据和指定柱的色值，并故意改色测试。第三项检查单位与比较符。测试不能代替逐页放映复核。

有案例文件时，扫描与迁移都传 `--case /input/case.json`。例如 `output_contract.layouts` 为 `[3,1]`，表示原页 1、2 使用目标版式下标 3、1。也可给对象数组，每项形如 `{"page":1,"layout_index":3}`。若与计划中的版式冲突，先核对模板及页序。

详见[对象和槽位的映射](references/migration.md)。按原页逐一比对上下标、单位、图例、裁框和讲稿。检查图片 `visible_crop` 记录，避免重新露出原稿已裁掉的内容。复杂图层和公式需专门复查。
