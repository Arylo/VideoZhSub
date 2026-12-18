# devops 改完必须验证

**改完必须验证**：根目录运行 `npm run lint`、`npm test`；改动渲染器时另用临时 ID 运行 `npm run build -w devops`，确认输出后删除生成文件。
